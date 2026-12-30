# Open Questions

## Purpose

This file lists questions that remain unresolved after the MVP decision set. Each item is either a production blocker or requires a shared-contract change; none blocks implementing the documented MVP behavior against the current contracts.

| ID | Question | Why unresolved / affected requirement | Needed before |
|---|---|---|---|
| Q1 | Which malware scanning engine and deployment model should be used (for example ClamAV, a cloud scanning service), and what scanner interface/status fields should be added? | FR-1.4 and T-07 require scanning; shared contracts have no scanner port, status, or quarantine state | Production launch; any ingestion of untrusted real documents |
| Q2 | How should shared search contracts expose lifecycle `status`, chunk removal/purge, and degraded diagnostics? | `SearchProvider`/`IndexedChunk` cannot filter superseded/archived/purged versions or report degradation; FR-2.2/2.4/4.7 and deletion/update flows | Enabling document update, archive, or deletion |
| Q3 | Which HTTP endpoints and contracts should cover document versioning, update, archive/restore, delete, and reindex? | MVP API contract exposes upload, status, and question only; FR-2/FR-11.1/FR-11.4 | Implementing administrator lifecycle workflows |
| Q4 | Should query metadata filters and a `document_type` metadata field be added? | FR-3.4 and document-type filtering are not representable in `QuestionRequest`/`SearchQuery`/`DocumentMetadata` | Any metadata-filtered query feature |
| Q5 | What is the production ACL design for per-document grants, explicit deny, site scope, and multi-tenancy? | FR-8.3 and the target authorization design require fields not present in `UserContext`/`DocumentMetadata`; MVP policy is coarser | Production security review or any tenant/site-restricted deployment |
| Q6 | How should group-claim overage from Entra ID be handled, and what are the final app-role and claim mappings? | MVP denies overage tokens and uses default logical role names; production directory groups may exceed token limits | Entra app registration and production identity configuration |
| Q7 | Should OCR for scanned PDFs and additional formats (DOCX, HTML, Markdown) be added, and should the parser contract carry layout/table/heading structure? | OCR and those formats are excluded from the MVP; FR-1.1 and design layout needs require parser/contract work | Expanding document support beyond text PDF/TXT |
| Q8 | Which exact Azure OpenAI model versions, deployment capacities, region, and cost/latency budgets are approved, and what are the validated Thai quality results? | ADR-0011 leaves exact model versions, capacities, and regional deployment open; cost per query target is TBD after provider measurement | Production sizing/budget approval and first benchmark baseline |
| Q9 | What is the calibrated reranker cutoff and semantic-rank quality on the golden dataset, including regional availability/cost of Azure AI Search semantic ranking? | ADR-0005 initial threshold `2.0` and semantic ranking quality are unmeasured until benchmark evaluation | First retrieval evaluation baseline and any threshold change |
| Q10 | How should runtime semantic citation support and conflict disclosure be verified or gated? | FR-7.3 semantic support and conflict-disclosure target are TBD; MVP runtime checks are deterministic and semantic support is human-evaluated | Deciding whether to add model-assisted verification after baseline |
| Q11 | Where are golden datasets, evaluation captures, and reports stored and retained, and when will automated CI quality gates be enabled? | FR-9.5/9.6 have no workflow/API contract in MVP; evaluation captures may contain sensitive scores/IDs | First benchmark run and CI gating phase |
| Q12 | Does the shared API contract need a readiness endpoint, and what should be anonymous versus authenticated? | FR-11.6 and existing `GET /health` contract; adding `/ready` changes the anonymous endpoint surface. The application foundation currently mounts an interim application-level `GET /ready` probe outside the shared API contract (see [local development](../development/local-development.md)); it is an operational aid, not a contract commitment | Operational readiness/probe configuration |

## Assumptions used by the MVP decisions

These are documented assumptions rather than open blockers; they should be confirmed during review:

- Business dates use `Asia/Bangkok` unless `AKSARA_BUSINESS_TIMEZONE` is overridden; effective dates are inclusive.
- The single-enterprise deployment is single-tenant; no tenant field exists in the MVP contracts.
- All MVP evaluation and test data is synthetic; using production/enterprise documents is blocked until provider contracts, residency, and security gaps are resolved.
- PDFs and plain-text files are the only input formats; image-only/scanned PDFs are rejected as empty.
