# Performance Benchmarks

**Status:** `Implemented` (MVP mock-provider benchmark harness and baseline);
`Planned` (real-provider and deployed-environment benchmarks)

This directory holds the synthetic performance dataset, committed result
snapshots, and documentation for the reproducible MVP performance benchmark.
The runner lives in `src/aksara/benchmark/` and is invoked as
`python -m aksara.benchmark`.

## What It Measures

The benchmark isolates application, database-access, and provider-boundary
overhead without making network calls or paid API requests. It measures:

| Scenario | Driver | What is exercised |
|---|---|---|
| `api_health` | Separate uvicorn process, loopback HTTP | Production `GET /health` endpoint, request ID middleware, FastAPI serialization |
| `question_answering_single` | Separate uvicorn process, sequential HTTP | Production `POST /api/v1/questions`, bearer resolution seam, `RagService`, `AzureSearchProvider`, `EvidenceGuard`, prompt/output/citation validation |
| `question_answering_concurrent` | Separate uvicorn process, HTTP concurrency | Same question path under concurrent load for a fixed duration |
| `mixed_ingestion_and_questions` | Uvicorn process + separate ingestion worker subprocess | Question load while another process continuously ingests documents |
| `concurrent_ingestion` | Separate worker subprocess | Concurrent `IngestionPipeline.process` jobs for a fixed duration |
| `document_upload` | In-process component | Production `validate_submission`, `build_stored_document`, and in-memory repository create |
| `embedding_generation` | In-process component | Production `EmbeddingBatcher` batching/validation with a deterministic mock embedding provider |
| `document_ingestion` | In-process component | Production `IngestionPipeline.process`: parse, chunk, embed, index mapping, lifecycle updates |
| `retrieval` | In-process component | Production `RetrievalOrchestrator` + `AzureSearchProvider` over mock search SDK and query embedding |
| `ingestion_stage_profile` | In-process stage timings | Parser, chunker, embedding provider, search index, repository, and residual pipeline time |
| `retrieval_stage_profile` | Production diagnostics + timers | Query normalization, index identity, mock embedding, mock search, ranking, repository re-check |
| `qa_stage_profile` | OpenTelemetry spans | `RagService` retrieval, post-retrieval checks, context assembly, generation, citation validation |

The production application has no `POST /api/v1/documents` route yet (see the
[MVP gap analysis](../docs/development/mvp-gap-analysis.md)). `document_upload`
therefore measures the production upload-intake service path, not HTTP
multipart parsing or authentication.

## Mock Provider Boundary

All results are **mock-provider results**. No benchmark scenario contacts Azure
OpenAI, Azure AI Search, Azure Document Intelligence, PostgreSQL, Service Bus,
or Entra ID.

| Boundary | Benchmark implementation | Real boundary not measured |
|---|---|---|
| Embedding | `BenchmarkEmbeddingProvider`: deterministic vectors, negligible compute | Azure OpenAI embeddings, dimensions 3072, rate limits |
| Generation | `BenchmarkLLMProvider`: deterministic `rag-v1` JSON, no token generation | Azure OpenAI chat completion latency |
| Search | `AzureSearchProvider` with `MockSearchClient`: lexical overlap scoring, ignores vectors and OData filter pushdown | Azure AI Search hybrid BM25 + vector + semantic reranker |
| Repository | `BenchmarkDocumentRepository`: in-memory pydantic copies, `asyncio.sleep(0)` at async boundaries | PostgreSQL connections, round trips, transactions |
| Parser | Production `PlainTextDocumentParser` for UTF-8 TXT | Azure Document Intelligence PDF extraction |
| Chunker | Production `DeterministicTextChunker` with tiktoken and PyThaiNLP | Same logic at larger corpus sizes |

The mock providers yield at async boundaries (`asyncio.sleep(0)`) with zero
simulated network delay. That exposes application CPU, object-model, and
request-serialization costs, but it cannot predict real-provider latency.
Do not cite these numbers as production-scale performance or as evidence
against the NFR-4 p95 targets; they establish an application-side baseline.

## Dataset

See [aksara-perf-v1](datasets/aksara-perf-v1/README.md): 12 synthetic
Thai/English/mixed documents, 36 chunks, 32 queries, immutable with SHA-256
integrity checks.

## Running

All commands run from the repository root after `uv sync --frozen` (benchmark
dependencies such as `httpx` come from the dev dependency group).

```bash
# Quick smoke run for development
.venv/bin/python -m aksara.benchmark run --quick \
  --dataset benchmarks/datasets/aksara-perf-v1 \
  --label quick --output /tmp/aksara-quick.json

# Full default benchmark run
.venv/bin/python -m aksara.benchmark run \
  --dataset benchmarks/datasets/aksara-perf-v1 \
  --label baseline --output benchmarks/results/baseline-mvp-v1.json

# Compare two reports and render a Markdown table
.venv/bin/python -m aksara.benchmark compare \
  --before benchmarks/results/baseline-mvp-v1.json \
  --after benchmarks/results/after-mvp-v1.json \
  --output benchmarks/results/comparison-mvp-v1.json --markdown

# Benchmark tests (dataset integrity, metrics, quick CLI smoke)
.venv/bin/pytest -q tests/benchmark
```

Default full-run settings are 300 health requests, 200 single-user questions,
8 concurrent question workers for 5 seconds, 4 concurrent ingestion workers for
5 seconds, 8 component cycles, and 3 stage-profile cycles. Override them with
the CLI flags shown by `python -m aksara.benchmark run --help`.

## Report Format

Each report is JSON with:

- `report_version`, `generated_at`, `label`.
- `environment`: platform, CPU, Python, git commit/branch/tracked dirty flag,
  dataset checksum/counts/seed chunks, effective benchmark configuration.
- `provider_mode`: explicit `mock` classification, component boundaries, and the
  list of real boundaries not measured.
- `scenarios`: per-scenario `category`, `description`, `workload`, `metrics`,
  `resources`, optional `stages`, and `extra` diagnostics.

`metrics` contains `count`, `success_count`, `error_count`, `error_rate`,
`elapsed_seconds`, `throughput_per_second` (successful operations divided by
elapsed wall time), `avg_ms`, `min_ms`, `max_ms`, `p50_ms`, `p95_ms`, and
`p99_ms`. Percentiles use linear interpolation between order statistics.

Resource sampling reads Linux `/proc/<pid>/stat` and `/proc/<pid>/status`
(CPU time, RSS, peak RSS). HTTP scenarios sample the server subprocess; worker
scenarios report worker-process `resource.getrusage`; in-process component
scenarios report `time.process_time` and process RSS. Memory numbers include
the benchmark harness and imported libraries, not only service state.

## Committed Results

See [results/README.md](results/README.md). Baseline and after snapshots are
from the same host on 2027-01-01; the after run includes two measured
optimizations documented in
[performance-baseline.md](../docs/operations/performance-baseline.md).

## Constraints

- No Kubernetes or distributed infrastructure is introduced.
- No paid API calls or live cloud resources are used.
- Synthetic data is fictional and contains no secrets.
- Results are host- and dependency-specific; rerun on the same environment when
  comparing changes.
- Production-scale claims, quality metrics, and release-gate decisions are out
  of scope for this harness.

## Related Documents

- [MVP performance baseline](../docs/operations/performance-baseline.md)
- [MVP gap analysis](../docs/development/mvp-gap-analysis.md)
- [Benchmark plan](../docs/evaluation/benchmark-plan.md)
- [Non-functional requirements](../docs/requirements/non-functional-requirements.md)
