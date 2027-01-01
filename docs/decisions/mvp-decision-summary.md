# MVP Decision Summary

## Purpose

This summary lists the decisions finalized for the Aksara MVP, the alternatives considered, the reasoning, and the impact on implementation. Detailed rationale and trade-offs are in the linked ADRs; implementation-ready behavior is in [docs/specifications](../specifications/README.md).

Status: decisions are `Accepted` for the MVP and bind implementation unless superseded by a new ADR. The MVP runtime implements much of the accepted scope; remaining gaps are recorded in [Known limitations](../development/mvp-limitations.md) and the [MVP acceptance report](../release/mvp-acceptance-report.md).

## MVP Boundaries

| Decision | Selected option | Alternatives considered | Reasoning | Impact on implementation |
|---|---|---|---|---|
| Supported formats | PDF (text-extractable) and UTF-8 plain text (`txt`) | Full five formats from FR-1.1; PDF-only | Matches shared `DocumentFormat` contract and keeps parser/security surface small | Parser and upload validation accept only `application/pdf` and `text/plain`; DOCX/HTML/Markdown deferred (FR-1.1 conflict) |
| Supported languages | Thai, English, mixed | Thai-only; English-only; auto-translate | Core product objective; contract supports `th`, `en`, `mixed` | Thai segmentation, per-chunk language detection, bilingual prompt/evaluation |
| Core workflows | Admin upload + status; employee single-turn Q&A with citation/abstention; offline evaluation | Add lifecycle admin API/UI, multi-turn, streaming in MVP | Smallest verifiable vertical slice aligned with API contracts | Four HTTP operations only (`health`, upload, status, question); version/delete semantics stay internal |
| Excluded features | See [ADR-0012](adr-0012-mvp-scope-and-document-support.md) | Implement all FRs immediately | Avoids contract changes and scope explosion; exposes gaps explicitly | No updates/deletes/reindex endpoints, filters, OCR, malware scan, console, streaming, multi-turn, CI gates in MVP |

## Ingestion

| Decision | Selected option | Alternatives considered | Reasoning | Impact on implementation |
|---|---|---|---|---|
| Parsing strategy | Azure Document Intelligence `prebuilt-layout` for PDFs, normalized to flat page text; local UTF-8 decode for TXT | PyPDF/local PDF parsers; OCR; preserve layout tree | ADR-0011 stack; parser contract returns flat text/pages only | Parser adapter flattens reading order/tables to text; `ParsedDocument.text` is page concatenation; no OCR |
| Chunking strategy | Deterministic block accumulation up to 500 tokens, 0 overlap, NFC, never span document/version/page, heuristic `section_path`, deterministic `chunk_id` | Fixed token windows; semantic/model chunking; overlap | Stable provenance, idempotent upsert, contract compatibility | Implemented behind `TextChunker`; page-bounded chunks; tables flattened; section detection heuristic |
| Thai processing | PyThaiNLP `newmm` for lexical indexing and queries; same normalization and token counter; original text preserved | Provider-native Thai analyzer only; no segmentation | Consistent Thai lexical matching; contract keeps `chunk.text` verbatim | Segmentation lives in search adapter; tokenizer engine/config version recorded in index metadata |
| Metadata requirements | Strict `DocumentMetadata` fields: title, owner, department, classification, language, effective_from, effective_to?, source_reference; immutable per version | Add document type, ACL fields, site/tenant fields | Contract enforces required metadata and rejects unknown fields | Upload validation returns 422 with dotted fields; no extra metadata fields may be accepted |
| Effective dates | Inclusive dates in configured business timezone (`Asia/Bangkok` default); effective filter uses `effective_from <= today <= effective_to` | UTC date; datetime; exclusive end | Local business dates are date-only in contract; inclusive range is unambiguous | Activation sweep and retrieval filter apply inclusive local date; expired active versions move to archived |
| Update behavior | New immutable version via `DocumentRepository.create_version`; newest effective version active; older active -> superseded | Overwrite in place; mutable metadata | FR-2.1/2.2 versioning requirement | Internal/repository semantics specified; no HTTP endpoint and no search status filter in current contracts (gap) |
| Deletion behavior | `deletion_requested` -> remove index chunks/vectors and blobs, verify -> `purged`; tombstone/audit retained | Hard delete immediately; soft delete only | FR-2.4 completeness and auditability | Purge semantics specified; `SearchProvider` lacks removal operation and API lacks delete endpoint (gap) |
| Async ingestion | Service Bus queue; upload returns 202 `stored`; worker processes asynchronously | Synchronous parse/index in upload request | ADR-0011 and design; avoids request timeout | Worker/queue adapter; reconciliation re-enqueues stuck `stored` versions |
| Idempotency | `Idempotency-Key` same payload -> same accepted doc/version, different payload -> 409; deterministic chunk IDs and worker upsert | Content-hash dedupe; no idempotency | FR-1.6/NFR-8.4; safe retries | Idempotency store at API boundary; deterministic `chunk_id`; worker keyed by `version_id` |
| Failure handling | Retry transient errors up to 5 attempts with exponential backoff/jitter to DLQ; permanent errors -> `failed` with safe `VersionFailure`; no partial activation | Unlimited retry; immediate fail all; silent fallback | Predictable failures and recoverability | Worker retry/backoff, DLQ diagnostics without content, status transitions, reconciliation |
| Malware scanning | Excluded in MVP; no scanner contract/state | ClamAV/service scanner now | Shared contracts have no scan stage/status; adding one needs contract work | Upload validation only checks type/size/encoding/structure; FR-1.4 conflict and production blocker |

