# MVP Performance Baseline

**Status:** `Implemented` (reproducible mock-provider MVP baseline and two measured
optimizations); `Planned` (real-provider benchmark, PostgreSQL latency benchmark,
and production-scale load profiles)

This document records the performance baseline of the current Aksara MVP, the
bottlenecks identified from measurements, the low-risk optimizations applied,
and the before/after improvement. All committed numbers are from the
reproducible harness in [`src/aksara/benchmark/`](../../src/aksara/benchmark/)
and the synthetic dataset in
[`benchmarks/datasets/aksara-perf-v1/`](../../benchmarks/datasets/aksara-perf-v1/README.md).
They are **mock-provider measurements** and must not be read as production-scale
performance.

## Executive Summary

- Baseline (before optimization) on a 12-document, 36-chunk synthetic corpus
  with deterministic mock providers: health p50 0.981 ms, document-intake p50
  0.095 ms, document-ingestion p50 2.235 ms (p95 13.305 ms), embedding-batch p50
  0.322 ms, retrieval p50 6.043 ms, single-user HTTP question-answering p50
  8.882 ms, and concurrent HTTP question-answering p50 63.419 ms / p95
  145.261 ms at concurrency 8. Error rate was 0 across all scenarios.
- The largest measured application bottleneck was Azure SDK `VectorizedQuery`
  construction on every retrieval request. With the production 3072-dimension
  vector it took 5.392 ms of the 6.160 ms retrieval average (search stage). It is
  fixed by populating the SDK model through its mapping interface after
  construction.
- The second measured bottleneck was duplicate evidence re-validation: active
  candidates triggered two repository reads each (10.125 repository operations
  per question). It is fixed by using one `get_latest_version` lookup for active
  candidates while preserving authorization/outdated classification.
- After both changes: in-process QA p50 fell from 6.677 ms to 1.211 ms (-81.86%),
  single-user HTTP QA p50 from 8.882 ms to 3.069 ms (-65.45%, throughput
  109.393 → 311.699 req/s), concurrent QA throughput from 110.664 → 407.312
  req/s (+268.06%), and retrieval p50 from 6.043 ms to 0.714 ms (-88.18%). All
  error rates remained 0.
- Remaining practical bottlenecks: one Azure AI Search index-identity
  management call per search/index operation, chunking as the dominant
  ingestion CPU stage (1.434 ms of 2.940 ms average, p95 6.306 ms),
  per-repository-operation PostgreSQL connections (unmeasured without a local
  PostgreSQL server), single-process event-loop saturation under concurrency,
  and real provider latency (embeddings, LLM, reranker, PDF extraction), which
  this harness deliberately does not measure.
- No production-scale performance is claimed. The NFR-4 latency targets
  (`p95 ≤ 8 s`, `p50 ≤ 4 s`) cannot be evaluated until a real-provider and
  deployed-environment benchmark exists.

## Environment and Revisions

| Item | Baseline | After / notes |
|---|---|---|
| Branch | `test/mvp-performance-baseline` | Same branch |
| Baseline code revision | `da3125c17c2494f36de64d8fa8f830245cf27c43` | Harness + dataset commit, tracked tree clean |
| After code revision | `8fb8773687abe3b9ba1927e450412c3dfb94b71e` | Includes both optimizations, tracked tree clean |
| Date | 2027-01-01 (UTC) | Same host |
| OS / host | Linux 6.18.58.1-microsoft-standard-WSL2, x86_64 | Shared developer workstation |
| CPU | AMD Ryzen 3 3100 4-core / 8 logical CPU | 8 logical CPUs |
| Python | 3.12.3 | `uv sync --frozen` |
| Key libraries | FastAPI 0.168.0, uvicorn 0.56.0, Pydantic 2.14.4, `azure-search-documents` 12.1.0, tiktoken 0.14.0, PyThaiNLP 5.4.1 | Locked in `uv.lock` |
| Dataset | `aksara-perf` v1, checksum `580289f6c9246b2280a5f35cfe5bd59f0257119e8f6e40a64d00796583dcf548` | 12 documents, 36 seeded chunks, 32 queries |
| PostgreSQL | Not available (no local server; 19 PostgreSQL tests skipped) | Repository boundary mocked |
| Azure services | Not contacted | Provider boundaries mocked |
| Docker | Not installed | Not used |

