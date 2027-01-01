# Non-Functional Requirements

## Purpose

This document specifies the qualities Aksara must exhibit: security, reliability, scalability, performance, maintainability, testability, cost efficiency, data consistency, and availability. Targets are proposals for the first production-oriented release and must be validated before they are treated as commitments. Statuses reflect the MVP implementation and verification recorded in the [MVP acceptance report](../release/mvp-acceptance-report.md); production targets remain `Planned` or `TBD` where noted.

## NFR-1 Security

| ID | Requirement | Proposed target | Verification | Status |
|---|---|---|---|---|
| NFR-1.1 | All external and internal traffic is encrypted | TLS 1.2 or later; no plaintext service traffic | Configuration review and network tests | Planned |
| NFR-1.2 | Data at rest is encrypted | Storage, metadata, index, backup, and audit encryption enabled | Configuration evidence and restore tests | Planned |
| NFR-1.3 | Authorization is deny-by-default | Zero unauthorized documents in the adversarial suite | Automated security evaluation | Implemented |
| NFR-1.4 | Secrets are never stored in source control | Zero secret findings in tracked files | Secret scanning in CI and pre-commit review | In Progress |
| NFR-1.5 | Administrative actions require separate privilege | No query-only role can mutate corpus or policy | Role matrix tests | Planned |
| NFR-1.6 | Sensitive content is excluded from logs and traces | No document text, query text, or PII in default telemetry | Log inspection and automated redaction tests | Implemented |
| NFR-1.7 | Dependencies are vulnerability-scanned | No unresolved critical vulnerability at release | Dependency scan gate | Planned |
| NFR-1.8 | Security events are auditable | Every auth decision and mutation produces an audit record | Audit completeness tests | In Progress |

## NFR-2 Reliability

| ID | Requirement | Proposed target | Verification | Status |
|---|---|---|---|---|
| NFR-2.1 | Ingestion jobs are retryable and idempotent | Duplicate delivery produces one version and one chunk set | Failure-injection tests | In Progress |
| NFR-2.2 | Failed jobs are isolated | Poison messages move to a dead-letter queue with diagnostics | Queue failure tests | Planned |
| NFR-2.3 | Query path degrades predictably | Retrieval or generation failure returns a typed degraded response, never an unsafe fallback | Chaos tests | In Progress |
| NFR-2.4 | Deletion is complete and verifiable | No retrievable artifact remains after purge | Deletion audit and retrieval checks | Planned |
| NFR-2.5 | Backups are restorable | Restore drill succeeds within the defined recovery objective | Scheduled disaster-recovery drill | Planned |

## NFR-3 Scalability

| ID | Requirement | Proposed target | Verification | Status |
|---|---|---|---|---|
| NFR-3.1 | Query tier scales horizontally | Throughput increases near-linearly with instances up to the tested limit | Load test | Planned |
| NFR-3.2 | Ingestion scales independently of query traffic | Ingestion backlog does not increase query latency | Mixed-load test | Planned |
| NFR-3.3 | Corpus growth is supported without redesign | Retrieval quality and latency remain within targets at the benchmark corpus size | Benchmark plan | In Progress |
| NFR-3.4 | Index rebuild is bounded and observable | Full reindex completes within the operational window with progress reporting | Reindex drill | Planned |

## NFR-4 Performance

| ID | Requirement | Proposed target | Verification | Status |
|---|---|---|---|---|
| NFR-4.1 | End-to-end query latency | p95 ≤ 8 seconds, p50 ≤ 4 seconds under the benchmark profile | Load test | In Progress |
| NFR-4.2 | Retrieval latency | p95 ≤ 2 seconds | Stage metrics | In Progress |
| NFR-4.3 | Reranking latency | p95 ≤ 1 second for the configured candidate set | Stage metrics | Planned |
| NFR-4.4 | Ingestion freshness | 95% of accepted documents retrievable within 15 minutes | Ingestion metrics | Planned |
| NFR-4.5 | First-token latency for streamed answers | p95 ≤ 3 seconds, if streaming is enabled | Stage metrics | TBD |

## NFR-5 Maintainability