## Retrieval

| Decision | Selected option | Alternatives considered | Reasoning | Impact on implementation |
|---|---|---|---|---|
| Keyword retrieval | Azure AI Search BM25 over derived Thai-segmented lexical field from `chunk.text`; same transform for queries | Native Thai analyzer only; keyword-only | Exact identifiers + Thai lexical matching; one config for index/query | Search adapter derives lexical field and segments queries; original text retained |
| Vector retrieval | Azure OpenAI `text-embedding-3-large`, 3072 dimensions, same model IDs for chunks/queries; index identity checked | Other models/dimensions; dense-only | ADR-0011 default; multilingual semantic matching | Embedding provider adapter; batch 32; index metadata holds model/dimension; mismatch -> 503 |
| Fusion | Azure AI Search built-in RRF (`k=60`), fixed deterministic; tie-break `chunk_id` ascending | Application-side RRF; weighted score fusion; no fusion | No custom ranking code; deterministic; single query surface | Hybrid search request; no custom fusion in MVP |
| Reranking | Azure AI Search semantic ranker on top 50, cutoff `rerankScore >= 2.0` (configurable) | Cross-encoder/cloud reranker; RRF only; LLM rerank | No new provider/interface; bounded; can degrade to RRF | Search adapter semantic configuration; threshold calibrated on golden dataset; failure -> RRF order |
| Result limits | Candidate pool 50, returned up to 20 (contract default; question passes 20), context max 8 passages / 6000 tokens | Top-5 only; unlimited; rerank 50 as evidence | Balance recall, latency, context/cost | `SearchQuery.limit`; RAG assembly caps; benchmark reports Recall@5/MRR@10 |
| Metadata filtering | Only implicit authentication/authorization and effective-date filters inside retrieval; no client filters | Add filter fields to contracts; post-filter | `QuestionRequest`/`SearchQuery` have no filter fields; post-filter would leak | FR-3.4 not met in MVP; filter extension needs contract change |
| Retrieval failure behavior | Query-embedding failure -> lexical-only degraded; reranker partial/timeout -> RRF order degraded; search backend down -> 503; never unfiltered | Unfiltered fallback; pure error on any degradation | FR-4.7 and fail-closed security | Degradation recorded in internal trace; `RetrievedContext.degraded` propagation needs contract extension |
| Diagnostics | Internal evaluation/telemetry capture: stage timings, counts, final rank/score, degraded flags; no public diagnostics API | Public diagnostics endpoint; per-retriever ranks in contract | Shared API contract has no diagnostics; avoids leaking internals | Evaluation runner joins capture by request ID; per-retriever ranks limited by contract |

## RAG and Citations

| Decision | Selected option | Alternatives considered | Reasoning | Impact on implementation |
|---|---|---|---|---|
| Prompt/context construction | Re-check authorization, dedupe, cap 8 passages/6000 tokens, label `C1..Cn`, versioned `rag-v1` evidence-only prompt; `temperature=0`, max 800 output tokens | Larger context; no caps; provider-native templates | Grounding and bounded cost/latency; prompt versioned for evaluation | Context assembler + prompt builder; truncation recorded internally |
| LLM output format | JSON object carried in message text: `disposition`, `answer`, `claims[{claim, citation_ids}]`, `abstention_message` | Provider-native JSON schema (requires contract change); free text | Existing `LLMProvider` has no response-format field | Orchestrator parses/validates JSON; malformed output -> safe abstention |
| Citation format | Inline `[C#]` markers; `Citation` object with `citation_id`, document/version/chunk IDs, title, section path, page, effective_from, deep link if URL | Footnote/URL-only; document-level citations | Reviewer can open exact passage; matches shared `Citation` | Build `Citation` from cited `SearchResult`; dedupe/order by label |
| Citation validation | Deterministic levels 1–3 (existence, membership, authorization/state at response time) plus structural claim-citation completeness; semantic support verified by human evaluation | Second LLM entailment call; no validation | Fail-closed safety without second model cost; contract has no support error type | Withhold whole answer on failure -> `abstained`, no citations; unauthorized citation emits security audit event |
| Insufficient evidence / abstention | No evidence -> deterministic abstention without model call; model may abstain via JSON; validation failure withholds to `abstained` | Error response; empty answer; model-only abstention | Abstention is a normal `Answer`; safe and predictable | `Answer.disposition=abstained`, `citations=[]`, safe `text`; internal reason recorded in trace/audit |
| Conflicts/outdated evidence | Prompt discloses conflicts with citations or abstains; retrieval/state re-check excludes outdated; no `warnings` field in API | Silent choice; add warning field to contract | Requirements FR-6.4/6.5; contract has no warning field | Conflict disclosure in `Answer.text`; outdated evidence withheld; evaluated by human review |