The full reports are committed at
[`baseline-mvp-v1.json`](../../benchmarks/results/baseline-mvp-v1.json),
[`after-mvp-v1.json`](../../benchmarks/results/after-mvp-v1.json), and
[`comparison-mvp-v1.json`](../../benchmarks/results/comparison-mvp-v1.json).

## Method

### Workload and dataset

The dataset is small, deterministic, and bilingual (Thai, English, mixed):
12 synthetic plain-text documents (38,961 bytes), 32 queries (30 answerable,
2 unanswerable), classifications `Internal` 9 / `Confidential` 2 / `Restricted`
1, and 36 chunks when processed by the production chunker with
`max_tokens=500`, `overlap_tokens=0`, `cl100k_base`. It is immutable and
checksum-verified by the dataset loader. It is not a quality or release-gate
dataset.

Default full-run parameters:

| Parameter | Value |
|---|---:|
| Health requests (sequential) | 300 |
| Question requests (single-user sequential) | 200 |
| Concurrent question load | concurrency 8, 5 seconds |
| Concurrent ingestion load | concurrency 4, 5 seconds, separate worker process |
| Mixed load | concurrency 8 questions + concurrency 4 ingestion, 5 seconds |
| Component cycles | 8 passes over 12 documents |
| Stage-profile cycles | 3 passes over 12 documents / 32 queries |
| Embedding dimensions | 3072 (production default) |
| HTTP execution | Production `create_app` in a separate uvicorn subprocess |
| Failure/error injection | None; measured error rate should be 0 |

### Mock provider boundary and real-provider distinction

All numbers below are **mock-provider performance**. No network call was made
to Azure OpenAI, Azure AI Search, Azure Document Intelligence, PostgreSQL,
Service Bus, or Entra ID.

| Boundary | What the benchmark uses | Real latency not measured |
|---|---|---|
| Embedding | `BenchmarkEmbeddingProvider` deterministic vectors, no network | Azure OpenAI embeddings, token limits, rate limits |
| Generation | `BenchmarkLLMProvider` deterministic `rag-v1` JSON, no token generation | Azure OpenAI chat completion latency and quota |
| Search | Production `AzureSearchProvider` over `MockSearchClient` lexical scoring | Azure AI Search BM25/vector query, semantic reranker, network |
| Persistence | `BenchmarkDocumentRepository` in-memory pydantic copies | PostgreSQL connection setup, queries, transactions |
| PDF parsing | Not exercised (TXT only) | Azure Document Intelligence layout extraction |
| Authentication | Test resolver seam accepts one synthetic token | Entra ID JWT/JWKS verification |
| Upload HTTP | Not available in production application | `POST /api/v1/documents` multipart handling |

Mock providers yield at async boundaries with zero simulated latency. That
intentionally makes application CPU, object construction, repository calls, and
request serialization visible; it does not model provider latency or network
variance. See [the benchmark overview](../../benchmarks/README.md) for the
scenario table and metric definitions.

### Metrics

- `throughput_per_second` = successful operations / elapsed wall seconds.
- `error_rate` = failed operations / total attempts. Failed operations include
  transport errors, non-200 HTTP responses, invalid response bodies, and
  unexpected ingestion statuses. Successful requests are the latency sample.
- `avg_ms`, `p50_ms`, `p95_ms`, `p99_ms`, `min_ms`, `max_ms`: percentiles use
  linear interpolation between order statistics.
- Stage profiles use production OpenTelemetry spans (`qa_stage_profile`),
  production retrieval diagnostics (`retrieval_stage_profile`), or timing
  wrappers around production components (`ingestion_stage_profile`).
