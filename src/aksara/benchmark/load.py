"""HTTP load scenarios and subprocess orchestration for benchmark runs."""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, TextIO

import httpx

from aksara.benchmark.config import BenchmarkConfig
from aksara.benchmark.dataset import BenchmarkDataset
from aksara.benchmark.errors import BenchmarkError
from aksara.benchmark.metrics import scenario_metrics
from aksara.benchmark.resources import (
    process_resource_delta,
    sample_process_resources,
)
from aksara.benchmark.support import BENCH_USER_TOKEN

_STARTUP_TIMEOUT_SECONDS = 60.0
_REQUEST_TIMEOUT_SECONDS = 60.0


@dataclass(slots=True)
class HttpBenchmarkResult:
    """HTTP scenario outputs plus server startup facts."""

    scenarios: dict[str, Any]
    server: dict[str, Any]


@dataclass(slots=True)
class _ServerHandle:
    process: subprocess.Popen[str]
    log_path: Path
    log_handle: TextIO

    async def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                await asyncio.to_thread(self.process.wait, 5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                await asyncio.to_thread(self.process.wait, 5)
        self.log_handle.close()


@dataclass(slots=True)
class _WorkerHandle:
    process: subprocess.Popen[str]
    stdin: IO[str]
    stdout: IO[str]
    stderr_path: Path
    stderr_handle: TextIO

    def send_go(self) -> None:
        self.stdin.write("go\n")
        self.stdin.flush()

    async def read_summary(self, timeout_seconds: float) -> dict[str, Any]:
        try:
            line = await asyncio.wait_for(
                asyncio.to_thread(self.stdout.readline),
                timeout=timeout_seconds,
            )
        except TimeoutError as error:
            raise BenchmarkError(
                f"ingestion worker timed out: {_read_log_tail(self.stderr_path)}"
            ) from error
        if not line:
            raise BenchmarkError(
                f"ingestion worker exited without a summary: {_read_log_tail(self.stderr_path)}"
            )
        try:
            return_code = await asyncio.to_thread(self.process.wait, 10)
        except subprocess.TimeoutExpired as error:
            raise BenchmarkError("ingestion worker did not exit after its summary") from error
        if return_code != 0:
            raise BenchmarkError(
                f"ingestion worker failed with exit code {return_code}: "
                f"{_read_log_tail(self.stderr_path)}"
            )
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as error:
            raise BenchmarkError(f"ingestion worker returned invalid JSON: {line!r}") from error
        if not isinstance(payload, dict):
            raise BenchmarkError("ingestion worker summary must be a JSON object")
        return payload

    async def terminate(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                await asyncio.to_thread(self.process.wait, 5)
        self.stdio_close()

    def stdio_close(self) -> None:
        for handle in (self.stdin, self.stdout, self.stderr_handle):
            with contextlib.suppress(OSError):
                handle.close()


def _read_log_tail(path: Path, *, max_chars: int = 2000) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-max_chars:]


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _wait_for_health(
    client: httpx.AsyncClient,
    server: _ServerHandle,
) -> None:
    deadline = time.perf_counter() + _STARTUP_TIMEOUT_SECONDS
    last_error: str | None = None
    while time.perf_counter() < deadline:
        if server.process.poll() is not None:
            raise BenchmarkError(
                f"benchmark server exited with code {server.process.returncode}: "
                f"{_read_log_tail(server.log_path)}"
            )
        try:
            response = await client.get("/health", timeout=1.0)
            if response.status_code == 200:
                return
            last_error = f"status {response.status_code}"
        except httpx.HTTPError as error:
            last_error = type(error).__name__
        await asyncio.sleep(0.05)
    raise BenchmarkError(
        f"benchmark server did not become ready ({last_error}): {_read_log_tail(server.log_path)}"
    )


async def _start_server(
    *,
    dataset_path: Path,
    port: int,
    embedding_dimensions: int,
    log_path: Path,
) -> _ServerHandle:
    log_handle = log_path.open("w", encoding="utf-8")
    command = [
        sys.executable,
        "-m",
        "aksara.benchmark",
        "serve",
        "--dataset",
        str(dataset_path),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--embedding-dimensions",
        str(embedding_dimensions),
    ]
    process = subprocess.Popen(  # noqa: S603 - fixed argv list without a shell
        command,
        stdin=subprocess.DEVNULL,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        text=True,
    )
    server = _ServerHandle(process=process, log_path=log_path, log_handle=log_handle)
    base_url = f"http://127.0.0.1:{port}"
    try:
        async with httpx.AsyncClient(
            base_url=base_url,
            timeout=_REQUEST_TIMEOUT_SECONDS,
        ) as client:
            await _wait_for_health(client, server)
    except Exception:
        await server.stop()
        raise
    return server


async def _start_worker(
    *,
    dataset_path: Path,
    duration_seconds: float,
    concurrency: int,
    embedding_dimensions: int,
    stderr_path: Path,
) -> _WorkerHandle:
    stderr_handle = stderr_path.open("w", encoding="utf-8")
    command = [
        sys.executable,
        "-m",
        "aksara.benchmark",
        "ingest-worker",
        "--dataset",
        str(dataset_path),
        "--duration",
        str(duration_seconds),
        "--concurrency",
        str(concurrency),
        "--embedding-dimensions",
        str(embedding_dimensions),
    ]
    process = subprocess.Popen(  # noqa: S603 - fixed argv list without a shell
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=stderr_handle,
        text=True,
        bufsize=1,
    )
    if process.stdin is None or process.stdout is None:
        process.kill()
        stderr_handle.close()
        raise BenchmarkError("cannot open ingestion worker pipes")
    worker = _WorkerHandle(
        process=process,
        stdin=process.stdin,
        stdout=process.stdout,
        stderr_path=stderr_path,
        stderr_handle=stderr_handle,
    )
    try:
        line = await asyncio.wait_for(
            asyncio.to_thread(worker.stdout.readline),
            timeout=_STARTUP_TIMEOUT_SECONDS,
        )
    except TimeoutError as error:
        await worker.terminate()
        raise BenchmarkError(
            f"ingestion worker startup timed out: {_read_log_tail(stderr_path)}"
        ) from error
    except Exception:
        await worker.terminate()
        raise
    if not line:
        await worker.terminate()
        raise BenchmarkError(f"ingestion worker failed to start: {_read_log_tail(stderr_path)}")
    try:
        ready = json.loads(line)
    except json.JSONDecodeError as error:
        await worker.terminate()
        raise BenchmarkError(f"ingestion worker ready line is invalid JSON: {line!r}") from error
    if not isinstance(ready, dict) or ready.get("event") != "ready":
        await worker.terminate()
        raise BenchmarkError(f"unexpected ingestion worker ready line: {line!r}")
    return worker


def _auth_headers(request_id: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {BENCH_USER_TOKEN}"}
    if request_id is not None:
        headers["X-Request-ID"] = request_id
    return headers


async def _run_sequential_health(
    client: httpx.AsyncClient,
    *,
    requests: int,
    server_pid: int,
) -> dict[str, Any]:
    before = sample_process_resources(server_pid)
    latencies_ms: list[float] = []
    error_types: Counter[str] = Counter()
    started = time.perf_counter()
    for _ in range(requests):
        op_started = time.perf_counter()
        try:
            response = await client.get("/health")
        except httpx.HTTPError as error:
            error_types[type(error).__name__] += 1
            continue
        elapsed_ms = (time.perf_counter() - op_started) * 1000.0
        if response.status_code != 200:
            error_types[f"status_{response.status_code}"] += 1
            continue
        latencies_ms.append(elapsed_ms)
    elapsed = time.perf_counter() - started
    after = sample_process_resources(server_pid)
    return {
        "category": "http_load",
        "description": "Production GET /health liveness endpoint over loopback HTTP.",
        "workload": {"endpoint": "GET /health", "requests": requests, "concurrency": 1},
        "metrics": scenario_metrics(
            latencies_ms,
            error_count=sum(error_types.values()),
            elapsed_seconds=elapsed,
        ),
        "resources": process_resource_delta(before, after, elapsed_seconds=elapsed),
        "extra": {"error_types": dict(error_types)},
    }


async def _post_question(
    client: httpx.AsyncClient,
    *,
    question: str,
    request_id: str | None = None,
) -> tuple[float, str | None, int, str | None]:
    started = time.perf_counter()
    try:
        response = await client.post(
            "/api/v1/questions",
            json={"question": question},
            headers=_auth_headers(request_id),
        )
    except httpx.HTTPError as error:
        return 0.0, None, 0, type(error).__name__
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    if response.status_code != 200:
        return elapsed_ms, None, 0, f"status_{response.status_code}"
    try:
        payload = response.json()
    except ValueError:
        return elapsed_ms, None, 0, "invalid_json"
    if not isinstance(payload, dict):
        return elapsed_ms, None, 0, "invalid_body"
    disposition = payload.get("disposition")
    if not isinstance(disposition, str):
        return elapsed_ms, None, 0, "invalid_body"
    citations = payload.get("citations")
    citation_count = len(citations) if isinstance(citations, list) else 0
    return elapsed_ms, disposition, citation_count, None


async def _run_sequential_questions(
    client: httpx.AsyncClient,
    dataset: BenchmarkDataset,
    *,
    requests: int,
    server_pid: int,
) -> dict[str, Any]:
    before = sample_process_resources(server_pid)
    latencies_ms: list[float] = []
    dispositions: Counter[str] = Counter()
    citations_total = 0
    error_types: Counter[str] = Counter()
    started = time.perf_counter()
    for index in range(requests):
        query = dataset.queries[index % len(dataset.queries)]
        elapsed_ms, disposition, citations, error_type = await _post_question(
            client,
            question=query.text,
            request_id=f"single-{index:07d}",
        )
        if error_type is not None or disposition is None:
            error_types[error_type or "unknown"] += 1
            continue
        latencies_ms.append(elapsed_ms)
        dispositions[disposition] += 1
        citations_total += citations
    elapsed = time.perf_counter() - started
    after = sample_process_resources(server_pid)
    completed = len(latencies_ms)
    return {
        "category": "http_load",
        "description": (
            "Production POST /api/v1/questions single-user sequential flow with production "
            "RagService and search adapter over deterministic mock providers."
        ),
        "workload": {
            "endpoint": "POST /api/v1/questions",
            "requests": requests,
            "concurrency": 1,
            "queries": len(dataset.queries),
        },
        "metrics": scenario_metrics(
            latencies_ms,
            error_count=sum(error_types.values()),
            elapsed_seconds=elapsed,
        ),
        "resources": process_resource_delta(before, after, elapsed_seconds=elapsed),
        "extra": {
            "dispositions": dict(dispositions),
            "avg_citations": round(citations_total / completed, 3) if completed else 0.0,
            "error_types": dict(error_types),
        },
    }


async def _run_concurrent_questions(
    client: httpx.AsyncClient,
    dataset: BenchmarkDataset,
    *,
    duration_seconds: float,
    concurrency: int,
    server_pid: int | None,
    request_prefix: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    before = sample_process_resources(server_pid) if server_pid is not None else None
    latencies_ms: list[float] = []
    dispositions: Counter[str] = Counter()
    citations_total = 0
    error_types: Counter[str] = Counter()
    counter = 0
    started = time.perf_counter()
    deadline = started + duration_seconds

    async def worker() -> None:
        nonlocal counter, citations_total
        while time.perf_counter() < deadline:
            counter += 1
            index = counter
            query = dataset.queries[index % len(dataset.queries)]
            elapsed_ms, disposition, citations, error_type = await _post_question(
                client,
                question=query.text,
                request_id=f"{request_prefix}-{index:07d}",
            )
            if error_type is not None or disposition is None:
                error_types[error_type or "unknown"] += 1
                continue
            latencies_ms.append(elapsed_ms)
            dispositions[disposition] += 1
            citations_total += citations

    await asyncio.gather(*(worker() for _ in range(concurrency)))
    elapsed = time.perf_counter() - started
    metrics = scenario_metrics(
        latencies_ms,
        error_count=sum(error_types.values()),
        elapsed_seconds=elapsed,
    )
    completed = len(latencies_ms)
    extra: dict[str, Any] = {
        "dispositions": dict(dispositions),
        "avg_citations": round(citations_total / completed, 3) if completed else 0.0,
        "error_types": dict(error_types),
        "attempts": completed + sum(error_types.values()),
    }
    resources: dict[str, Any] = {}
    if before is not None and server_pid is not None:
        after = sample_process_resources(server_pid)
        resources = process_resource_delta(before, after, elapsed_seconds=elapsed)
    return (
        {
            "category": "http_load",
            "description": (
                "Concurrent POST /api/v1/questions load over loopback HTTP with production "
                "RagService/search adapter and deterministic mock providers."
            ),
            "workload": {
                "endpoint": "POST /api/v1/questions",
                "duration_seconds": duration_seconds,
                "concurrency": concurrency,
                "queries": len(dataset.queries),
            },
            "metrics": metrics,
            "resources": resources,
            "extra": extra,
        },
        {"metrics": metrics, "extra": extra, "elapsed_seconds": elapsed},
    )


async def _run_mixed_scenario(
    client: httpx.AsyncClient,
    dataset: BenchmarkDataset,
    config: BenchmarkConfig,
    *,
    server_pid: int,
    dataset_path: Path,
    log_dir: Path,
) -> dict[str, Any]:
    worker = await _start_worker(
        dataset_path=dataset_path,
        duration_seconds=config.load_seconds,
        concurrency=config.ingestion_concurrency,
        embedding_dimensions=config.embedding_dimensions,
        stderr_path=log_dir / "mixed-worker.stderr.log",
    )
    try:
        before = sample_process_resources(server_pid)
        worker.send_go()
        started = time.perf_counter()
        question_scenario, _ = await _run_concurrent_questions(
            client,
            dataset,
            duration_seconds=config.load_seconds,
            concurrency=config.question_concurrency,
            server_pid=None,
            request_prefix="mixed",
        )
        question_elapsed = time.perf_counter() - started
        worker_summary = await worker.read_summary(config.load_seconds + 60.0)
        after = sample_process_resources(server_pid)
    finally:
        await worker.terminate()
    question_scenario["description"] = (
        "Concurrent POST /api/v1/questions while a separate Python worker process ingests "
        "documents continuously; all providers are deterministic mocks."
    )
    question_scenario["workload"] = {
        **question_scenario["workload"],
        "question_concurrency": config.question_concurrency,
        "ingestion_concurrency": config.ingestion_concurrency,
        "duration_seconds": config.load_seconds,
        "ingestion_mode": "separate worker subprocess",
    }
    question_scenario["resources"] = process_resource_delta(
        before,
        after,
        elapsed_seconds=question_elapsed,
    )
    question_scenario["extra"] = {
        **question_scenario["extra"],
        "ingestion": {
            "metrics": worker_summary.get("metrics"),
            "resources": worker_summary.get("resources"),
            "extra": worker_summary.get("extra"),
            "workload": worker_summary.get("workload"),
        },
    }
    return question_scenario


async def run_http_benchmarks(
    dataset: BenchmarkDataset,
    config: BenchmarkConfig,
) -> HttpBenchmarkResult:
    """Run HTTP health, question, concurrent, and mixed load scenarios."""

    dataset_path = config.dataset_path.resolve()
    with tempfile.TemporaryDirectory(prefix="aksara-bench-http-") as temp_dir:
        log_dir = Path(temp_dir)
        port = _find_free_port()
        startup_started = time.perf_counter()
        server = await _start_server(
            dataset_path=dataset_path,
            port=port,
            embedding_dimensions=config.embedding_dimensions,
            log_path=log_dir / "server.log",
        )
        server_startup = time.perf_counter() - startup_started
        base_url = f"http://127.0.0.1:{port}"
        limits = httpx.Limits(
            max_connections=max(config.question_concurrency * 2 + 8, 16),
            max_keepalive_connections=max(config.question_concurrency * 2 + 8, 16),
        )
        try:
            async with httpx.AsyncClient(
                base_url=base_url,
                timeout=_REQUEST_TIMEOUT_SECONDS,
                limits=limits,
            ) as client:
                for _ in range(5):
                    response = await client.get("/health")
                    if response.status_code != 200:
                        raise BenchmarkError("benchmark server health warmup failed")
                for query in dataset.queries[: min(4, len(dataset.queries))]:
                    elapsed_ms, disposition, _, error_type = await _post_question(
                        client,
                        question=query.text,
                        request_id="warmup",
                    )
                    if error_type is not None or disposition is None:
                        raise BenchmarkError(
                            f"benchmark server question warmup failed: {error_type}; "
                            f"latency_ms={elapsed_ms}"
                        )
                scenarios: dict[str, Any] = {}
                scenarios["api_health"] = await _run_sequential_health(
                    client,
                    requests=config.health_requests,
                    server_pid=server.process.pid,
                )
                scenarios["question_answering_single"] = await _run_sequential_questions(
                    client,
                    dataset,
                    requests=config.question_requests,
                    server_pid=server.process.pid,
                )
                concurrent, _ = await _run_concurrent_questions(
                    client,
                    dataset,
                    duration_seconds=config.load_seconds,
                    concurrency=config.question_concurrency,
                    server_pid=server.process.pid,
                    request_prefix="concurrent",
                )
                scenarios["question_answering_concurrent"] = concurrent
                scenarios["mixed_ingestion_and_questions"] = await _run_mixed_scenario(
                    client,
                    dataset,
                    config,
                    server_pid=server.process.pid,
                    dataset_path=dataset_path,
                    log_dir=log_dir,
                )
        finally:
            await server.stop()
    return HttpBenchmarkResult(
        scenarios=scenarios,
        server={
            "execution": "separate uvicorn subprocess",
            "base_url": "http://127.0.0.1:<ephemeral-port>",
            "startup_seconds": round(server_startup, 6),
        },
    )


async def run_concurrent_ingestion_scenario(config: BenchmarkConfig) -> dict[str, Any]:
    """Run the standalone concurrent ingestion worker and normalize its report shape."""

    dataset_path = config.dataset_path.resolve()
    with tempfile.TemporaryDirectory(prefix="aksara-bench-ingest-") as temp_dir:
        log_dir = Path(temp_dir)
        worker = await _start_worker(
            dataset_path=dataset_path,
            duration_seconds=config.load_seconds,
            concurrency=config.ingestion_concurrency,
            embedding_dimensions=config.embedding_dimensions,
            stderr_path=log_dir / "ingestion-worker.stderr.log",
        )
        try:
            worker.send_go()
            summary = await worker.read_summary(config.load_seconds + 60.0)
        finally:
            await worker.terminate()
    return {
        "category": "load",
        "description": (
            "Concurrent document ingestion in a separate worker subprocess using the "
            "production IngestionPipeline with deterministic mock providers."
        ),
        "workload": summary.get("workload", {}),
        "metrics": summary.get("metrics", {}),
        "resources": summary.get("resources", {}),
        "extra": {
            **summary.get("extra", {}),
            "execution": "separate worker subprocess",
        },
    }
