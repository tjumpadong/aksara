# Security Specification

## Purpose

This specification defines implementation-ready MVP authentication, document access rules, enforcement points, secrets handling, logging/telemetry restrictions, and audit behavior. It aligns with [ADR-0007](../decisions/adr-0007-document-authorization.md), [ADR-0015](../decisions/adr-0015-mvp-security-baseline.md), and the shared contracts.

## Authentication

### Bearer token validation

- Every endpoint except existing `GET /health` requires `Authorization: Bearer <token>`. Requests without a valid token return `401 unauthorized` with `WWW-Authenticate: Bearer`; no anonymous fallback.
- Validate JWT signature against the identity provider's JWKS, issuer (`AUTH_ISSUER`), audience (`AUTH_AUDIENCE`), `exp`, and `nbf`. Reject invalid/expired/wrong-audience/wrong-issuer/malformed tokens with `401`.
- JWKS cache TTL is at most `AKSARA_AUTH_JWKS_CACHE_SECONDS=300`. On refresh failure with no cached key, fail closed (`401`/`503` without content). Key rotation uses key ID (`kid`) refresh.
- Require accepted signing algorithms configured for the provider (RS256 for Entra ID); reject `alg=none` or unexpected algorithms.
- Token claims mapping (configurable names, defaults below):
  - `principal_id`: `AKSARA_AUTH_PRINCIPAL_CLAIM=sub`
  - `roles`: `AKSARA_AUTH_ROLES_CLAIM=roles`
  - `groups`: `AKSARA_AUTH_GROUPS_CLAIM=groups`
  - `department`: `AKSARA_AUTH_DEPARTMENT_CLAIM=department`
  - Extra/unknown claims are ignored; no identity attribute is accepted from request body, query parameters, or identity headers other than the validated bearer token.
- Missing `principal_id` -> `401`. Missing roles/groups/department -> corresponding sets/field empty -> deny rules that require them.
- Token with group-claim overage/incomplete marker claims (`_claim_names` / groups overage) -> `403 forbidden` with reason `incomplete_identity_claims`; MVP does not call Microsoft Graph.
- Local development and tests use signed test tokens against a configured test issuer; no application-level auth bypass. `AUTH_ISSUER`/`AUTH_AUDIENCE` MUST be set before endpoints accept requests.

## Document access rules

Deny by default. A request is allowed only when the caller's `UserContext` matches an explicit rule and required attributes are present. Department comparison is exact string equality after trimming. Classification is not an implicit allow.

### Query/read matrix

| Classification | Rule (all conditions required) |
|---|---|
| `Internal` | Caller has at least one query role: `employee`, `knowledge_admin`, `security_admin`, or `evaluator` |
| `Confidential` | Caller has a query role AND `UserContext.department` is non-empty AND equals document metadata `department` |
| `Restricted` | Caller has a query role AND `UserContext.department` is non-empty AND equals document metadata `department` AND (`roles` contains `restricted_reader` OR `groups` contains configured restricted group `restricted-readers`) |

Role/claim names may be configured; defaults are those above. An empty roles set or missing department never grants access.

### Operation role matrix

| Operation | Allowed roles/conditions |
|---|---|
| `POST /api/v1/documents` upload | Role `knowledge_admin` (or configured ingestion role); validate metadata/file; document classification may be any accepted classification but uploader role does not bypass query rules |
| `GET /api/v1/documents/{document_id}` status | Caller must satisfy the read matrix for the document (`eligibility` + effective/current record); otherwise `403`/`404` without revealing restricted existence |
| `POST /api/v1/questions` | Caller must have a query role; retrieval applies matrix above |
| Review audit records (future/operator) | Role `security_admin` only |
| Evaluation run (offline) | Synthetic datasets only; role `evaluator`; never bypasses policy |
| Platform operations | Role `platform_operator`; no default document read access |

- No endpoint exists for document update/delete/archive/reindex/ACL in the MVP contract; any future mutation requires explicit administrative role + department scope + audit.
- Errors must not disclose restricted document existence, titles, counts, or scores. `403` for policy denial; `404` only where contract allows and the caller is not authorized to know existence.

## Enforcement points