- Resource sampling reads Linux `/proc/<pid>/stat` and `/proc/<pid>/status`
  (`cpu_seconds`, `cpu_percent`, `rss_kb`, `peak_rss_kb`) for the HTTP server
  process and worker processes; in-process components use `time.process_time`
  and process RSS. RSS includes the Python benchmark harness and imported
  libraries, not only service state.
- Error rates were 0 in every scenario in both committed runs.

## Baseline Results (Before Optimization)

Committed report:
[`benchmarks/results/baseline-mvp-v1.json`](../../benchmarks/results/baseline-mvp-v1.json).

### Scenario metrics

| Scenario | Workload | n | Error rate | Avg ms | p50 ms | p95 ms | p99 ms | Throughput/s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `api_health` | 300 sequential `GET /health` | 300 | 0.000 | 1.054 | 0.981 | 1.474 | 1.744 | 948.367 |
| `document_upload` | 96 intake operations (12 docs × 8 cycles) | 96 | 0.000 | 0.109 | 0.095 | 0.157 | 0.274 | 9,115.090 |
| `document_ingestion` | 96 pipeline runs (single-user component) | 96 | 0.000 | 3.374 | 2.235 | 13.305 | 14.067 | 296.358 |
| `embedding_generation` | 96 document embedding calls, 36 chunks/pass | 96 | 0.000 | 0.500 | 0.322 | 2.426 | 2.547 | 1,965.785 |
| `retrieval` | 256 orchestrator queries (32 × 8) | 256 | 0.000 | 6.233 | 6.043 | 7.189 | 7.844 | 160.428 |
| `question_answering_single` | 200 sequential HTTP questions | 200 | 0.000 | 9.113 | 8.882 | 10.862 | 12.944 | 109.393 |
| `question_answering_concurrent` | 5 s, concurrency 8 | 556 | 0.000 | 72.178 | 63.419 | 145.261 | 172.422 | 110.664 |
| `concurrent_ingestion` | 5 s, concurrency 4, worker subprocess | 1,584 | 0.000 | 12.349 | 10.888 | 20.045 | 21.576 | 315.891 |
| `mixed_ingestion_and_questions` (questions) | 5 s, 8 question workers + 4 ingestion workers | 550 | 0.000 | 73.549 | 63.727 | 144.953 | 183.051 | 108.560 |
| `mixed_ingestion_and_questions` (ingestion) | Same 5 s window, worker subprocess | 1,408 | 0.000 | 13.855 | 11.626 | 24.598 | 33.421 | 281.546 |

Observed dispositions confirm both answer and abstention paths were exercised,
not only happy-path requests: `question_answering_single` returned 188 answered
/ 12 abstained; `question_answering_concurrent` 522 answered / 34 abstained;
`mixed_ingestion_and_questions` 516 answered / 34 abstained. The 2 unanswerable
queries out of 32 produce the expected abstention share.

### Resource consumption

| Scenario | Process | CPU seconds | CPU % of elapsed | RSS / peak RSS |
|---|---|---:|---:|---:|
| `api_health` | HTTP server | 0.150 | 47.42% | 197,076 KB / 197,076 KB |
| `question_answering_single` | HTTP server | 1.730 | 94.62% | 197,512 KB / 197,512 KB |
| `question_answering_concurrent` | HTTP server | 4.930 | 98.12% | 198,240 KB / 198,240 KB |
| `mixed_ingestion_and_questions` | HTTP server | 5.010 | 98.88% | 198,312 KB / 198,312 KB |
| `mixed_ingestion_and_questions` | Ingestion worker | 4.954 | 99.06% | 173,496 KB peak |
| `concurrent_ingestion` | Ingestion worker | 5.119 | 102.09% | 174,440 KB peak |
| `document_upload` | Component process | 0.010 | n/a | 171,860 KB |
| `document_ingestion` | Component process | 0.309 | n/a | 172,136 KB |
| `embedding_generation` | Component process | 0.047 | n/a | 171,884 KB |
| `retrieval` | Component process | 1.631 | n/a | 172,152 KB |

