# ADR-0007: Document Authorization Model

## Status

`Accepted`

## Date

`2026-12-16`

## Context

The MVP shared contracts define a minimal identity context:

- `UserContext` contains `principal_id`, `roles`, `groups`, and optional `department`.
- `DocumentMetadata` contains `title`, `owner`, `department`, `classification` (`Internal`, `Confidential`, `Restricted`), `language`, `effective_from`, `effective_to`, and `source_reference`.
- `SearchQuery` carries `UserContext`; `SearchProvider.search` must apply authorization filters inside retrieval and return only authorized `SearchResult` values.
- The API contract authenticates every endpoint with `Authorization: Bearer <token>` and requires `UserContext` to be derived from verified claims, never request fields.

The design model anticipates a richer ACL with explicit deny rules, site scope, and per-document grants. Those fields are not present in the MVP contracts.

## Problem

What deny-by-default document access policy, enforcement points, cache/propagation rules, and audit behavior can the MVP implement using only the shared contract fields while remaining safe and extensible?

## Decision Drivers

- Deny by default when identity attributes are absent or do not match an allow rule.
- No unauthorized chunk may be scored, counted, or returned; no existence disclosure.
- Authorization must be enforced inside retrieval and re-checked before context assembly and citation release.
- The policy must use only `UserContext` and `DocumentMetadata` fields available in the contract.
- Security-relevant decisions must be auditable without logging content.

## Options Considered

### Option 1: Classification + department + role policy over contract fields (chosen)

**Description.** Resolve a `UserContext` from the verified bearer token. Compile a filter for Azure AI Search from the caller's roles, groups, and department and the document's classification and department. Re-check current metadata/state after retrieval and again for citations. Define explicit role/department rules and deny by default.

**Advantages.** Implementable with the existing `UserContext`, `DocumentMetadata`, and `SearchProvider` contracts; deterministic and testable; no new ACL fields or policy service dependency; fits the MVP "no complex RBAC layer" constraint.

**Disadvantages.** No per-document grants, explicit deny rules, site scope, or tenant scope in the MVP; confidential/restricted access is coarser than the target design.

### Option 2: Add a full per-document ACL and policy engine (OPA-like)

**Description.** Expand contracts with ACL fields, deny rules, site scope, policy versions, and a separate policy decision point.

**Advantages.** Closer to the target authorization model.

**Disadvantages.** Requires shared-contract changes, a new service/dependency, broader implementation, and is disproportionate for the MVP.

### Option 3: Role-only access

**Description.** Allow access solely by role, ignoring department and classification.

**Advantages.** Simplest filter.

**Disadvantages.** Any employee could read Confidential/Restricted documents across departments; fails the security objective.

### Option 4: Post-filter results in orchestration

**Description.** Retrieve without authorization filters and discard unauthorized results in application code.

**Advantages.** Simple search adapter.

**Disadvantages.** Prohibited by requirements and design: leaks counts/scores/timing, scores unauthorized content, and cannot guarantee zero leakage.

## Decision

Adopt Option 1.

### Principal resolution

1. Every endpoint except the existing health endpoint requires a valid bearer JWT issued by the configured identity provider. Validate signature via the provider's JWKS, `issuer` (`AUTH_ISSUER`), `audience` (`AUTH_AUDIENCE`), `exp`, and `nbf`; reject missing, expired, malformed, or wrong-audience tokens with `401 unauthorized`.
2. Derive `UserContext` only from validated claims: `principal_id` from the token subject claim (`sub`), `roles` and `groups` from configured claim names, and `department` from a configured claim. Missing `principal_id` is `401`. Missing optional roles/groups/department leaves the corresponding sets/field empty and therefore denies rules that require them.
3. Never accept roles, groups, department, principal identity, or resource scope from request headers, query parameters, body fields, or filters.

### MVP role and access matrix

Role names are configured values; the defaults below are the logical policy. Any authenticated principal may have multiple roles/groups.

| Document classification | Access rule (must match all conditions; deny by default) |
|---|---|
| `Internal` | Caller has at least one query role: `employee`, `knowledge_admin`, `security_admin`, or `evaluator`; effective date is current |
| `Confidential` | Caller has a query role AND `user.department` is non-empty AND equals `document.metadata.department`; effective date is current |
| `Restricted` | Caller has a query role AND `user.department` is non-empty AND equals `document.metadata.department` AND (`user.roles` contains `restricted_reader` OR `user.groups` contains configured group `restricted-readers`); effective date is current |

Additional rules:

- `knowledge_admin` may upload documents (`POST /api/v1/documents`) and view status only for documents readable under the matrix; other principals receive `403 forbidden` without existence disclosure.
- `security_admin` may review audit records; `platform_operator` has no default document read access; `evaluator` runs evaluations only against synthetic data and authorized principals.
- Classification is not an implicit allow rule; every access must match its row.
- Department comparison is exact string equality after trimming; Unicode/case normalization is not performed silently.
- If a required attribute (role, department, group for Restricted) is missing, the decision is deny.

**Contract conflict.** The target `docs/design/authorization-model.md` and FR-8.3 mention explicit deny rules, site scope, per-document ACLs, roles, and attributes that do not exist in the MVP contracts. The MVP policy above implements only the subset expressible through `UserContext` and `DocumentMetadata`; these gaps are recorded in the [decision summary](mvp-decision-summary.md) and [open questions](open-questions.md).

### Enforcement points

