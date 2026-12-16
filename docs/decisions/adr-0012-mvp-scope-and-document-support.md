# ADR-0012: MVP Scope and Document Support

## Status

`Accepted`

## Date

`2026-12-16`

## Context

The product requirements describe a bilingual enterprise knowledge platform for PDF, DOCX, HTML, Markdown, and plain text. The shared MVP contracts in [`docs/contracts`](../contracts/README.md) intentionally narrow the first implementation surface: `DocumentFormat` contains only `pdf` and `txt`; `Classification` contains `Internal`, `Confidential`, and `Restricted`; `DocumentMetadata` has no document-type or per-document ACL fields; and the API exposes only upload, status, question, and health operations.

The MVP must be small enough to implement and verify end to end while leaving a contract path for the full product requirements.

## Problem

Which formats, languages, workflows, and exclusions define the MVP so independent components build against one boundary without silently contradicting the shared contracts or the requirements?

## Decision Drivers

- One coherent vertical slice: upload -> process -> retrieve -> grounded answer with citations.
- Align with shared contracts and ADR-0011's Azure stack.
- Preserve Thai/English/mixed-language behavior and document-level security.
- Keep exclusions explicit so missing requirements are visible rather than assumed.

## Options Considered

### Option 1: Narrow contract-aligned MVP (chosen)

**Description.** Support PDF (text-extractable) and UTF-8 plain text documents; Thai, English, and mixed queries/documents; administrator upload and status, employee single-turn Q&A with citations or abstention; synthetic evaluation harness. Exclude formats and operations not represented in the shared contracts and record each conflict.

**Advantages.** Matches the existing contract code and API schemas; smallest end-to-end implementation; every included capability can be tested against the golden dataset and security suite.

**Disadvantages.** Does not yet satisfy every documented product requirement (DOCX/HTML/Markdown, OCR, malware scan, update/delete endpoints, metadata filters, per-document ACL fields, CI gates). Each gap must be tracked as a contract/product follow-up.

### Option 2: Implement the full requirements set immediately

**Description.** Add DOCX/HTML/Markdown parsing, OCR, malware scanning, update/delete APIs, full ACL fields, filters, multi-turn, streaming, and CI evaluation before first release.

**Advantages.** Closer to target requirements.

**Disadvantages.** Requires changes to shared contracts and a much larger surface; delays a verifiable vertical slice; increases security and operational risk.

### Option 3: Defer scope decisions

**Description.** Let each implementation team choose formats and workflows.

**Advantages.** No upfront decision.

**Disadvantages.** Incompatible ingestion, API, and retrieval implementations; security review cannot be completed.

## Decision

Adopt Option 1.

### Supported in the MVP

| Area | MVP scope |
|---|---|
| Document formats | `pdf` (text-extractable only) and `txt` (UTF-8), matching `DocumentFormat` |
| Document languages | Thai (`th`), English (`en`), mixed (`mixed`) |
| Classifications | `Internal`, `Confidential`, `Restricted` (no `Public` in the contract) |
| Administrator workflow | `POST /api/v1/documents` with file + required metadata + optional `Idempotency-Key`; `GET /api/v1/documents/{document_id}` for status/metadata of the latest version |
| Employee workflow | `POST /api/v1/questions` single-turn question; synchronous `Answer` with `answered` plus validated citations or `abstained` with no citations |
| Processing | Asynchronous ingestion behind Service Bus; parse, normalize, chunk, embed, index, activate |
| Retrieval | Authorized hybrid BM25 + dense retrieval with RRF fusion, semantic reranking, evidence cutoff |
| Generation | Evidence-only prompt, structured output, deterministic citation validation, abstention |
| Security | Entra ID bearer-token authentication, deny-by-default classification/department/role policy, citation re-check, audit events |
| Evaluation | Versioned synthetic golden dataset and offline harness on the query path; no CI automation |

### Explicitly excluded from the MVP