The HTTP server reaches ~98% of one CPU at concurrency 8 with the mock stack;
the concurrent ingestion worker also saturates one CPU. Absolute RSS includes
the interpreter and imported SDKs and is a relative snapshot, not a production
memory target.

### Stage profiles (baseline)

Ingestion (`n=36`; total avg 2.940 ms, p50 1.902 ms, p95 11.796 ms):

| Stage | Avg ms | p50 ms | p95 ms | Share of average |
|---|---:|---:|---:|---:|
| `chunk` | 1.434 | 0.826 | 6.306 | 48.8% |
| `search_index` (production mapping + mock upload) | 0.732 | 0.483 | 2.207 | 24.9% |
| `other` (batching/validation/model build) | 0.488 | 0.324 | 2.237 | 16.6% |
| `embedding_provider` (mock) | 0.167 | 0.109 | 0.775 | 5.7% |
| `repository` | 0.097 | 0.092 | 0.128 | 3.3% |
| `parse` | 0.023 | 0.017 | 0.059 | 0.8% |

Per ingestion job: 1 `get_version` + 3 `update_version_status` repository
operations and 1 index-identity fetch (`get_index`); all chunks are indexed in
36 seeded chunks and 108 stage-profile chunks.

Retrieval (`n=96`; total avg 6.160 ms, p50 6.027 ms, p95 7.038 ms):

| Stage | Avg ms | p50 ms | p95 ms | Share of average |
|---|---:|---:|---:|---:|
| `search` (SDK request model + mock SDK search) | 5.392 | 5.365 | 5.702 | 87.5% |
| `index_identity` | 0.210 | 0.197 | 0.265 | 3.4% |
| `repository` (per-result re-check) | 0.180 | 0.101 | 0.643 | 2.9% |
| `embedding` (mock query embedding) | 0.175 | 0.168 | 0.204 | 2.8% |
| `other` | 0.101 | 0.086 | 0.204 | 1.6% |
| `ranking` | 0.089 | 0.065 | 0.257 | 1.4% |
| `normalize` (Thai/English query analysis) | 0.014 | 0.013 | 0.019 | 0.2% |

Per query: 1 embedding call, 1 index-identity lookup, 1 search call, and
4.125 repository `get_version` reads on average (4.125 results/query).

Question-answering service (`n=96`; total avg 6.794 ms, p50 6.677 ms, p95
8.165 ms):

| Stage | Avg ms | p50 ms | p95 ms | Share of average |
|---|---:|---:|---:|---:|
| `rag.retrieval` | 5.914 | 5.876 | 6.192 | 87.0% |
| `rag.post_retrieval_check` | 0.387 | 0.236 | 1.460 | 5.7% |
| `other` (interpretation/span overhead) | 0.302 | 0.303 | 0.367 | 4.4% |
| `rag.citation_validation` | 0.109 | 0.107 | 0.122 | 1.6% |
| `rag.generation` (mock LLM) | 0.074 | 0.066 | 0.121 | 1.1% |
| `rag.context_assembly` | 0.019 | 0.019 | 0.024 | 0.3% |

Per question: 10.125 repository operations total (5.062 `get_version` + 5.062
`get_latest_version`), 1 index-identity call, 1 search call, 1 mock embedding
call, and 0.938 mock LLM calls on average (0.938 citations/question).

## Bottleneck Analysis

### B1. Azure SDK `VectorizedQuery` construction serialized 3072 floats per query — **fixed**

Evidence: `search` was 5.392 ms of the 6.160 ms retrieval average (87.5%); QA
`rag.retrieval` was 5.914 ms of 6.794 ms. Profiling the search stage showed the
CPU time inside `VectorizedQuery(vector=query_vector, ...)` construction: the
installed `azure-search-documents` 12.1.0 model constructor `_serialize`s every
one of the 3072 floats recursively at construction time. The mock SDK search
itself was sub-millisecond; the cost was application-side SDK model setup, not
network latency and not the mock provider. This is a real production CPU cost
on every query that embeds a 3072-dimension query vector.

