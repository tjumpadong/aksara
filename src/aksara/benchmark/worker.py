"""Subprocess worker for concurrent ingestion load scenarios."""

from __future__ import annotations

import asyncio
import json
import resource
import sys
import time
from collections import Counter
from dataclasses import replace
from typing import Any

from aksara.benchmark.dataset import BenchmarkDataset, load_benchmark_dataset
from aksara.benchmark.errors import BenchmarkError
from aksara.benchmark.metrics import scenario_metrics
from aksara.benchmark.support import (
    BENCH_EMBEDDING_DIMENSIONS,
    FIXED_NOW,
    build_ingestion_settings,
    create_stack,
    prepare_stored_version,
)
from aksara.domain.enums import DocumentStatus
from aksara.ingestion.parser import PlainTextDocumentParser
from aksara.ingestion.pipeline import IngestionPipeline


async def measure_concurrent_ingestion(
    dataset: BenchmarkDataset,
    *,
    duration_seconds: float,
    concurrency: int,
    embedding_dimensions: int = BENCH_EMBEDDING_DIMENSIONS,
    wait_for_go: bool = False,
) -> dict[str, Any]:
    """Run concurrent ingestion jobs for a fixed duration and return metrics."""

    if duration_seconds <= 0:
        raise BenchmarkError("worker duration must be positive")
    if concurrency < 1:
        raise BenchmarkError("worker concurrency must be at least 1")

    stack = await create_stack(
        dataset,
        embedding_dimensions=embedding_dimensions,
        retain_index_documents=False,
        seed=False,
    )
    pipeline = IngestionPipeline(
        parser=PlainTextDocumentParser(),
        embedding_provider=stack.embedding,
        repository=stack.repository,
        search_provider=stack.search,
        settings=build_ingestion_settings(embedding_dimensions),
        clock=lambda: FIXED_NOW,
    )

    for warmup_index, warmup_document in enumerate(dataset.documents):
        warmup_version_id = f"ver-worker-warmup-{warmup_index:03d}"
        await prepare_stored_version(
            stack.repository,
            replace(
                warmup_document,
                document_id=f"doc-worker-warmup-{warmup_index:03d}",
            ),
            warmup_version_id,
        )
        await pipeline.process(warmup_version_id, warmup_document.content)

    if wait_for_go:
        print(json.dumps({"event": "ready"}), flush=True)
        line = await asyncio.to_thread(sys.stdin.readline)
        if not line.strip():
            raise BenchmarkError("worker did not receive the start signal")

    latencies_ms: list[float] = []
    error_types: Counter[str] = Counter()
    counter = 0
    chunks_total = 0
    usage_before = resource.getrusage(resource.RUSAGE_SELF)
    started = time.perf_counter()
    deadline = started + duration_seconds

    async def worker_loop(worker_index: int) -> None:
        nonlocal counter, chunks_total
        while time.perf_counter() < deadline:
            counter += 1
            job_index = counter
            document = dataset.documents[job_index % len(dataset.documents)]
            version_id = f"ver-worker-{worker_index}-{job_index:07d}"
            prepared_document = replace(
                document,
                document_id=f"doc-worker-{worker_index}-{job_index:07d}",
            )
            try:
                prepared = await prepare_stored_version(
                    stack.repository,
                    prepared_document,
                    version_id,
                )
                op_started = time.perf_counter()
                outcome = await pipeline.process(prepared.version_id, document.content)
                elapsed_ms = (time.perf_counter() - op_started) * 1000.0
                if outcome.status is not DocumentStatus.ACTIVE:
                    error_types["UnexpectedStatus"] += 1
                    continue
            except Exception as error:
                error_types[type(error).__name__] += 1
                continue
            latencies_ms.append(elapsed_ms)
            chunks_total += outcome.chunks_indexed

    await asyncio.gather(*(worker_loop(index) for index in range(concurrency)))
    elapsed = max(time.perf_counter() - started, 0.000001)
    usage = resource.getrusage(resource.RUSAGE_SELF)
    cpu_seconds = round(
        max(0.0, (usage.ru_utime - usage_before.ru_utime))
        + max(0.0, (usage.ru_stime - usage_before.ru_stime)),
        6,
    )
    return {
        "scenario": "concurrent_ingestion_worker",
        "workload": {
            "duration_seconds": duration_seconds,
            "concurrency": concurrency,
            "embedding_dimensions": embedding_dimensions,
            "documents": len(dataset.documents),
            "job_latency_scope": (
                "IngestionPipeline.process only; stored-version preparation is excluded "
                "from per-job latency but included in wall-clock throughput."
            ),
        },
        "metrics": scenario_metrics(
            latencies_ms,
            error_count=sum(error_types.values()),
            elapsed_seconds=elapsed,
        ),
        "resources": {
            "process_cpu_seconds": cpu_seconds,
            "cpu_percent": round((cpu_seconds / elapsed) * 100.0, 2),
            "peak_rss_kb": usage.ru_maxrss,
        },
        "extra": {
            "chunks_indexed_total": chunks_total,
            "chunks_per_second": round(chunks_total / elapsed, 3) if elapsed > 0 else 0.0,
            "error_types": dict(error_types),
        },
    }


def run_worker_cli(
    *,
    dataset_dir: str,
    duration_seconds: float,
    concurrency: int,
    embedding_dimensions: int,
) -> int:
    """Run the ingestion worker CLI handshake and emit a JSON summary."""

    dataset = load_benchmark_dataset(dataset_dir)
    result = asyncio.run(
        measure_concurrent_ingestion(
            dataset,
            duration_seconds=duration_seconds,
            concurrency=concurrency,
            embedding_dimensions=embedding_dimensions,
            wait_for_go=True,
        )
    )
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0
