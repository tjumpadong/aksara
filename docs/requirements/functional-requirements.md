# Functional Requirements

## Purpose

This document specifies the functional behavior Aksara must provide. Each requirement has an identifier, an acceptance criterion, and a status. Statuses below reflect the MVP implementation; remaining gaps are recorded in the [MVP acceptance report](../release/mvp-acceptance-report.md) and [Known limitations](../development/mvp-limitations.md).

## FR-1 Document Ingestion

| ID | Requirement | Acceptance criterion | Status |
|---|---|---|---|
| FR-1.1 | Accept Thai and English documents in PDF, DOCX, HTML, Markdown, and plain text | Each supported format ingests into retrievable chunks with preserved structure | In Progress |
| FR-1.2 | Capture required metadata: title, owner, department, classification, language, effective date, and source reference | A document cannot be published without required metadata; validation errors are explicit | Implemented |
| FR-1.3 | Validate file type, size, encoding, and structural integrity before storage | Invalid or corrupted files are rejected with a reason and never become retrievable | Implemented |
| FR-1.4 | Scan uploads for malware before processing | Infected files are quarantined and an audit event is recorded; implementation mechanism TBD | Planned |
| FR-1.5 | Process documents asynchronously with visible status | Submission returns an accepted status; status transitions are queryable | In Progress |
| FR-1.6 | Make ingestion idempotent and retryable | Re-submitting the same content with the same key does not create duplicate versions | In Progress |
| FR-1.7 | Record processing provenance | Each chunk names document, version, section, page or offset, and pipeline version | Implemented |
| FR-1.8 | Support bulk ingestion from a source connector | A batch can be registered, monitored, and retried as a unit; connector scope TBD | Planned |

## FR-2 Document Lifecycle Management

| ID | Requirement | Acceptance criterion | Status |
|---|---|---|---|
| FR-2.1 | Store every document version immutably | A new submission creates a new version; prior versions remain retrievable by version reference | In Progress |
| FR-2.2 | Track effective dates and supersession | Default retrieval excludes versions that are not yet effective or are superseded | In Progress |
| FR-2.3 | Support archive and restore | Archived documents are excluded from retrieval but retained per policy | Planned |
| FR-2.4 | Propagate deletion to all derived stores | A completed deletion leaves no retrievable chunk, vector, cache entry, or citation target | Planned |
| FR-2.5 | Support full or scoped reindexing | A pipeline or embedding change can rebuild the index from stored sources without data loss | Planned |
| FR-2.6 | Expose document history to authorized administrators | Version history, effective dates, and processing status are visible and auditable | Planned |

## FR-3 Multilingual Query Processing

| ID | Requirement | Acceptance criterion | Status |
|---|---|---|---|
| FR-3.1 | Detect query language and script | Thai, English, and mixed queries are classified and routed consistently | Implemented |
| FR-3.2 | Normalize Thai text and segment words for lexical retrieval | Segmentation is applied to both indexed text and queries using the same configuration | Implemented |
| FR-3.3 | Handle mixed-language queries without translation loss | A query combining Thai and English retrieves relevant passages in both languages | In Progress |
| FR-3.4 | Support explicit query filters | Users or clients can filter by document type, department, effective date, and language where authorized | Planned |
| FR-3.5 | Preserve exact identifiers | Procedure numbers, equipment codes, and policy IDs are retrievable through lexical matching | Implemented |

## FR-4 Hybrid Retrieval