Impact: ~5 ms per query of pure Python CPU before any Azure network request;
under concurrency it consumes the event loop and drives the observed ~98% CPU
saturation.

### B2. Evidence guard performed two repository reads per active candidate — **fixed**

Evidence: `qa_stage_profile` showed 10.125 repository operations per question
(5.062 candidates/citations × 2 reads) and `rag.post_retrieval_check` +
`rag.citation_validation` took 0.496 ms of 6.794 ms with in-memory
pydantic-copy mocks. More importantly, each repository call in the PostgreSQL
adapter opens a new connection (`PostgresDatabase.connection`), so each
question also carried ~10 connection establishments. In production this would
likely dwarf the in-memory measurement.

Impact: halving repository reads reduces both database round trips and
connection churn by 50% for the evidence-checking stages; the measured mock
saving is modest (post-retrieval 0.387 → 0.231 ms; citation 0.109 → 0.071 ms)
but the database-call reduction is structural: 10.125 → 5.062 operations per
question.

### B3. Index identity is fetched and verified on every search and index call — **open**

Evidence: `AzureSearchProvider.search` calls `_load_and_verify_index_identity`
on every query (1 `get_index` management call/query, 0.210 ms in the mocking
diagnostics stage); `index_chunks` also fetches it per ingestion job (1 call per
job). With mock SDK that is cheap; against real Azure AI Search it is an extra
control-plane request and response/schema validation on the hot query path.

Why not changed here: caching identity verification changes fail-closed
freshness semantics (a mutated or deleted index could be masked until cache
expiry). It needs an explicit bounded TTL/refresh policy, configuration or
constant decision, and mismatch tests before changing. Recommended next step.

### B4. Chunking dominates ingestion CPU — **open**

Evidence: chunking is 1.434 ms of 2.940 ms average ingestion time (48.8%;
p95 6.306 ms of 11.796 ms) with the production tiktoken `cl100k_base`
tokenizer, while parsing is 0.023 ms and provider work is mocked. The long Thai
manual drives the tail (ingestion p50 2.235 ms vs p95 13.305 ms). The chunker
repeatedly encodes growing slices for grouping and final token counts.

Why not changed here: changing token counting or grouping risks changing exact
chunk boundaries, IDs, and stored `token_count` metadata. A safe optimization
(caching/reusing already-computed exact slice counts) needs property tests
comparing chunk output byte-for-byte across the existing fixtures before it can
be considered low risk; tracked as a follow-up rather than silently changing
chunking semantics.

### B5. PostgreSQL opens a connection per repository operation — **open, not measurable locally**

Evidence: source review of
[`PostgresDatabase.connection`](../../src/aksara/repositories/database.py)
shows `AsyncConnection.connect()` for every repository call. Ingestion uses 4
repository operations per job; QA uses 5.062 per question after B2. Every
operation therefore pays connection setup/auth/TLS latency in a deployed
environment on top of the SQL round trip. This is the largest expected
production bottleneck not represented in the mock numbers.

Why not changed here: no PostgreSQL server is available in the benchmark
environment (all 19 PostgreSQL integration tests are skipped), so a connection
reuse change could not be measured or concurrency-tested here. Adding pooling
or a long-lived connection requires a design decision about concurrency and
transactions; it should follow a PostgreSQL benchmark with an explicit
owner/review.

### B6. Single-process event-loop saturation under concurrency — **observed, not a defect alone**

Evidence: HTTP server CPU reaches 98.12% at question concurrency 8 and 98.88%
in the mixed workload; concurrent ingestion worker reaches 99–102% of one CPU.
Concurrent ingestion throughput (315.9 jobs/s at concurrency 4) is close to the
single-user component throughput (296.4 jobs/s), showing that synchronous
chunking/tokenization inside async jobs limits one worker process. Similarly,
concurrent question throughput saturates around 110 req/s baseline (408 req/s
after removing the 5 ms CPU cost). This is expected for one Python process with
CPU-bound work; horizontal scaling of API instances and ingestion workers is
the mitigation, not in-process threading. Worker concurrency did not reduce
latency below single-user p50 either: p50 10.888 ms concurrent vs 2.235 ms
single-staged pipeline (workload/worker process differences and CPU sharing
with the load generator account for part of the gap).