| Excluded capability | Requirement/design reference | Reason and handling |
|---|---|---|
| DOCX, HTML, Markdown formats | FR-1.1 | Shared `DocumentFormat` contract accepts only `pdf` and `txt`; conflict recorded |
| OCR / scanned or image-only PDFs | Design: extraction quality, future extension | PDFs without extractable text fail with `empty_document`; OCR deferred |
| Malware scanning / quarantine | FR-1.4, threat T-07 | No scanner stage/status/interface in shared contracts; upload validation covers type/size/encoding/structure only; conflict recorded and production launch blocked until added |
| Update, archive, restore, delete HTTP endpoints | FR-2, FR-11.1, API contracts | API contract exposes only upload and status; internal version/purge semantics are specified but not callable over HTTP; contract change required |
| Bulk ingestion / source connectors | FR-1.8 | Connector scope is TBD; excluded |
| Query metadata filters (document type, department, date, language) | FR-3.4 | `QuestionRequest`/`SearchQuery` have no filter fields; authorization and effective-date filters are implicit; excluded |
| Reindexing API/orchestration | FR-2.5, FR-11.4 | Requires lifecycle/search contract extensions; excluded from MVP |
| Per-document ACL, explicit deny, site scope, tenant isolation | FR-8.3, design authorization model | Not present in shared `UserContext`/`DocumentMetadata`; MVP uses classification + department + role/group policy; gaps recorded |
| Multi-turn conversation, streaming | FR-6.7, FR-6.8 | Optional/TBD in requirements; excluded |
| Admin web console, evaluation review UI | README planned capabilities | API and offline reports only; excluded |
| Automated CI quality/security gates | FR-9.6 | No CI workflow change in MVP; manual gate reports; excluded |
| Multi-tenancy | Security architecture (future) | Single-tenant contract models carry no tenant field |
| Public/deep-link document viewer | FR-7.6 | `Citation.deep_link` is populated from `source_reference` only when it is an absolute `http(s)` URL; otherwise null |
| Query rewriting, translation, synonym maps, learned sparse retrieval | FR-3.3 future extensions | Excluded; cross-language dense retrieval remains |
| Feedback capture, answer analytics, dashboards/alerting | FR-10, future expansions | Basic logs/traces/audit only; dashboards and alerts excluded |
| `ready` endpoint | FR-11.6 | Not in shared API contract; existing `/health` only; readiness contract change deferred |

### Core user workflows

1. An authorized administrator submits a PDF or UTF-8 TXT document with required metadata. The API validates authentication, authorization, metadata, file type/size/encoding/structure, and idempotency, stores the source and version as `stored`, enqueues processing, and returns `202 Accepted` with document/version identity.
2. The administrator reads `GET /api/v1/documents/{document_id}` to observe version status (`stored`, `processing`, `retry_pending`, `failed`, `indexed`, `active`, etc.) and safe failure reason until the version is active or failed.
3. An authenticated employee asks a Thai, English, or mixed-language question. The service returns an `answered` response with citations to authorized active evidence, or an `abstained` response with no citations and a safe explanation.
4. An evaluator runs the versioned offline evaluation harness against a pinned synthetic corpus/configuration and records the gate report.

### Conflict handling

The shared contracts take precedence for types and API shapes; requirements that conflict are not silently changed. Conflicts are enumerated in the [MVP decision summary](mvp-decision-summary.md#contract-conflicts-and-gaps) and tracked in [open questions](open-questions.md). No contract, test, fixture, or code file is modified by this decision record.

## Trade-offs

| Dimension | Accepted cost | Why acceptable |
|---|---|---|
| Security | No malware scan, per-document ACL, site scope, or tenant isolation in MVP | Contract-aligned baseline; documented blockers before production |
| Product completeness | Several FRs are not met by the MVP surface | Explicit scope and tracked gaps; vertical slice can be evaluated |
| Performance | Only PDF/TXT; single enterprise | Simpler parser/index paths and fewer formats to secure |
| Cost | Offline evaluation and human review remain | Measurable baseline before expanding |
| Complexity | Excluding formats and endpoints keeps surface small | Faster validation of core retrieval/grounding/security |

## Consequences

### Positive

- One shared contract surface drives API, ingestion, retrieval, and evaluation work.
- MVP success criteria are concrete and testable.
- Exclusions and conflicts are visible to reviewers and future roadmap work.

### Negative

- The MVP is not feature-complete against the full requirements document.
- Several requirements require follow-up contract changes before they can be implemented safely.

### Neutral

- Product roadmap/capability status remains `Planned`; these documents are decisions and specifications, not implementation evidence.

## Validation

- Every included workflow is exercised end to end in a later implementation PR against the shared contracts and synthetic fixtures.
- Reviewers confirm no excluded capability is implied by API or error responses.
- Reopen this ADR when a format, endpoint, filter, ACL field, malware scanner, OCR, or readiness contract is added.

## References

- [Shared contracts](../contracts/README.md)
- [Functional requirements](../requirements/functional-requirements.md)
- [MVP scope specification](../specifications/mvp-scope.md)
- [ADR-0011](adr-0011-azure-technology-stack.md)
- [ADR-0013](adr-0013-ingestion-lifecycle-and-metadata.md)