| ID | Requirement | Acceptance criterion | Status |
|---|---|---|---|
| FR-4.1 | Perform lexical retrieval over normalized text | Exact terms and identifiers contribute to the candidate set | Implemented |
| FR-4.2 | Perform dense retrieval using a versioned embedding model | Semantically equivalent passages are retrieved across wording and language | Implemented |
| FR-4.3 | Fuse lexical and dense results deterministically | The same inputs and configuration produce the same fused ordering | Implemented |
| FR-4.4 | Apply authorization filters inside retrieval | Unauthorized chunks are not scored, counted, or returned | Implemented |
| FR-4.5 | Return per-retriever diagnostics | Each candidate exposes lexical rank, dense rank, and fused score for evaluation | In Progress |
| FR-4.6 | Bound the candidate set | Retrieval returns a configured maximum number of candidates within the latency budget | Implemented |
| FR-4.7 | Degrade predictably when one retriever fails | The response is marked degraded and never widened beyond authorized content | In Progress |

## FR-5 Reranking

| ID | Requirement | Acceptance criterion | Status |
|---|---|---|---|
| FR-5.1 | Rerank a bounded candidate set with a query-passage relevance model | Reranked ordering improves MRR and NDCG over the fused baseline on the golden dataset | In Progress |
| FR-5.2 | Exclude evidence below a relevance threshold | Low-relevance passages do not enter the generation context | Implemented |
| FR-5.3 | Enforce a latency budget | Reranking respects a configurable timeout and records when it is exceeded | Planned |
| FR-5.4 | Fall back to fused order on reranker failure | The response is marked degraded; authorization remains enforced | In Progress |

## FR-6 Grounded Answer Generation

| ID | Requirement | Acceptance criterion | Status |
|---|---|---|---|
| FR-6.1 | Assemble context within a token budget | Context includes the highest-value evidence without exceeding the configured limit | Implemented |
| FR-6.2 | Generate answers only from supplied evidence | The prompt constrains generation to evidence; unsupported claims are a defect | Implemented |
| FR-6.3 | Abstain when evidence is insufficient | The system states that it cannot answer and explains what is missing | In Progress |
| FR-6.4 | Detect and disclose conflicting evidence | When sources disagree, the answer presents the conflict rather than choosing silently | In Progress |
| FR-6.5 | Mark outdated evidence | Answers citing superseded or expired documents include a warning or decline per policy | In Progress |
| FR-6.6 | Expose model and prompt provenance | Each response records the generation model and prompt version used | Implemented |
| FR-6.7 | Support multi-turn conversation only when explicitly enabled | When enabled, history is summarized and never treated as evidence | Planned |
| FR-6.8 | Support streaming responses without weakening validation | No answer is declared complete before citation validation | TBD |

## FR-7 Citation Generation and Validation

| ID | Requirement | Acceptance criterion | Status |
|---|---|---|---|
| FR-7.1 | Attach citations to supported claims | Every factual claim has a citation or is explicitly marked as general guidance | Implemented |
| FR-7.2 | Validate that each citation exists in the retrieved evidence | Fabricated citations are detected and removed or withheld | Implemented |
| FR-7.3 | Validate that each cited passage supports the claim | Claim-level support is checked by a documented method and sampled by reviewers | In Progress |
| FR-7.4 | Re-check authorization at citation time | A citation to a document the user cannot access is never returned | Implemented |
| FR-7.5 | Include document title, version, section, and effective date in citations | A reviewer can locate the exact source passage | Implemented |
| FR-7.6 | Provide a deep link to the source where permitted | Authorized users can open the cited passage in the source system or document viewer | Implemented |

## FR-8 Document-Level Authorization

| ID | Requirement | Acceptance criterion | Status |
|---|---|---|---|
| FR-8.1 | Authenticate users through the enterprise identity provider | Requests without a valid token are rejected | Implemented |
| FR-8.2 | Deny access by default | No matching allow rule results in denial | Implemented |
| FR-8.3 | Evaluate classification, department, role, and site scope | Policies combine these attributes and support explicit deny rules | In Progress |
| FR-8.4 | Enforce authorization at query time and citation time | Both enforcement points are tested independently | Implemented |
| FR-8.5 | Separate administrative privileges from query access | A query user cannot manage documents or ACLs without an explicit role | In Progress |
| FR-8.6 | Audit every authorization decision | Allow and deny decisions are recorded with principal, resource, and reason | In Progress |
| FR-8.7 | Avoid disclosing inaccessible document existence | Errors and counts do not reveal restricted documents | Implemented |
| FR-8.8 | Reflect permission changes within a bounded interval | Revoked access is effective within the defined policy TTL | In Progress |

