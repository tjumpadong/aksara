# Observability and Cost Design

## Purpose

This document defines the telemetry and cost data Aksara must produce so that operators can detect failures, engineers can explain behavior, and owners can control spend. Observability is designed with privacy constraints from the start.

**MVP alignment.** ADR-0015 and the [operations specification](../specifications/operations-and-configuration.md) define the MVP baseline: structured JSON logs and OpenTelemetry spans with identifiers/outcomes/counts/durations only; no document content, query text, prompts, completions, tokens-as-content, or PII; separate fail-closed audit events; server-side usage/cost records; `X-Request-ID` echoed in the response header and error body. Dashboards, alerting, and CI gates are excluded from the MVP; evaluation capture storage/retention is Q11.

## Responsibilities

- Correlate every request across stages with a stable identifier.
- Expose service health and quality signals.
- Record structured events without sensitive content.
- Attribute latency and cost per query, stage, and model.
- Keep audit records separate from diagnostic telemetry.
- Support alerting and incident investigation.

## Signals

| Signal | Purpose | Retention intent |
|---|---|---|
| Traces | Request causality and per-stage latency | Short, sampled |
| Metrics | Health, throughput, quality proxies, cost | Medium, aggregated |
| Structured logs | Discrete events and errors | Short, redacted |
| Audit events | Security and compliance evidence | Long, access-controlled |
| Evaluation results | Quality history and gate decisions | Long, versioned |

## Trace Model

A trace begins at the API gateway and ends at the response. One span per stage:

| Span | Key attributes |
|---|---|
| Authentication | Issuer, outcome, duration |
| Authorization | Policy version, decision, reason code |
| Query analysis | Language, token count, rewrite applied |
| Lexical retrieval | Candidate count, duration, backend version |
| Dense retrieval | Candidate count, duration, model version |
| Fusion | Method, parameters, candidate count |
| Authorization re-check | Candidates checked, denied count |
| Reranking | Candidate count, model version, duration |
| Context assembly | Passage count, token count, truncation flag |
| Generation | Model, prompt version, input and output tokens, duration |
| Citation validation | Citations checked, failures by type, duration |
| Response | Status, answer disposition, total duration |

Trace attributes never include raw query text, document text, or user identifiers beyond an opaque request ID.

## Metrics Catalog

### Service metrics

- Request rate, error rate, and saturation for each service.
- Queue depth, age, retry rate, and dead-letter count.
- Dependency availability and latency.
- Index freshness and reindex progress.

### Quality proxies

- Retrieval candidate counts and score distributions.
- Evidence cutoff rate.
- Abstention rate.
- Citation validation failure rate by cause.
- Answers per query and regeneration rate.

### Performance metrics

- End-to-end latency p50, p95, p99.
- Stage latency p50 and p95.
- Token throughput for embedding and generation.
- Ingestion duration per stage.

### Cost metrics

- Cost per query, per stage, and per model.
- Input and output tokens per query.
- Embedding volume per ingestion batch.
- Reranking calls per query.
- Idle and provisioned capacity cost where applicable.

## Structured Logs

Logs are JSON objects with a stable schema: timestamp, level, service, environment, correlation ID, event name, and non-sensitive attributes. Rules:

- No document content, query text, prompts, completions, tokens, or credentials.
- User and document identifiers are opaque and, where possible, pseudonymized.
- Errors include a typed code and a remediation hint.
- Stack traces are retained in diagnostic storage, not in user-facing responses.
- Sampling is allowed for high-volume debug logs; security events are not sampled.

## Audit Events

Audit events are immutable and separately access-controlled. They cover authentication, authorization decisions, document mutations, administrative changes, evaluation approvals, and citation violations. They are not correlated with trace payloads beyond a request ID.

## Cost Attribution Model

Cost is computed per request from recorded usage:

| Cost component | Driver | Attribution |
|---|---|---|
| Embedding | Input tokens per chunk and query | Ingestion batch or query |
| Retrieval | Index query units and compute | Query |
| Reranking | Candidate pairs and model calls | Query |
| Generation | Input and output tokens | Query |
| Storage | Document and index size | Corpus or tenant |
| Observability | Ingested telemetry volume | Platform |

The server records usage per request with the drivers above; the shared `Answer` contract contains no usage fields (ADR-0014). Aggregations support per-query, per-day, per-department, and per-tenant views where tenant data exists (single-tenant in MVP).

Cost dashboards must show:

- Median and p95 cost per query.
- Cost by stage and model.
- Cost trend against corpus growth.
- Queries with unusually large contexts or outputs.
- Evaluation run cost.

## Service-Level Indicators

| Indicator | Definition | Proposed objective |
|---|---|---|
| Query availability | Successful responses / valid requests | 99.9% monthly |
| Query latency | p95 end-to-end duration | ≤ 8 seconds |
| Retrieval latency | p95 retrieval stage | ≤ 2 seconds |
| Ingestion freshness | Time from acceptance to retrievable | 95% within 15 minutes |
| Ingestion success | Completed jobs / accepted jobs | ≥ 99% excluding rejected input |
| Citation validation failure | Failures / answers with citations | Monitored; target defined after baseline |
| Abstention rate | Abstentions / answerable questions | Guardrail ≥ 85% answer rate |

Objectives are proposals and will be re-baselined after the first benchmark.

## Alerting

Alerts are symptom-based and actionable:

- Query error rate or latency above threshold for a sustained window.
- Queue age or dead-letter growth beyond threshold.
- Ingestion freshness lag beyond objective.
- Citation validation failure spike.
- Authorization denial anomaly indicating a policy or identity problem.
- Cost per query or daily spend above budget.
- Telemetry pipeline loss.

Every alert names an owner, a runbook entry, and a severity. Alerts that cannot be acted on are removed.

## Privacy and Security

- Telemetry is minimized: no content, no raw questions, no personal data.
- Request IDs are opaque and rotated; they cannot be used to reconstruct a person's history without access to audit data.
- Access to traces and logs is role-restricted.
- Retention is defined per signal; audit retention follows compliance policy.
- Redaction is tested with synthetic sensitive values before release.
- Debug modes that capture content require explicit, time-bound authorization and are audited.

## Design Considerations

- **Cardinality.** Avoid unbounded metric labels such as user ID or document title. Use bounded dimensions.
- **Sampling.** Trace sampling must preserve all error traces and a representative sample of successful ones.
- **Vendor neutrality.** Instrumentation follows OpenTelemetry conventions so the backend can change.
- **Cost of observability.** Telemetry volume is itself a cost; sampling and aggregation keep it proportionate.
- **Correlation.** The same request ID appears in traces, usage records, and audit references and is returned in the `X-Request-ID` response header and `error.request_id` per the API contract.

## Failure Scenarios

| Scenario | Behavior |
|---|---|
| Telemetry backend unavailable | Buffer with bounded memory; drop debug data first |
| Audit sink unavailable | Queue durably or fail closed for security-relevant operations |
| Metric label cardinality explosion | Reject or aggregate at the instrumentation layer |
| Clock skew between services | Use monotonic durations for spans; record wall-clock separately |
| Cost data missing for a provider | Mark cost as incomplete; do not estimate silently |

## Future Extension Points

- Quality-aware dashboards linking retrieval metrics to evaluation runs.
- Per-department cost chargeback.
- Anomaly detection on query patterns and denial rates.
- Automated incident correlation with deployment markers.
- Distributed tracing across source connectors.

## Related Documents

- [Evaluation framework](evaluation-framework.md)
- [Runbook](../operations/RUNBOOK.md)
- [Data protection](../security/data-protection.md)
- [Non-functional requirements](../requirements/non-functional-requirements.md)
- [Benchmark plan](../evaluation/benchmark-plan.md)