1. **API edge:** authenticate token, resolve `UserContext`, reject callers lacking required action/query role (`401`/`403`) before business logic.
2. **Retrieval:** `SearchProvider` compiles an authorization filter from `UserContext` + policy and applies it inside the Azure AI Search query for both BM25 and vector retrieval; unauthorized chunks are not scored, counted, or returned. Filter construction is parameterized/escaped, reviewed, and tested; if it cannot be built, no query is issued.
3. **Post-retrieval:** after search, orchestration fetches current version metadata/state via `DocumentRepository` for each candidate; drops candidates failing current policy or not active/effective; audits denials; if repository fails, fail closed `503`.
4. **Citation time:** before returning `Answer.citations`, re-check each cited version's current metadata and state; any authorization failure withholds the whole answer, returns abstained with no citations, and writes a security audit event.
5. **Administrative operations (when added):** require role and resource ownership/department check; deny/allow audited.

### Caching and propagation

- No per-request authorization decision cache in the MVP. Re-read metadata/state for post-retrieval and citation checks.
- JWKS cache only, max 300 seconds.
- Identity-provider role/group/department changes take effect at token reissue; target access-token lifetime <= 15 minutes (identity-provider configuration).
- Metadata is immutable per version; policy changes require new version or a contract extension.
- Search index lifecycle status/removal is a contract gap; post-retrieval/citation checks compensate for current state, as documented in the decision summary.

## Secrets and credentials

- Never commit secrets, credentials, tokens, passwords, private keys, connection strings, or `.env` files. `.env` is untracked; `.env.example` contains names/non-secret defaults only.
- Deployed environments use Microsoft Entra workload identity + Azure Key Vault; data services use Entra/RBAC, not service API keys (ADR-0011 baseline).
- `Settings` secret values use `SecretStr`; do not log/print settings. No secret values in test fixtures, error messages, logs, or traces.
- Missing required setting for an enabled feature fails with an error naming the setting; no insecure fallback.
- Suspected exposure follows `SECURITY.md`: revoke/rotate, preserve evidence, do not rely on deleting a later commit.

## Logging, telemetry, and audit

### Allowed and forbidden fields

| Allowed in logs/traces | Forbidden in logs/traces |
|---|---|
| Timestamp, level, logger, service, environment, request ID | Document/chunk text, titles/section paths derived from content, prompts, completions, embeddings |
| Opaque `document_id`, `version_id`, `chunk_id`, request/query ID | Question/query text, bearer tokens, Authorization headers, cookies, API keys, connection strings, passwords |
| Operation, status/error/reason code, counts, durations, token counts, cost estimates | Personal data (names, emails, phone numbers, employee records), raw principal names |
| Policy/configuration version or hash, decision outcome | Raw provider SDK payloads, stack traces in client responses |

- Structured JSON logs use the existing formatter schema; add only allowed fields. Redaction is centralized; unit tests scan log/trace output for synthetic canary tokens/content.
- OpenTelemetry spans: request, authentication, retrieval, post-check, context assembly, generation, citation validation, ingestion stages. Attributes are IDs, outcomes, counts, durations only; errors preserve error codes, not payloads.
- Diagnostic telemetry sampling is permitted; security errors and audit events are not sampled away.
- Debug/content capture is disabled by default and not included in the MVP.

### Audit events

Audit events are separate from diagnostic logs/traces, append-only and access-controlled. Minimum fields: UTC timestamp, request ID, principal ID (opaque), action, resource ID when allowed, decision (`allow`, `deny`, `withheld`, `mutation`), reason code, policy/config version, source, and outcome. Required events:

- Authentication success/failure (reason code, no token material)
- Request-level authorization allow/deny (query, upload, status)
- Document version creation/status transitions/failure/purge/retry
- Post-retrieval denial, citation withholding, security event (`unauthorized_citation`, unknown citation)
- Administrative changes (when present), evaluation run start/result/gate
- Audit sink unavailable -> fail closed for security-relevant operations; do not silently continue.
- Audit never includes document content, query text, prompts, completions, tokens, or personal data.

## Security gaps and excluded controls

- **Malware scanning** (FR-1.4): excluded; no scanner interface/status in contracts. Upload validation is not a substitute. Production blocker Q1.
- **Per-document ACL/explicit deny/site scope/tenant**: excluded; not in `UserContext`/`DocumentMetadata`. Q5.
- **Readiness endpoint** (`/ready`, FR-11.6): not in MVP API contract; only `/health`. Q12.
- **CI secret/dependency scanning**: repository policy calls for it; no workflow change in this documentation task.
- **Residency/provider retention/private endpoints**: verify before production data; ADR-0011 follow-ups.

## Related Documents

- [ADR-0007](../decisions/adr-0007-document-authorization.md)
- [ADR-0015](../decisions/adr-0015-mvp-security-baseline.md)
- [Authorization model](../design/authorization-model.md)
- [Threat model](../security/threat-model.md)
- [Data protection](../security/data-protection.md)
- [API contracts](../contracts/api-contracts.md)
