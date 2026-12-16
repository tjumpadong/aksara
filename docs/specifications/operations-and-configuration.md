# Operations and Configuration Specification

## Purpose

This specification defines implementation-ready MVP operational behavior: synchronous versus asynchronous paths, retry/timeouts, configuration settings, error mapping, health/readiness, and telemetry. It aligns with the shared contracts, ADR-0011, ADR-0013, and ADR-0015.

## Runtime paths

| Path | Mode | Behavior |
|---|---|---|
| `POST /api/v1/documents` | Asynchronous processing | Validate synchronously; persist `stored`; enqueue; return `202 Accepted`; worker processes via Service Bus |
| `GET /api/v1/documents/{document_id}` | Synchronous read | Return latest version status/metadata to a caller allowed to read the document |
| `POST /api/v1/questions` | Synchronous query | Authenticate, retrieve, generate, validate citations, return `Answer` or typed error |
| `GET /health` | Synchronous liveness | Existing `HealthResponse` unchanged; only anonymous endpoint |
| Evaluation harness | Offline/batch | Calls the query path with pinned config/corpus; server-side capture joined by request ID |

No `ready`, update, archive, delete, reindex, or evaluation HTTP routes exist in the MVP API contract.

## Retry and timeout behavior

### Ingestion

- Worker retries transient failures (repository unavailable, storage/parser timeout/5xx, embedding 429/5xx/timeout, search indexing timeout/5xx) with bounded exponential backoff and jitter:
  - `AKSARA_INGEST_MAX_ATTEMPTS=5`
  - base `AKSARA_INGEST_RETRY_BASE_SECONDS=30`, factor 2, cap `AKSARA_INGEST_RETRY_MAX_SECONDS=1800`, +/-20% jitter.
  - Status `retry_pending` during wait; after exhaustion `failed` (`retries_exhausted`) and message dead-lettered with identifier-only diagnostics.
- Permanent failures never retry automatically: `failed` with safe `VersionFailure` code/message; duplicate delivery is idempotent via deterministic `chunk_id` and status checks.
- Reconciliation: `stored` versions older than 120 seconds are re-enqueued by a periodic sweep; activation sweep every `AKSARA_ACTIVATION_SWEEP_SECONDS=60`.
- Upload validation errors are synchronous (`400`/`413`/`415`/`422`/`409`); invalid content never persists as retrievable.
- Service Bus queue: `AZURE_SERVICE_BUS_NAMESPACE`, queue `AZURE_SERVICE_BUS_INGESTION_QUEUE=ingestion`; max delivery count 5; DLQ on exhaustion.

### Query path

Each dependency call is bounded; retry only transient timeouts/429/5xx with small bounded retries. Never turn a failed dependency into an unfiltered/unvalidated answer.

| Setting | Default | Rule |
|---|---:|---|
| `AKSARA_SEARCH_TIMEOUT_SECONDS` | 5 | Azure AI Search call timeout |
| `AKSARA_SEARCH_MAX_RETRIES` | 1 | Retries for transient search failures |
| `AKSARA_EMBEDDING_TIMEOUT_SECONDS` | 10 | Query embedding timeout (lexical fallback if query embedding fails) |
| `AKSARA_EMBEDDING_MAX_RETRIES` | 2 | Transient embedding retries |
| `AKSARA_LLM_TIMEOUT_SECONDS` | 20 | Generation call timeout |
| `AKSARA_LLM_MAX_RETRIES` | 2 | Transient generation retries only |
| `AKSARA_AUTH_JWKS_CACHE_SECONDS` | 300 | JWKS cache; auth fail closed on refresh failure without key |

## API error mapping

Use the shared `ErrorResponse` envelope and codes in `src/aksara/api/errors.py`:

| Condition | HTTP / `error.code` |
|---|---|
| Malformed request syntax | `400 invalid_request` |
| Missing/invalid/expired token | `401 unauthorized` |
| Missing role/policy denial/document existence protected | `403 forbidden` (or `404 not_found` where contract permits and no existence leak) |
| Idempotency key reused with different payload | `409 conflict` |
| Upload exceeds size limit | `413 payload_too_large` |
| Unsupported media type/format | `415 unsupported_media_type` |
| Request schema/metadata/file validation failure | `422 validation_failed` with `details[]` |
| Unexpected server failure | `500 internal_error`, no stack trace/details |
| Required dependency unavailable (search, LLM, repository, queue/storage during request) | `503 dependency_unavailable` |
| Abstention / citation withheld / no evidence | `200 OK` with `Answer.disposition=abstained`, empty citations (not an error) |