| Point | Behavior |
|---|---|
| API edge | Authenticate, resolve `UserContext`, and reject query requests from callers with no query role (`403 forbidden`) before retrieval |
| Retrieval | `SearchProvider` builds an authorization predicate from `UserContext` + policy and applies it inside the Azure AI Search hybrid query for both lexical and vector paths. Unauthorized chunks are not scored, counted, or returned |
| Post-retrieval | Orchestration re-evaluates each `SearchResult` against current metadata/state fetched from `DocumentRepository` before adding it to `RetrievedContext`; denied candidates are dropped and audited |
| Citation release | Before returning `Answer.citations`, re-check every cited version's metadata, state, and authorization; any denial withholds the entire answer and emits a security audit event |
| Document operations | Admin actions require an authorized role and ownership/department checks; no anonymous or query-only path mutates state |

### Filter compilation

The search adapter compiles the authorization predicate from the caller's roles, groups, department, the configured role/group policy, the current business date, and the indexed `classification`/`department`/`effective_from`/`effective_to` fields. The predicate must use parameterized/escaped values and must never be constructed from raw request text. The policy compiler is a reviewed security component with unit tests; if it cannot produce a predicate, the adapter must not issue an unrestricted query.

**Contract gap.** `IndexedChunk` and `SearchResult` have no lifecycle `status` field and `SearchProvider` has no delete/status update method. The index query can enforce classification, department, and date range, but it cannot enforce `active` versus `superseded`/`archived`/`purged`. The post-retrieval and citation re-checks enforce current state and compensate during a request; enabling supersession, archive, or deletion requires a contract extension for index status/removal. The MVP upload-only HTTP surface does not create superseding versions, so the gap is tracked as a blocker for lifecycle features rather than hidden.

### Caching and propagation

- The MVP does not cache authorization decisions or resolved user permissions per request. Claims are taken from the validated token on every request; JWKS keys may be cached for at most 300 seconds (`AKSARA_AUTH_JWKS_CACHE_SECONDS`).
- Document metadata/state read for post-retrieval and citation checks is fetched fresh; there is no per-document authorization cache.
- Role/group/department changes made in the identity provider become effective when the caller's access token is reissued; the maximum effective interval is the access-token lifetime configured in the identity provider (target <= 15 minutes). This is an identity-provider configuration requirement, not an application cache.
- Because metadata is immutable per version in the MVP contract, a classification or department change requires a new version or a contract extension; the policy must re-check current version metadata on every request.
- Denials and withholding are audited; existence and counts are never disclosed in error responses.

### Audit events

Record every request-level authorization allow/deny decision and every document mutation, post-retrieval denial, citation withholding, and security event. Include: timestamp UTC, request ID, principal ID (opaque claim), action, resource identifier when allowed to record, decision (`allow` or `deny`/`withheld`), reason code, policy version/configuration hash, and source. Do not include document content, query text, tokens, or personal data. Per-chunk search filtering is represented by the query-level authorization decision and result counts; application-level post-retrieval/citation denials are recorded individually with resource IDs and reason codes. Audit events are separate from diagnostic logs/traces and are access-controlled.

## Trade-offs

| Dimension | Accepted cost | Why acceptable |
|---|---|---|
| Security | No explicit deny, site scope, or per-document grants in MVP | Uses contract fields; deny by default; highest-impact baseline classification/department enforcement; gaps documented |
| Performance | Post-retrieval and citation re-checks add repository reads | Bounded to <=20 candidates and cited passages; avoids stale authorization |
| Cost | No policy-engine service | Simple in-process policy compiler; no additional infrastructure |
| Operability | Access changes require token refresh and new versions for metadata changes | Bounded token lifetime; explicit limitations |
| Complexity | Small policy matrix with provider-specific filter compilation | Easier to test than a generalized ACL engine |

## Consequences

### Positive

- Unauthorized chunks are excluded inside the backend query and re-checked before generation and release.
- Policy depends only on verified identity claims and authoritative document metadata.
- Authorization decisions and denials are auditable without content logging.

### Negative

- Restricted access is coarser than the design's per-document ACL; site-scoped and explicit-deny requirements are not met in the MVP.
- Superseded/archived/deleted records cannot be filtered in the search query until the shared search contract carries status or removal.
- Access-token lifetime bounds membership/role revocation propagation.

### Neutral

- The single-enterprise deployment has no tenant field in the MVP contracts.
- Group memberships are evaluated as claims from the token; no directory lookup is performed by the application.

## Validation

- Unit tests for the policy matrix: missing role, missing department, department mismatch, Internal/Confidential/Restricted cases, Restricted role/group, case sensitivity, multi-role principals.
- Integration/adversarial tests with two departments and overlapping roles: unauthorized chunks never returned, counted, or cited; no existence disclosure in errors.
- Tests assert the authorization predicate is present in the Azure AI Search query before scoring and that filter compilation escapes values and fails closed on errors.
- Security tests verify `401` for missing/invalid/expired tokens and `403` for authorized-but-forbidden actions.
- Reopen when a document ACL/site-scope requirement or shared contract extension lands; the MVP policy is a baseline, not the target model.

## References

- [Authorization model design](../design/authorization-model.md)
- [Shared domain models](../contracts/domain-models.md)
- [API contracts](../contracts/api-contracts.md)
- [Internal interfaces](../contracts/internal-interfaces.md)
- [ADR-0015](adr-0015-mvp-security-baseline.md)
- [Security specification](../specifications/security.md)