## Security

| Decision | Selected option | Alternatives considered | Reasoning | Impact on implementation |
|---|---|---|---|---|
| Authentication | Microsoft Entra ID OIDC bearer JWT; validate JWKS signature/issuer/audience/expiry; derive `UserContext` from claims only | API keys/shared secret; sessions; anonymous | ADR-0011, API contract, least privilege and attribution | Auth middleware/dependency; JWKS cache <=300s; 401/403 mapping; no dev bypass |
| Document access rules | Deny-by-default classification + department + roles/groups: Internal query by employee roles; Confidential also department match; Restricted also department match + role/group; no explicit deny/site/tenant | Full per-document ACL/policy engine; post-filter | Uses only `UserContext`/`DocumentMetadata` contract fields | Search filter compiler + post-retrieval and citation re-checks; FR-8.3 gaps documented |
| Authorization propagation | No cached per-request permissions; fresh metadata re-checks; JWKS cache 300s; token lifetime <=15 min target; no app-level ACL cache | Policy cache 5 min; Graph lookup | Simpler and fail-closed; metadata immutable per version | Re-read version metadata on post-check/citation; token refresh bound documented |
| Secrets handling | Workload identity + Key Vault in deployed env; no application API keys; `.env` untracked; `SecretStr`; fail on missing config | Static keys/connection strings in config | Security baseline and existing infra/README | Config validation; secret scanners in release process; no secrets in logs/tests |
| Logging/telemetry restrictions | JSON logs + OTel spans with IDs, outcomes, counts, durations only; exclude content, query text, prompts, completions, tokens, PII, credentials; central redaction | Content logging for debugging; log query text | T-09/NFR-1.6 and privacy requirements | Redaction layer + canary tests; debug capture disabled |
| Audit | Separate append-only audit events for auth/authorization/mutations/validation/evals; fail closed if sink unavailable; no content | Audit in application logs | Compliance and incident review; separation from telemetry | Audit writer abstraction; access-controlled store; stable fields |
| Security exclusions | Malware scan, per-document ACL/site scope/tenant, readiness endpoint, CI security gates excluded | Add now | Not representable in MVP contracts/workflow | Production blockers tracked in open questions |

## Evaluation

| Decision | Selected option | Alternatives considered | Reasoning | Impact on implementation |
|---|---|---|---|---|
| Minimum golden dataset | Versioned synthetic dataset v1: >=320 unique quality queries and >=80 security cases; stratum minimums from evaluation strategy; PDF/TXT corpus snapshot | Small ad-hoc test set; production data | Existing strategy and reproducible metrics; synthetic privacy | Dataset loader/validator, manifest, fixture corpus; stratum minima gate run validity |
| Metrics | Recall@5, MRR@10, NDCG@10 delta, human-reviewed answer accuracy, answer rate, grounding rate, citation accuracy/coverage, correct abstention, unauthorized retrieval, injection canary leakage, latency, cost | Single composite score; automated similarity only | Separate layers give attribution; matches `metrics.md` | Metric implementations with versioned formulas; reports per stratum |
| Minimum acceptance criteria | Hard gates: 0 unauthorized/canary leakage; quality targets (Recall >=90%, MRR >=0.80, accuracy >=85%, grounding >=95%, citation >=95%, coverage >=95%, abstention >=90%, answer rate >=85%); latency p95 <=8s API, <=2s retrieval; complete manifest/review | Warn-only gates; targets deferred | Existing documented targets; zero tolerance security | Gate evaluator returns pass/warn/block; incomplete run invalid |
| Harness | Offline Python harness; query API + server-side evaluation capture keyed by request ID; retrieval profiles via server config; reports stored with manifest | New eval API endpoints; unit tests only | No API contract change; uses production path | Capture store, runner, report/gate artifacts; no CI workflow change in MVP |

## Operational Behavior