Errors MUST NOT include stack traces, internal hostnames, document content, query text, or restricted document existence. Include `X-Request-ID` in headers and `error.request_id` in the envelope.

## Configuration

### Existing settings (preserve names)

`src/aksara/config.py` and `.env.example` already define: `APP_NAME`, `APP_ENV`, `LOG_LEVEL`, `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_KEY_VAULT_URL`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_VERSION`, `AZURE_OPENAI_CHAT_DEPLOYMENT`, `AZURE_OPENAI_EMBEDDING_DEPLOYMENT`, `AZURE_SEARCH_ENDPOINT`, `AZURE_SEARCH_INDEX_NAME`, `AZURE_STORAGE_ACCOUNT_URL`, `AZURE_STORAGE_CONTAINER`, `AZURE_SERVICE_BUS_NAMESPACE`, `AZURE_SERVICE_BUS_INGESTION_QUEUE`, `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT`, `DATABASE_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE`, `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME`, `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `POSTGRES_PASSWORD` (compose only).

Deployed secrets are resolved via workload identity/Key Vault, never printed or committed. Empty optional values are treated as unset (existing behavior).

### Required MVP settings to add (implementation PR)

The implementation PR that adds a feature MUST add these to `Settings` and `.env.example` (documentation-only change here does not modify those files). Missing required settings for a feature MUST fail with an error naming the setting; defaults below are safe starting values.

| Setting | Default | Purpose |
|---|---|---|
| `AKSARA_MAX_UPLOAD_BYTES` | `26214400` | Upload size limit (25 MiB) |
| `AKSARA_BUSINESS_TIMEZONE` | `Asia/Bangkok` | Inclusive effective-date evaluation |
| `AKSARA_INGESTION_PIPELINE_VERSION` | `mvp-1` | Pipeline version recorded with chunks/jobs |
| `AKSARA_CHUNK_MAX_TOKENS` | `500` | Chunk ceiling passed to `TextChunker` |
| `AKSARA_CHUNK_OVERLAP_TOKENS` | `0` | Chunk overlap default |
| `AKSARA_TOKENIZER_ENCODING` | `cl100k_base` | Pinned token counter |
| `AKSARA_THAI_TOKENIZER_ENGINE` | `newmm` | PyThaiNLP segmentation engine for lexical index/query |
| `AKSARA_EMBEDDING_DIMENSIONS` | `3072` | Pinned vector dimension; index identity check |
| `AKSARA_EMBEDDING_BATCH_SIZE` | `32` | Ingestion embedding batch size |
| `AKSARA_SEARCH_CANDIDATE_LIMIT` | `50` | Hybrid candidate pool |
| `AKSARA_SEARCH_RERANK_MIN_SCORE` | `2.0` | Semantic reranker cutoff (0–4) |
| `AKSARA_RETRIEVAL_RESULT_LIMIT` | `20` | `SearchQuery.limit` passed by question orchestration |
| `AKSARA_MAX_EVIDENCE_PASSAGES` | `8` | Context passage cap |
| `AKSARA_MAX_CONTEXT_TOKENS` | `6000` | Evidence token budget |
| `AKSARA_MAX_ANSWER_TOKENS` | `800` | `LLMRequest.max_output_tokens` |
| `AKSARA_PROMPT_VERSION` | `rag-v1` | Versioned prompt contract |
| `AKSARA_INGEST_MAX_ATTEMPTS` | `5` | Ingestion retry budget |
| `AKSARA_INGEST_RETRY_BASE_SECONDS` | `30` | Exponential retry base |
| `AKSARA_INGEST_RETRY_MAX_SECONDS` | `1800` | Retry delay cap |
| `AKSARA_ACTIVATION_SWEEP_SECONDS` | `60` | Activation/expiry sweep interval |
| `AKSARA_AUTH_JWKS_CACHE_SECONDS` | `300` | JWKS cache maximum |
| `AKSARA_AUTH_PRINCIPAL_CLAIM` | `sub` | Principal claim name |
| `AKSARA_AUTH_ROLES_CLAIM` | `roles` | Roles claim name |
| `AKSARA_AUTH_GROUPS_CLAIM` | `groups` | Groups claim name |
| `AKSARA_AUTH_DEPARTMENT_CLAIM` | `department` | Department claim name |
| `AKSARA_SEARCH_TIMEOUT_SECONDS` | `5` | Search timeout |
| `AKSARA_SEARCH_MAX_RETRIES` | `1` | Search retry budget |
| `AKSARA_EMBEDDING_TIMEOUT_SECONDS` | `10` | Embedding timeout |
| `AKSARA_EMBEDDING_MAX_RETRIES` | `2` | Embedding retry budget |
| `AKSARA_LLM_TIMEOUT_SECONDS` | `20` | Generation timeout |
| `AKSARA_LLM_MAX_RETRIES` | `2` | Generation retry budget |