### B7. HTTP overhead and missing upload route

- Health p50 is 0.981 ms baseline (1.053 ms after), consistent with FastAPI +
  middleware + loopback HTTP overhead; no slow dependency is involved.
- Single-user HTTP QA adds ~1.9–2.2 ms over in-process QA (baseline 8.882 vs
  6.677 ms; after 3.069 vs 1.211 ms). That is expected HTTP framework, JSON,
  bearer-seam, and logging overhead, not a blocking operation.
- The production application still has no `POST /api/v1/documents` route
  (gap G-01 in the [MVP gap analysis](../development/mvp-gap-analysis.md)).
  `document_upload` measures the production intake service path only
  (`validate_submission` → `build_stored_document` → repository create); HTTP
  multipart parsing, authorization, and upload idempotency are unmeasured.

### B8. Real provider latency is unmeasured

Embedding, search, reranking, generation, and PDF extraction are mocked by
design (constraint: use mock providers for isolated component benchmarks; no
paid API calls). Real Azure OpenAI embeddings/chat and Azure AI Search semantic
reranking will dominate end-to-end latency in production and must be measured
in a separate real-provider benchmark before comparing against NFR-4 targets
(p95 ≤ 8 s, p50 ≤ 4 s).

## Optimizations Applied and Before/After Results

| Change | Commit | File | Mechanism | Risk / behavior preservation |
|---|---|---|---|---|
| Avoid eager SDK vector float serialization | `281a996` | [`providers/azure_search.py`](../../src/aksara/providers/azure_search.py) | Construct `VectorizedQuery` with empty vector, then assign the validated `query_vector` through the SDK mapping interface (`vector_query["vector"] = query_vector`), bypassing per-element model normalization in the constructor | Same request payload fields and values; test asserts fields, `k_nearest_neighbors`, vector values, and `as_dict()` parity; existing provider/search tests pass |
| Single repository lookup for active evidence | `8fb8773` | [`generation/evidence.py`](../../src/aksara/generation/evidence.py) | For active candidates, fetch `get_latest_version` once; when it matches the chunk version and passes authorization/status/effective-date checks, return it directly. Only the outdated/mismatched path falls back to `get_version` for authorization-vs-outdated classification | Fail-closed authorization, effective-date and current-version checks unchanged; audit classification preserved; resilience test now injects repository failure on both lookup methods; full suite passes |

### Scenario comparison (baseline `da3125c` → after `8fb8773`)

| Scenario | Metric | Before | After | Change |
|---|---|---:|---:|---:|
| `question_answering_single` | avg ms | 9.113 | 3.183 | -65.07% |
| `question_answering_single` | p50 ms | 8.882 | 3.069 | -65.45% |
| `question_answering_single` | p95 ms | 10.862 | 4.413 | -59.37% |
| `question_answering_single` | throughput/s | 109.393 | 311.699 | +184.94% |
| `question_answering_concurrent` | avg ms | 72.178 | 19.596 | -72.85% |
| `question_answering_concurrent` | p50 ms | 63.419 | 18.087 | -71.48% |
| `question_answering_concurrent` | p95 ms | 145.261 | 32.120 | -77.89% |
| `question_answering_concurrent` | throughput/s | 110.664 | 407.312 | +268.06% |
| `mixed_ingestion_and_questions` | avg ms (questions) | 73.549 | 20.825 | -71.69% |
| `mixed_ingestion_and_questions` | p50 ms (questions) | 63.727 | 18.529 | -70.92% |
| `mixed_ingestion_and_questions` | p95 ms (questions) | 144.953 | 34.017 | -76.53% |
| `mixed_ingestion_and_questions` | throughput/s (questions) | 108.560 | 383.382 | +253.15% |
| `qa_stage_profile` | avg ms | 6.794 | 1.338 | -80.31% |
| `qa_stage_profile` | p50 ms | 6.677 | 1.211 | -81.86% |
| `qa_stage_profile` | p95 ms | 8.165 | 2.239 | -72.58% |
| `retrieval` | avg ms | 6.233 | 0.839 | -86.54% |
| `retrieval` | p50 ms | 6.043 | 0.714 | -88.18% |
| `retrieval` | p95 ms | 7.189 | 1.700 | -76.35% |
| `retrieval` | throughput/s | 160.428 | 1,190.700 | +642.20% |
| `retrieval_stage_profile` | `search` avg ms | 5.392 | 0.103 | -98.1% |
| `qa_stage_profile` | `rag.retrieval` avg ms | 5.914 | 0.669 | -88.7% |
| `qa_stage_profile` | `rag.post_retrieval_check` avg ms | 0.387 | 0.231 | -40.3% |
| `qa_stage_profile` | `rag.citation_validation` avg ms | 0.109 | 0.071 | -34.9% |
| `qa_stage_profile` | repository operations/query | 10.125 | 5.062 | -50.0% |
| `question_answering_single` | server CPU seconds (200 req) | 1.730 | 0.490 | -71.7% |