| Decision | Selected option | Alternatives considered | Reasoning | Impact on implementation |
|---|---|---|---|---|
| Sync vs async | Ingestion asynchronous via Service Bus; query path synchronous | Sync ingestion; async Q&A | Design requirement; bounded query latency | 202 upload + status polling; query returns `Answer` synchronously |
| Retry behavior | Ingestion max 5 attempts, exponential backoff 30s–1800s ±20% jitter, DLQ after exhaustion; permanent failures fail fast; LLM/embedding calls have bounded per-call retries | Unlimited retries; no retries | Predictable recovery/visibility | Worker retry state, DLQ diagnostics, timeout/retry config |
| Configuration | Externalized env settings with defaults in spec; missing required config names setting and fails; existing env names preserved; new settings added by implementation PR | Hard-coded values; silent defaults | NFR-5.3 and reproducibility | `Settings`/`.env.example` additions listed in operations spec (not modified here) |
| Health/readiness | Preserve existing `/health`; readiness endpoint deferred because not in shared API contract | Add `/ready` now | Avoid modifying shared API/test contract | Startup/config checks only; readiness contract change tracked. The application foundation mounts an interim application-level `GET /ready` probe outside the contract (Q12) |
| Observability | Structured logs, OTel stage spans, basic counts/latency/cost, audit events | Dashboards/alerts/CI gates now | MVP-sized; FR-10 partial | Instrumentation hooks; dashboards/alerting deferred (conflict) |

## Contract Conflicts and Gaps

These conflicts are documented rather than resolved by modifying shared contracts. Contract files remain unchanged.

| Conflict or gap | Existing requirement/contract | How this decision set handles it |
|---|---|---|
| Formats narrowed to PDF/TXT | FR-1.1 requires PDF, DOCX, HTML, Markdown, TXT; `DocumentFormat` has only `pdf`, `txt` | MVP supports PDF/TXT; other formats explicitly excluded; contract change needed to add formats |
| No malware scanning | FR-1.4 and threat T-07; contracts have no scanner interface/status | Excluded; upload validation only; production blocker/open question |
| No update/archive/delete/reindex HTTP API | FR-2.1–2.6, FR-11.1, FR-11.4; API contracts expose only upload, status, question | Internal lifecycle/version/purge semantics specified; endpoints deferred; contract change needed |
| Search contract lacks status/removal; cannot filter superseded/archived/purged | Design requires default retrieval only active; FR-2.2/2.4 | Index filters enforce effective dates; post-retrieval/citation re-checks enforce current state during request; status/removal contract extension is a blocker for updates/deletions |
| No metadata filters / document type | FR-3.4; `QuestionRequest`/`SearchQuery` have no filters; `DocumentMetadata` has no document type | No client filters in MVP; only implicit authorization/effective-date filters; contract change needed |
| Limited ACL model | FR-8.3/design ACL shape (explicit deny, site scope, per-document grants, tenant) absent from `UserContext`/`DocumentMetadata` | MVP classification/department/role/group policy only; gaps tracked |
| ParsedDocument has no layout/table/headings structure | Design expects section/table-aware chunking; `ParsedDocument` has text, pages, detected_language only | Heuristic section paths; tables flattened; page-bounded chunks; parser-contract change for richer structure |
| Search degradation not expressible | `RetrievedContext.degraded` exists, but `SearchResult` carries no degraded flag; no diagnostics return | Adapter degrades and records internal trace; contract extension required to populate context flag |
| No evaluation/diagnostics API endpoint | Evaluation design expects public query path for metrics; `Answer` has only citations | Offline runner uses query API + server-side evaluation capture keyed by request ID; no API change |
| No readiness endpoint | FR-11.6; API contract only documents existing `/health` | `/ready` deferred from the shared API contract; an interim application-level probe is mounted outside the contract (Q12) |
| No safety warning/abstention reason fields | FR-6.4/6.5; `Answer` has only `text`, `disposition`, `citations`, `language`, `model_id`, `prompt_version` | Conflict disclosure in text; internal reasons in trace/audit; no API field added |
| Runtime semantic citation support unverified | FR-7.3; runtime method TBD; no support-error contract type | Deterministic existence/membership/authorization checks at runtime; human evaluation covers support accuracy; second-call verification open question |
| No multi-turn/streaming | FR-6.7/6.8 optional/TBD | Excluded from MVP |

## Unresolved Questions

Tracked in [open-questions.md](open-questions.md). The MVP implementation can proceed against the documented contract-aligned behavior; the unresolved items are production or contract-extension blockers that require a decision before enabling the affected capability.

## References

- [Decisions index](README.md)
- [MVP scope specification](../specifications/mvp-scope.md)
- [Open questions](open-questions.md)
- [Shared contracts](../contracts/README.md)
- [ADR-0012](adr-0012-mvp-scope-and-document-support.md) through [ADR-0015](adr-0015-mvp-security-baseline.md)