Configuration rules:

- Validate numeric ranges at startup (for example rerank score `0 <= x <= 4`, `max_tokens > 0`, positive timeouts); invalid config fails fast and names the setting.
- Record prompt version, embedding/reranking model IDs, index name, tokenizer config, chunk/token limits, and thresholds in evaluation run manifests.
- Changing embedding model/dimensions, tokenizer config, chunking parameters, prompt version, or thresholds requires re-evaluation and, where index-affecting, reindexing.
- Preserve existing `Settings` behavior (`env_file=".env"`, case-insensitive, empty ignored, `extra="ignore"`); no environment-specific values in source.

## Health and readiness

- Preserve `GET /health` exactly as implemented (`HealthResponse`: `status`, `service`, `environment`, `version`); it is the only anonymous route.
- FR-11.6 readiness (`/ready`) is not in the shared API contract. Do not add an anonymous endpoint without a contract change. Internal startup/config validation and worker readiness checks should fail fast; `/ready` is tracked in [open questions](../decisions/open-questions.md) Q12.

## Observability

- Keep existing JSON logging (`JsonLogFormatter`) and OpenTelemetry instrumentation.
- Emit spans for stages: API request, auth, retrieval, post-retrieval auth check, context assembly, generation, citation validation, ingestion upload/queue, parse, chunk, embed, index, activation. Span attributes are IDs, counts, durations, outcomes, config/policy versions only; no query text/document content/prompts/completions/tokens/PII.
- Emit metrics/counters where supported: request/error rate, retrieval candidate/result counts, abstention rate, citation validation failure rate, ingestion status/attempts/queue age, stage latencies, token counts/cost estimates. No unbounded cardinals (no raw user/document titles).
- Audit events are separate and fail closed when unavailable; see [security specification](security.md). Dashboards, alerts, CI gates, and evaluation UI are excluded from the MVP.

## Operational failure scenarios

| Scenario | Expected behavior |
|---|---|
| Queue enqueue fails after storage | `503`; version stays `stored`; reconciliation re-enqueues after 120s; same idempotency key returns existing version |
| Worker crash mid-processing | Service Bus redelivery; idempotent chunk upsert; no duplicate chunks; activation only after complete index/status update |
| Embedding/model config mismatch | Fail closed `503`/`failed` with configuration error; never mix vector spaces |
| Search provider/LLM unavailable | `503 dependency_unavailable`; no unfiltered or ungrounded fallback |
| Semantic reranker timeout | Return RRF telemetry-degraded results if search succeeded; no unauthorized fallback |
| Repository unavailable during query validation | Fail closed `503` |
| Token/group overage | `403 forbidden` with `incomplete_identity_claims` |
| Missing required config for enabled feature | Fail fast with setting name; do not start the feature silently |

## Related Documents

- [ADR-0013](../decisions/adr-0013-ingestion-lifecycle-and-metadata.md)
- [ADR-0015](../decisions/adr-0015-mvp-security-baseline.md)
- [Ingestion specification](ingestion.md)
- [Retrieval specification](retrieval.md)
- [Security specification](security.md)
- [Local development](../development/local-development.md)