Unchanged scenarios show small run-to-run noise and are not attributed to the
changes: `api_health` p50 0.981 → 1.053 ms (+7.34%, no changed code path);
`document_ingestion` p50 2.235 → 2.056 ms (-8.01%, no changed code path);
`concurrent_ingestion` p50 10.888 → 10.809 ms (-0.73%); `embedding_generation`
p50 0.322 → 0.307 ms (-4.66%). `document_upload` p50 0.095 → 0.089 ms (-6.32%).
All error rates remain 0. The QA/retrieval improvements are far larger than
this noise and are consistent across every question and retrieval scenario.

The after report confirms the path mix stayed intact: 188/12 answered/abstained
in single-user QA, 1,914 answered / 126 abstained in concurrent QA (same
~93.8% answered share as baseline), and 5.062 repository operations per QA
query with `get_version` 0.0 and `get_latest_version` 5.062.

## Validation and Checks

Run on the benchmark worktree after the changes and documentation updates:

| Check | Command | Result |
|---|---|---|
| Format check | `.venv/bin/ruff format --check .` | Pass |
| Lint | `.venv/bin/ruff check .` | Pass |
| Strict type check | `.venv/bin/mypy` | Pass, 174 source files |
| Full test suite | `.venv/bin/pytest -q` | 571 passed, 19 skipped (PostgreSQL tests; unchanged skip reason) |
| Benchmark tests | `.venv/bin/pytest -q tests/benchmark` | 7 passed (dataset integrity, tamper rejection, metrics/compare, quick CLI smoke report) |
| Baseline run | `run --dataset ... --label baseline` | Exit 0, all scenario error rates 0 |
| After run | `run --dataset ... --label after` | Exit 0, all scenario error rates 0 |
| Comparison | `compare --before ... --after ... --markdown` | Generated committed comparison JSON and table |

No live Azure, PostgreSQL, or Docker checks were run. PostgreSQL integration
tests remain skipped without `AKSARA_TEST_DATABASE_URL`, consistent with the
[MVP baseline](../development/mvp-baseline.md).

## Reproduction

From a clean checkout on a comparable Linux host:

```bash
uv sync --frozen

# Optional quick verification (about 10 seconds)
.venv/bin/python -m aksara.benchmark run --quick \
  --dataset benchmarks/datasets/aksara-perf-v1 \
  --label quick --output /tmp/aksara-quick.json

# Full default benchmark (about 25-30 seconds locally)
.venv/bin/python -m aksara.benchmark run \
  --dataset benchmarks/datasets/aksara-perf-v1 \
  --label baseline --output /tmp/aksara-baseline.json

# Compare two reports
.venv/bin/python -m aksara.benchmark compare \
  --before benchmarks/results/baseline-mvp-v1.json \
  --after benchmarks/results/after-mvp-v1.json \
  --output /tmp/aksara-comparison.json --markdown

# Quality and benchmark checks
.venv/bin/ruff format --check .
.venv/bin/ruff check .
.venv/bin/mypy
.venv/bin/pytest -q
```