| ID | Requirement | Proposed target | Verification | Status |
|---|---|---|---|---|
| NFR-5.1 | Components have explicit contracts | Every boundary is documented and versioned | Architecture review | In Progress |
| NFR-5.2 | Decisions are recorded | Material decisions have an ADR before implementation | ADR review in pull requests | Implemented |
| NFR-5.3 | Configuration is externalized | No environment-specific values in source | Configuration review | Implemented |
| NFR-5.4 | Code follows documented standards | Linting, formatting, and type checks pass in CI | CI checks | Implemented |
| NFR-5.5 | Documentation tracks implementation | Status labels change with the delivering pull request | Review checklist | In Progress |

## NFR-6 Testability

| ID | Requirement | Proposed target | Verification | Status |
|---|---|---|---|---|
| NFR-6.1 | Deterministic unit and integration tests | Core logic testable without external providers | Test suite | Implemented |
| NFR-6.2 | Provider abstractions are mockable | Retrieval, embedding, and generation can run against fixtures | Test doubles | Implemented |
| NFR-6.3 | Golden dataset evaluation is reproducible | Identical inputs produce identical metrics within defined tolerance | Repeated benchmark runs | Implemented |
| NFR-6.4 | Security cases are automated | Injection and authorization suites run on every release candidate | Security evaluation report | In Progress |
| NFR-6.5 | Failure paths are tested | Timeouts, rate limits, and partial failures have tests | Failure-injection suite | Implemented |

## NFR-7 Cost Efficiency

| ID | Requirement | Proposed target | Verification | Status |
|---|---|---|---|---|
| NFR-7.1 | Cost per query is measured | Every request records embedding, retrieval, reranking, and generation cost | Cost metrics | In Progress |
| NFR-7.2 | Generation cost is bounded | Token budget enforced per request | Configuration and usage tests | Implemented |
| NFR-7.3 | Redundant model calls are avoided | Caching used only where semantic safety is proven | Cache hit analysis | TBD |
| NFR-7.4 | Cost regressions are visible | Benchmark reports include cost alongside quality | Benchmark report | Planned |
| NFR-7.5 | Idle infrastructure is avoidable | Non-production environments scale down when unused | Environment review | TBD |

## NFR-8 Data Consistency

| ID | Requirement | Proposed target | Verification | Status |
|---|---|---|---|---|
| NFR-8.1 | Metadata is authoritative; indexes are derived | Index can be rebuilt from source and metadata | Reindex test | In Progress |
| NFR-8.2 | Document and chunk identifiers are stable | Citations remain resolvable within a version | Identifier tests | Implemented |
| NFR-8.3 | Permission changes propagate within a bounded interval | Revocation effective within the policy TTL | Authorization tests | In Progress |
| NFR-8.4 | Writes are idempotent | Retries do not duplicate documents, chunks, or vectors | Retry tests | In Progress |
| NFR-8.5 | Deletion is complete across stores | Zero residual retrievable artifacts | Purge audit | Planned |

## NFR-9 Availability

| ID | Requirement | Proposed target | Verification | Status |
|---|---|---|---|---|
| NFR-9.1 | Query API availability | 99.9% monthly for production, excluding announced maintenance | Monitoring | Planned |
| NFR-9.2 | Administrative API availability | 99.5% monthly | Monitoring | Planned |
| NFR-9.3 | Ingestion availability | Accepted jobs are not lost during component restarts | Queue durability test | Planned |
| NFR-9.4 | Recovery objectives | RTO and RPO defined and tested per [disaster recovery](../operations/disaster-recovery.md) | DR drill | Planned |
| NFR-9.5 | Dependency failure containment | A single provider outage does not take down the query API | Chaos test | In Progress |

## Target Caveats

- Availability and latency targets depend on the selected cloud platform, model provider, and corpus size. They will be re-baselined in Phase 1 and recorded in ADRs.
- Security requirements are not satisfied by documentation. They become satisfied only when implemented controls are verified through [security testing](../security/security-testing.md).
- Cost targets remain undefined until provider selection; the requirement at this stage is measurement and attribution, not a specific unit cost.

## Related Documents

- [Functional requirements](functional-requirements.md)
- [Objectives and success metrics](objectives-and-success-metrics.md)
- [Operations](../operations/README.md)
- [Security testing](../security/security-testing.md)
