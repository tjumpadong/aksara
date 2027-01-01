# Observability

## Purpose

This document describes how Aksara emits, configures, and inspects diagnostic telemetry for the MVP. It covers structured logs, request tracing, core metrics, token and cost estimates, privacy rules, and local visibility using the approved OpenTelemetry and JSON logging stack. It aligns with [observability and cost design](../design/observability-and-cost.md), the [operations and configuration specification](../specifications/operations-and-configuration.md), the [security specification](../specifications/security.md), and [ADR-0015](../decisions/adr-0015-mvp-security-baseline.md).

**Status:** structured logging, request tracing, core metrics, token/cost tracking, and local console export are `Implemented` for the application foundation, question path, document status route, JWT authentication middleware, retrieval, ingestion pipeline, and providers that exist in code. The HTTP upload route, the ingestion worker/queue, the fail-closed append-only audit sink, evaluation capture, and Langfuse wiring remain `Planned` or `TBD` and are listed under [Known limitations](#known-limitations).

## Telemetry at a Glance

| Signal | Implementation | Destination | Default |
|---|---|---|---|
| Structured JSON logs | `aksara.observability.logging.JsonLogFormatter` | stdout | Always on at `LOG_LEVEL` |
| Traces (OpenTelemetry) | `aksara.observability.tracing` | OTLP/HTTP and/or console | No exporter unless configured |
| Metrics (OpenTelemetry) | `aksara.observability.metrics` | OTLP/HTTP and/or console | No exporter unless configured |
| Token and cost records | `QueryUsage.estimated_cost_usd`, logs, metrics | JSON log + metrics | Cost rate settings default to disabled |
| Local inspection | JSON stdout logs + OTel console exporters | Developer terminal | Console export off by default |

Diagnostic telemetry is best effort: exporter failure never blocks a query, ingestion, or response. Security audit logging remains a separate concern (see [Security specification](../specifications/security.md)).

## Structured Logging

Logs are single-line JSON objects written to stdout. The schema is stable: unknown fields passed as logging extras are dropped, and credential-shaped substrings are redacted centrally in the formatter.

| Field | Meaning |
|---|---|
| `timestamp` | UTC ISO-8601 event time |
| `level` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `logger` | Python logger name (`aksara.api`, `aksara.ingestion`, `aksara.retrieval`, `aksara.generation`) |
| `service`, `environment` | From `APP_NAME` and `APP_ENV` |
| `message`, `event` | Stable event name |
| `request_id` | `X-Request-ID` for HTTP requests, an opaque generated correlation ID for background ingestion, or `-` at startup |
| `trace_id`, `span_id` | Active OpenTelemetry span identifiers, or `-` when no span is active |
| Safely typed extras | Allow-listed fields only: `outcome`, `reason_code`, `error_code`, `error_type`, `stage`, `duration_ms`, `attempt`, counts, `model_id`, `prompt_version`, `pipeline_version`, token counts, `estimated_cost_usd`, opaque `document_id`/`version_id`/`chunk_id`/`citation_id`, `http_method`, `http_route`, `status_code`, and `configuration_setting` |

### Event catalog

| Area | Events |
|---|---|
| API requests | `api.request.completed` (one per request with method, route template, status, outcome, duration); `http.request_failed`, `request_validation_failed`, `request_failed`, `configuration_unavailable`, `unhandled_error` (typed error code, no payload); `query.dependency_unavailable` |
| Document ingestion | `ingestion.started`; `ingestion.parse.completed`, `ingestion.chunk.completed`, `ingestion.embedding.completed`, `ingestion.index.completed` (stage, duration, counts); `ingestion.stage_failed`; `ingestion.retry_scheduled`; `ingestion.completed`; `ingestion.failed` |
| Embedding generation | `embedding.completed`, `embedding.failed` (ingestion batch); `retrieval.embedding.completed`, `retrieval.embedding.degraded`, `retrieval.embedding.failed`, `retrieval.embedding.retry` (query embedding) |
| Retrieval | `retrieval.completed`, `retrieval.failed` (RAG retrieval stage and retrieval orchestrator); `retrieval.search.completed` and `retrieval.search.retry` (search adapter) |
| LLM generation | `llm.completed` (model, input/output tokens, finish reason, duration, cost when configured); `llm.failed`; `llm.timeout`; `llm.provider_error`; `llm.retry_scheduled`; `query.completed` (disposition, reason code, counts, tokens, cost) |
| Audit (separate logger) | Structured `aksara.audit` events for authentication success/failure, query/document-status authorization, post-retrieval denials, citation withholding, and prompt-injection signals (identifier-only fields) — fail-closed append-only sink remains `Planned`; see [Known limitations](#known-limitations) |

Example `query.completed` record (synthetic values):

```json
{"timestamp":"2027-01-01T12:00:00.123456+00:00","level":"INFO","logger":"aksara.generation","service":"aksara","environment":"development","message":"query.completed","request_id":"9b2c4d5e6f708192a3b4c5d6e7f80910","trace_id":"4bf92f3577b34da6a3ce929d0e0e4736","span_id":"00f067aa0ba902b7","event":"query.completed","outcome":"answered","model_id":"azure-openai/chat","prompt_version":"rag-v1","input_tokens":307,"output_tokens":24,"passage_count":3,"context_tokens":46,"truncated":false,"degraded":false,"duration_ms":1.224,"estimated_cost_usd":0.000806}
```

### Privacy and redaction

- **No content by default.** Logs never include document text, chunk text, titles or section paths derived from content, prompts, completions, embeddings, raw query/question text, or provider SDK payloads.
- **No credentials.** Bearer tokens, JWTs, passwords, API keys, authorization headers, cookies, and connection strings are never logged. `JsonLogFormatter` additionally redacts bearer/basic/token/password-shaped substrings, including quoted values, in message, allowed string extras, and exception text as defense in depth.
- **Allow-list extraction.** Only fields named in `LOG_EXTRA_FIELDS` are copied from a log record; any other extra is discarded.
- **Safe identifiers only.** Opaque `request_id`, `document_id`, `version_id`, `chunk_id`, and `citation_id` values are allowed. Metric attributes never use these unbounded identifiers.
- **Routes, not raw paths.** API logs record the matched route template (for example `/api/v1/questions`) or `unmatched`, never the raw path, query string, or request body.
- **Sanitized spans.** Before export, spans drop `exception` events, clear error status descriptions, and strip query strings from URL attributes and query-only attributes.
- **Stack traces** are retained only in diagnostic logs (redacted), never in API responses.

Tests scan formatted logs, span attributes, span events, and status descriptions for synthetic canary questions, document content, titles, query strings, and provider error text.

## Request Tracing

OpenTelemetry spans are emitted when an exporter is configured. FastAPI requests are instrumented automatically (health and readiness probes are excluded). Custom spans cover the documented workflow:

```mermaid
flowchart TD
    API["API request span (FastAPI) — request.id, http.route, status"] --> AUTH["auth.resolve"]
    API --> Q["rag.query — request.id, prompt version, language"]
    Q --> R["rag.retrieval"]
    R --> E["retrieval.embedding"]
    R --> S["retrieval.search"]
    Q --> P["rag.post_retrieval_check"]
    Q --> C["rag.context_assembly"]
    Q --> G["rag.generation"]
    G --> CV["rag.citation_validation"]
```

| Trace | Span tree | Key attributes |
|---|---|---|
| Question path | API server span → `auth.resolve`, `rag.query` → `rag.retrieval` → `retrieval.embedding`, `retrieval.search`; `rag.generation` → `rag.citation_validation` | IDs (`request.id`, opaque document/chunk IDs where applicable), language, model `model_id`, prompt version, counts, token counts, truncation/degraded flags, outcomes, error codes |
| Ingestion pipeline | `ingestion.process` → `ingestion.parse`, `ingestion.chunk`, `ingestion.embedding` → `embedding.generate`, `ingestion.index` | `request.id`, version/document IDs (opaque), pipeline version, model ID, page/chunk/attempt counts, outcome, error code |
| Retrieval orchestrator | `retrieval.query` | `request.id`, outcome, result count, error code |
| Search adapter | `retrieval.embedding`, `retrieval.search` | Embedding model ID, dense/reranker flags, candidate count, outcome |

### Correlation identifiers

- HTTP requests accept a valid `X-Request-ID` header (pattern `[A-Za-z0-9._-]{1,128}`) or generate a UUID hex ID; the ID is echoed in the response header and in `error.request_id`.
- The request ID is bound in context for the request and attached to every log line, span attribute (`request.id` on API and root spans), and `QueryUsage` record.
- Background ingestion without an HTTP request generates an opaque correlation ID for the processing call so all stage logs and spans share one identifier; the context is restored afterward.
- Direct non-HTTP calls to the RAG service and retrieval orchestrator also generate an opaque correlation ID when no request ID is supplied or bound, so spans, logs, and usage records still correlate.
- Logs include the active `trace_id` and `span_id`, linking logs to traces without logging content.
- No span sampling is configured in the MVP; when an exporter is enabled, spans (including error paths) are exported. Sampling can be added later without changing span names or attributes.

Span attributes and log fields contain only identifiers, outcomes, counts, durations, model/config versions, and error codes. They never include query text, document content, prompts, completions, tokens-as-content, or raw provider errors.

## Core Metrics

Metrics use the OpenTelemetry SDK and are exported through the configured OTLP and/or console readers. Instruments live in `src/aksara/observability/metrics.py`.

| Metric | Type | Unit | Attributes | Purpose |
|---|---|---|---|---|
| `aksara.http.request.count` | Counter | 1 | `http.method`, `http.route`, `http.status_code`, `outcome` (`success`, `client_error`, `server_error`) | Request count and HTTP error rate |
| `aksara.http.request.duration` | Histogram | ms | `http.method`, `http.route` | Request latency |
| `aksara.errors` | Counter | 1 | `stage`, `error_code` | Error rate by stage (API, ingestion, embedding, retrieval, LLM) |
| `aksara.retries` | Counter | 1 | `stage`, `error_code` | Retry rate by stage |
| `aksara.ingestion.duration` | Histogram | ms | `outcome` (terminal status such as `active`, `indexed`, `failed`) | Ingestion duration |
| `aksara.ingestion.stage.duration` | Histogram | ms | `stage` (`parse`, `chunk`, `embedding`, `index`), `outcome` | Ingestion stage latency |
| `aksara.embedding.duration` | Histogram | ms | `model_id`, `outcome` | Embedding generation latency (ingestion batch and query embedding) |
| `aksara.retrieval.duration` | Histogram | ms | `outcome` (`ok`, `empty`, `error`) | Retrieval latency |
| `aksara.retrieval.results` | Histogram | 1 | `outcome` | Retrieval result count per request |
| `aksara.llm.duration` | Histogram | ms | `model_id`, `outcome` | LLM generation latency (including retries) |
| `aksara.llm.tokens` | Counter | 1 | `model_id`, `kind` (`input`, `output`) | Token usage |
| `aksara.llm.estimated_cost` | Counter | USD | `model_id` | Estimated LLM generation cost (only when pricing is configured) |
| `aksara.query.outcomes` | Counter | 1 | `disposition`, `reason_code` | Answer/abstention/withholding rates |

Derived indicators:

- **HTTP error rate** = `sum(aksara.http.request.count{outcome="server_error"})` / `sum(aksara.http.request.count)`. Client errors are reported separately with `outcome="client_error"`.
- **Stage error rate** = `aksara.errors` for a `stage` divided by the corresponding operation count (HTTP requests for `api`, ingestion attempts/completions for `ingestion`, retrieval requests for `retrieval`, LLM calls for `llm`).
- **Abstention rate** = `aksara.query.outcomes{disposition="abstained"}` / total query outcomes.
- **Citation validation failure/withholding rate** = query outcomes whose `reason_code` is `citation_validation_failed`, `unknown_citation`, `unauthorized_citation`, or `outdated_evidence` divided by total query outcomes.
- **Median and p95 latency** are computed from histogram data in the configured telemetry backend or console snapshots.

### Cardinality and privacy

- Metric labels are bounded: route templates (or `unmatched`), HTTP status codes, fixed stage/outcome/kind values, configured model IDs, and enum error/reason codes.
- No user ID, principal, question text, document title, document/chunk ID, or error message is used as a metric attribute.
- Error codes come from typed exception `code` class attributes or exception type names; provider messages are never used.

## Token and Estimated Cost Tracking

- `QueryUsage` (server-side usage record, not part of the shared `Answer` contract) records `input_tokens`, `output_tokens`, model, prompt version, duration, counts, flags, and `estimated_cost_usd` when pricing is configured.
- `query.completed` and `llm.completed` logs include token counts, and `estimated_cost_usd` when configured.
- Metrics record token usage (`aksara.llm.tokens`) and estimated cost (`aksara.llm.estimated_cost`).

Estimate formula:

```text
estimated_cost_usd =
  (input_tokens  * AKSARA_LLM_INPUT_COST_PER_MILLION_USD
 + output_tokens * AKSARA_LLM_OUTPUT_COST_PER_MILLION_USD) / 1_000_000
```

Cost settings:

| Setting | Default | Description |
|---|---:|---|
| `AKSARA_LLM_INPUT_COST_PER_MILLION_USD` | `0` | Input token rate in USD per million tokens |
| `AKSARA_LLM_OUTPUT_COST_PER_MILLION_USD` | `0` | Output token rate in USD per million tokens |

When both rates are `0`, pricing is treated as unconfigured: `estimated_cost_usd` is `null`/`None` and the cost counter is not emitted, so an estimate is never fabricated silently. Exact model versions and prices remain an open decision (Q8 in [open questions](../decisions/open-questions.md)); set these rates for the deployed chat deployment once approved. Embedding token usage is not available through the current `EmbeddingProvider` contract, so the cost counter covers LLM generation only; embedding latency and vector input counts are still recorded.

## Observability Configuration

Existing settings keep their names. New settings use the `AKSARA_` prefix and are documented in `.env.example`.

| Setting | Default | Purpose |
|---|---:|---|
| `APP_NAME` | `aksara` | Log `service` field |
| `APP_ENV` | `development` | Log `environment` and telemetry resource environment |
| `LOG_LEVEL` | `INFO` | Root JSON log level |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset | OTLP/HTTP base endpoint; enables trace export to `/v1/traces` and metric export to `/v1/metrics` |
| `OTEL_SERVICE_NAME` | `aksara-api` | `service.name` resource attribute for traces and metrics |
| `AKSARA_OBSERVABILITY_CONSOLE_EXPORT` | `false` | Local visibility: print OpenTelemetry spans and periodic metric snapshots to stdout |
| `AKSARA_OBSERVABILITY_METRICS_INTERVAL_SECONDS` | `60` | Periodic metric export interval for console and OTLP readers |
| `AKSARA_LLM_INPUT_COST_PER_MILLION_USD` | `0` | Estimated input token price |
| `AKSARA_LLM_OUTPUT_COST_PER_MILLION_USD` | `0` | Estimated output token price |
| `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | unset | Retained from ADR-0011 but **not wired in the MVP** (no data is sent) |

Validation fails fast at startup when the metric interval is not positive or cost rates are negative.

### Langfuse decision

Langfuse settings and the dependency remain declared from [ADR-0011](../decisions/adr-0011-azure-technology-stack.md), but the MVP does not wire a Langfuse client. OpenTelemetry traces, metrics, and JSON logs are the single telemetry path; adding Langfuse would introduce another platform, and its default trace capture includes prompts/completions that conflict with the privacy baseline unless separately redacted. Wiring or removing Langfuse remains a follow-up decision.

## Local Visibility

No cloud subscription, collector, or custom dashboard is required.

### JSON logs

Run the API locally as described in [Local development](../development/local-development.md):

```bash
uv run uvicorn aksara.main:app --reload
```

Each log line on stdout is JSON with the schema above. Pipe through your preferred viewer (`jq`, `python -m json.tool`, or your terminal scrollback). Use `X-Request-ID` on requests to correlate a response with its logs and error envelope:

```bash
curl -i -H 'X-Request-ID: local-demo-1' http://127.0.0.1:8000/health
```

### Local spans and metrics with the OTel console exporters

Enable the built-in console exporters for a local run. No new platform is added:

```bash
AKSARA_OBSERVABILITY_CONSOLE_EXPORT=true \
AKSARA_OBSERVABILITY_METRICS_INTERVAL_SECONDS=5 \
uv run uvicorn aksara.main:app --reload
```

- Spans print to stdout as soon as each request/stage finishes (`SimpleSpanProcessor` + `ConsoleSpanExporter`).
- Metric snapshots print every configured interval (`ConsoleMetricExporter`).
- Logs and console spans share `request_id`, `trace_id`, and `span_id` for correlation.
- Keep `AKSARA_OBSERVABILITY_CONSOLE_EXPORT=false` in shared or deployed environments; console output is for local diagnostics only.

### OTLP export

Set `OTEL_EXPORTER_OTLP_ENDPOINT` to any OTLP/HTTP-compatible endpoint (a local collector or, in deployed environments, the approved Azure Monitor OTLP ingestion endpoint) to export traces to `<endpoint>/v1/traces` and metrics to `<endpoint>/v1/metrics`. If both OTLP and console export are enabled, both destinations receive telemetry. When neither is configured, the OpenTelemetry API is a no-op for export and application behavior is unaffected.

## Operational Behavior and Testing

- **Exporter unavailable:** diagnostic telemetry is best effort. Batch span and periodic metric exporters drop or retry according to the OpenTelemetry SDK; requests and ingestion never fail because telemetry export failed.
- **No exporter configured:** log formatter still emits JSON to stdout; trace/metric instruments become no-ops with no background export threads.
- **Privacy regression checks:** tests scan logs, span attributes, and metric attributes for synthetic canary queries, document content, titles, credentials, and provider error text.
- **Validation commands:**

```bash
uv run pytest tests/test_observability_logging.py tests/test_observability_metrics.py tests/test_observability_tracing.py
uv run ruff check .
uv run mypy
```

## Known limitations

- The HTTP upload route and ingestion worker/queue do not exist yet; their upload/queue spans and metrics are `Planned` with those features.
- Ingestion spans/logs are emitted by `IngestionPipeline.process` and the embedding batcher; a worker process would add queue delivery/attempt telemetry when implemented.
- `auth.resolve` spans cover JWT/JWKS verification and route authentication; live Entra ID/JWKS behavior has not been verified.
- Audit events are structured records on the `aksara.audit` logger, not a separate fail-closed append-only audit sink. When the audit sink is implemented, it must remain separate from diagnostic telemetry.
- Langfuse is not wired; per-stage embedding/search cost attribution and sampling configuration are deferred.
- Metric snapshots and traces are not stored by the application itself; retention and access control belong to the configured OTLP backend.

## Related Documents

- [Observability and cost design](../design/observability-and-cost.md)
- [Operations and configuration specification](../specifications/operations-and-configuration.md)
- [Security specification](../specifications/security.md)
- [Runbook](RUNBOOK.md)
- [Local development](../development/local-development.md)
- [ADR-0011: Azure technology stack](../decisions/adr-0011-azure-technology-stack.md)
- [ADR-0015: MVP security baseline](../decisions/adr-0015-mvp-security-baseline.md)
- [MVP gap analysis](../development/mvp-gap-analysis.md)