Use the same host, dependency lock, dataset, and run configuration when
comparing runs; CPU frequency scaling, background processes, and WSL2 scheduler
behavior cause several-percent variance on small scenarios.

## Limitations and Non-Claims

1. **Mock-only:** No Azure OpenAI, Azure AI Search, Azure Document
   Intelligence, PostgreSQL, Service Bus, or Entra ID call was made. Results
   isolate application-side overhead and deterministic provider contracts only.
2. **No production-scale claim:** The corpus is 12 documents / 36 chunks / 32
   queries and runs on a shared developer workstation. Peak/stress/soak profiles
   from the [benchmark plan](../evaluation/benchmark-plan.md) were not executed.
3. **No NFR target verdict:** NFR-4 latency targets apply to deployed,
   real-provider traffic; this baseline cannot pass or fail them.
4. **Unmeasured real components:** Provider network latency, semantic reranker,
   provider rate limits, PDF layout extraction, PostgreSQL connections/queries,
   JWT verification, and HTTP document upload are outside this run.
5. **Mock search is lexical-overlap only:** `MockSearchClient` ignores vector
   similarity and OData filter pushdown; it exercises adapter payload
   construction, mapping, authorization, and ordering, not Azure AI Search
   ranking quality or latency.
6. **Resource numbers are process-level:** RSS includes the Python runtime,
   SDK imports, and benchmark harness; CPU from `/proc` uses jiffy resolution
   (10 ms) for server scenarios. It is a relative comparison, not a memory
   budget.
7. **Run-to-run noise:** Small (<10%) changes on unchanged scenarios are noise;
   the committed comparison includes all scenarios and the unaffected ones are
   visible.
8. **Dataset scope:** Synthetic, fictional, UTF-8 TXT only; not a quality or
   security release-gate corpus.

## Recommended Next Steps

1. **Real-provider benchmark (`Planned`):** opt-in harness against a disposable
   Azure OpenAI + Azure AI Search environment with explicit cost guardrails,
   recording provider latency p50/p95 and token usage separately from
   application overhead.
2. **PostgreSQL benchmark and connection reuse (`Planned`):** measure connection
   setup and query round trips with a real disposable PostgreSQL instance; then
   decide on connection reuse/pooling for `PostgresDatabase` with concurrency
   and transaction tests. Expected high impact because repository calls remain
   ~5 per question and ~4 per ingestion job.
3. **Index identity cache (`Planned`):** add bounded-cache verification for
   `_load_and_verify_index_identity` with explicit TTL/invalidation and
   fail-closed mismatch tests to remove one management call per query/index.
4. **Chunker optimization (`Planned`):** reduce repeated tiktoken encoding
   while preserving exact chunk text, offsets, IDs, and token counts; verify
   byte-for-byte equality across existing fixtures and this dataset.
5. **Scale and load profiles (`Planned`):** run baseline/peak concurrency
   profiles (5/20 workers, longer durations) on a larger synthetic corpus and
   multiple worker processes to characterize horizontal scaling.
6. **Upload and auth endpoints (`Planned`):** once `POST /api/v1/documents` and
   real JWT verification exist (gaps G-01/G-04 in the gap analysis), add HTTP
   upload and authenticated-request benchmarks.

## Related Documents

- [Benchmark overview](../../benchmarks/README.md)
- [Benchmark dataset](../../benchmarks/datasets/aksara-perf-v1/README.md)
- [Committed results](../../benchmarks/results/README.md)
- [MVP gap analysis](../development/mvp-gap-analysis.md)
- [MVP baseline verification](../development/mvp-baseline.md)
- [Benchmark plan](../evaluation/benchmark-plan.md)
- [Non-functional requirements](../requirements/non-functional-requirements.md)
- [Retrieval specification](../specifications/retrieval.md)
- [Observability and cost](../design/observability-and-cost.md)