## FR-9 Evaluation

| ID | Requirement | Acceptance criterion | Status |
|---|---|---|---|
| FR-9.1 | Maintain a versioned golden dataset | Queries, gold evidence, and judgments are immutable per version | Implemented |
| FR-9.2 | Run evaluation against a pinned corpus and configuration | Results record dataset, corpus, code, prompt, and model versions | Implemented |
| FR-9.3 | Compute retrieval, reranking, generation, grounding, citation, security, performance, and cost metrics | Each layer has a documented metric and report | In Progress |
| FR-9.4 | Compare runs against a stored baseline | Regressions are reported with per-stratum detail | Implemented |
| FR-9.5 | Expose evaluation results to authorized reviewers | Reports are reviewable and linked from releases | In Progress |
| FR-9.6 | Enforce CI quality gates | A release is blocked when a hard gate fails; workflow implementation TBD | In Progress |

## FR-10 Observability

| ID | Requirement | Acceptance criterion | Status |
|---|---|---|---|
| FR-10.1 | Trace every query across all stages | A query ID retrieves a complete stage timeline | In Progress |
| FR-10.2 | Emit service and quality metrics | Latency, error rate, retrieval counts, abstention rate, and token usage are recorded | Implemented |
| FR-10.3 | Emit structured logs without sensitive content | Logs exclude document text, query text, and personal data by default | Implemented |
| FR-10.4 | Attribute cost per query and stage | Embedding, retrieval, reranking, and generation costs are separable | In Progress |
| FR-10.5 | Keep audit events separate from diagnostic telemetry | Audit retention and access differ from logs and traces | In Progress |
| FR-10.6 | Support alerting on defined service-level indicators | Alert rules and thresholds are documented and tested | Planned |

## FR-11 Administrative Capabilities

| ID | Requirement | Acceptance criterion | Status |
|---|---|---|---|
| FR-11.1 | Manage documents and metadata through an administrative interface | Authorized administrators can upload, update, archive, and delete | Planned |
| FR-11.2 | Manage document ACLs and classification | Changes are validated, audited, and effective within the policy TTL | Planned |
| FR-11.3 | Monitor ingestion jobs and retry failures | Failed jobs are visible with a reason and can be retried safely | In Progress |
| FR-11.4 | Trigger reindexing with progress reporting | Reindex scope and status are visible; retrieval remains consistent during rebuild | Planned |
| FR-11.5 | Review evaluation runs and approve releases | Gate results and regressions are visible before approval | Planned |
| FR-11.6 | Expose health and readiness endpoints | Liveness, readiness, and dependency status are available to operators | Implemented |

## Requirement-to-Evaluation Mapping

| Requirement group | Primary evaluation evidence |
|---|---|
| FR-1, FR-2 | Ingestion fixtures, lifecycle tests, deletion verification |
| FR-3, FR-4, FR-5 | Retrieval Recall@5, MRR@10, per-language strata |
| FR-6, FR-7 | Answer accuracy, grounding rate, citation accuracy, abstention rate |
| FR-8 | Adversarial authorization suite, zero unauthorized retrieval |
| FR-9 | Reproducible benchmark runs and gate reports |
| FR-10 | Trace completeness, metric coverage, cost attribution checks |
| FR-11 | Administrative workflow tests and audit verification |

## Related Documents

- [Non-functional requirements](non-functional-requirements.md)
- [Design documents](../design/README.md)
- [Evaluation strategy](../evaluation/evaluation-strategy.md)
- [Threat model](../security/threat-model.md)
