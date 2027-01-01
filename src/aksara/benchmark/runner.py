"""Benchmark report orchestration and environment capture."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aksara.benchmark.components import (
    run_embedding_generation,
    run_ingestion,
    run_ingestion_stage_profile,
    run_qa_stage_profile,
    run_retrieval,
    run_retrieval_stage_profile,
    run_upload_intake,
)
from aksara.benchmark.config import BenchmarkConfig
from aksara.benchmark.dataset import BenchmarkDataset, load_benchmark_dataset
from aksara.benchmark.load import (
    run_concurrent_ingestion_scenario,
    run_http_benchmarks,
)
from aksara.benchmark.resources import cpu_model, total_memory_kb
from aksara.benchmark.support import create_stack

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _git_output(args: list[str]) -> str | None:
    git_executable = shutil.which("git")
    if git_executable is None:
        return None
    try:
        completed = subprocess.run(  # noqa: S603 - fixed git executable and argv list
            [git_executable, *args],
            cwd=_REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip()


def _environment(dataset: BenchmarkDataset, config: BenchmarkConfig) -> dict[str, Any]:
    status = _git_output(["status", "--porcelain", "--untracked-files=no"])
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_model": cpu_model(),
        "cpu_count": os.cpu_count(),
        "total_memory_kb": total_memory_kb(),
        "git_commit": _git_output(["rev-parse", "HEAD"]),
        "git_branch": _git_output(["rev-parse", "--abbrev-ref", "HEAD"]),
        "git_dirty": bool(status) if status is not None else None,
        "dataset": dataset.summary(),
        "configuration": {
            "health_requests": config.health_requests,
            "question_requests": config.question_requests,
            "question_concurrency": config.question_concurrency,
            "ingestion_concurrency": config.ingestion_concurrency,
            "load_seconds": config.load_seconds,
            "component_cycles": config.component_cycles,
            "stage_cycles": config.stage_cycles,
            "embedding_dimensions": config.embedding_dimensions,
        },
    }


def _provider_mode() -> dict[str, Any]:
    return {
        "classification": "mock",
        "summary": (
            "All external provider boundaries are deterministic in-repo doubles or in-memory "
            "state. No Azure OpenAI, Azure AI Search, Azure Document Intelligence, PostgreSQL, "
            "Service Bus, or Entra ID network call is made."
        ),
        "mock_components": {
            "embedding": "BenchmarkEmbeddingProvider: deterministic vectors, no network latency",
            "generation": "BenchmarkLLMProvider: deterministic rag-v1 JSON, no network latency",
            "search": (
                "AzureSearchProvider production adapter over MockSearchClient: deterministic "
                "lexical overlap scoring, ignores vector similarity and OData filter semantics"
            ),
            "repository": "BenchmarkDocumentRepository: in-memory pydantic copies, no database",
            "parser": "PlainTextDocumentParser production TXT parser",
            "chunker": "DeterministicTextChunker production chunker with tiktoken and PyThaiNLP",
        },
        "not_measured": [
            "Azure OpenAI embedding provider latency and rate limits",
            "Azure OpenAI chat completion latency and token generation",
            "Azure AI Search network latency, vector search, and semantic reranker",
            "Azure Document Intelligence PDF extraction",
            "PostgreSQL round-trip latency, connection setup, and transaction overhead",
            "Entra ID JWT/JWKS authentication and claim mapping",
            "Production HTTP document upload route (not implemented in the application)",
        ],
    }


async def run_benchmark(
    config: BenchmarkConfig,
    *,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Execute all benchmark scenarios and assemble a machine-readable report."""

    config.validate()
    notify = progress or (lambda message: None)
    dataset = load_benchmark_dataset(config.dataset_path)
    notify(f"loaded dataset {dataset.manifest.dataset_id} {dataset.manifest.dataset_version}")
    environment = _environment(dataset, config)

    notify("running HTTP load scenarios")
    http_result = await run_http_benchmarks(dataset, config)
    environment["http_server"] = http_result.server

    notify("running concurrent ingestion worker scenario")
    concurrent_ingestion = await run_concurrent_ingestion_scenario(config)

    notify("preparing deterministic component stack")
    stack = await create_stack(
        dataset,
        embedding_dimensions=config.embedding_dimensions,
        retain_index_documents=True,
        seed=True,
    )
    environment["dataset"] = {
        **environment["dataset"],
        "seeded_documents": stack.seed_documents,
        "seeded_chunks": stack.seed_chunks,
        "seed_duration_seconds": stack.seed_duration_seconds,
    }
    warmup_cycles = 1 if config.component_cycles > 1 else 0
    stage_warmup_cycles = 1 if config.stage_cycles > 1 else 0

    notify("running component scenarios")
    document_upload = await run_upload_intake(
        dataset,
        cycles=config.component_cycles,
        warmup_cycles=warmup_cycles,
    )
    embedding_generation = await run_embedding_generation(
        dataset,
        cycles=config.component_cycles,
        warmup_cycles=warmup_cycles,
        embedding_dimensions=config.embedding_dimensions,
    )
    document_ingestion = await run_ingestion(
        dataset,
        cycles=config.component_cycles,
        warmup_cycles=warmup_cycles,
        embedding_dimensions=config.embedding_dimensions,
    )
    retrieval = await run_retrieval(
        dataset,
        stack,
        cycles=config.component_cycles,
        warmup_cycles=warmup_cycles,
    )

    notify("running stage profiles")
    ingestion_stage_profile = await run_ingestion_stage_profile(
        dataset,
        cycles=config.stage_cycles,
        embedding_dimensions=config.embedding_dimensions,
    )
    retrieval_stage_profile = await run_retrieval_stage_profile(
        dataset,
        stack,
        cycles=config.stage_cycles,
    )
    qa_stage_profile = await run_qa_stage_profile(
        dataset,
        stack,
        cycles=config.stage_cycles,
        warmup_cycles=stage_warmup_cycles,
    )

    scenarios: dict[str, Any] = dict(http_result.scenarios)
    scenarios["concurrent_ingestion"] = concurrent_ingestion
    scenarios["document_upload"] = document_upload
    scenarios["embedding_generation"] = embedding_generation
    scenarios["document_ingestion"] = document_ingestion
    scenarios["retrieval"] = retrieval
    scenarios["ingestion_stage_profile"] = ingestion_stage_profile
    scenarios["retrieval_stage_profile"] = retrieval_stage_profile
    scenarios["qa_stage_profile"] = qa_stage_profile

    return {
        "report_version": "1.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "label": config.label,
        "environment": environment,
        "provider_mode": _provider_mode(),
        "scenarios": scenarios,
    }


def emit_progress(message: str) -> None:
    """Write a progress line to stderr so stdout can stay machine-readable."""

    print(f"[benchmark] {message}", file=sys.stderr, flush=True)
