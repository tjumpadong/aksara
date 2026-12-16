# ADR-0015: MVP Security Baseline

## Status

`Accepted`

## Date

`2026-12-16`

## Context

ADR-0011 selects Microsoft Entra ID, Azure Key Vault, workload identity, OpenTelemetry, and Azure Monitor. The shared API contract requires `Authorization: Bearer <token>` on every endpoint except the existing health route, and `UserContext` is derived only from verified claims. The design requires deny-by-default access, no secrets in source, no sensitive content in logs/traces, and auditable security decisions.

The MVP contracts do not include malware scanning, tenant fields, explicit deny/site-scope ACL fields, a readiness endpoint, or an evaluation API.

## Problem

What authentication, secret handling, logging/telemetry restrictions, and audit baseline should the MVP implement and what security requirements remain blocked or deferred by the contracts?

## Decision Drivers

- No anonymous access to document, query, or admin operations.
- No credentials in source; managed identity/Key Vault in deployed environments.
- No query text, document content, prompts, completions, tokens, or PII in default logs/traces.
- Security decisions must be attributable and auditable without content.
- Fail closed when identity, policy, or audit persistence is unavailable.

## Options Considered

### Option 1: Entra bearer JWT + workload identity/Key Vault + content-free telemetry + separate audit (chosen)

**Description.** Validate Entra-issued OIDC/JWT access tokens at the API boundary, derive `UserContext` from claims, use the policy in ADR-0007, fetch secrets via Key Vault/workload identity (no application API keys), emit redacted structured JSON logs and OpenTelemetry spans, and write security-relevant decisions to a separate audit sink.

**Advantages.** Aligns with ADR-0011 and existing skeleton (`AUTH_ISSUER`, `AUTH_AUDIENCE`, config, JSON logging, OTel); no new infrastructure; fits a single enterprise MVP.

**Disadvantages.** Requires Entra app roles/claims configuration and JWT validation implementation; cannot perform malware scanning or per-document ACLs without contract changes; audit durability depends on the audit sink.

### Option 2: API keys / shared secrets

**Description.** Issue service API keys or shared bearer tokens.

**Advantages.** Quick to implement locally.

**Disadvantages.** Violates least privilege, rotation, attribution, and the existing "no application API keys" rule; not acceptable.

### Option 3: Defer authentication and logging rules

**Description.** Add security after core functionality.

**Advantages.** Faster first slice.

**Disadvantages.** Creates insecure interfaces and data-handling debt; violates security requirements and threat model.

## Decision

Adopt Option 1.

### Authentication and identity

- Validate bearer JWTs on every endpoint except existing `GET /health`. Require `Authorization: Bearer <token>`; missing/invalid/expired/wrong-issuer/wrong-audience tokens return `401 unauthorized` with `WWW-Authenticate: Bearer` and no resource existence detail.
- Validate signature using the identity provider's JWKS, configured issuer (`AUTH_ISSUER`), configured audience (`AUTH_AUDIENCE`), `exp`, and `nbf`. Cache JWKS for at most 300 seconds (`AKSARA_AUTH_JWKS_CACHE_SECONDS`); on key rotation or refresh failure with no cached key, reject authentication (fail closed).
- Derive `UserContext` only from verified claims: `principal_id` (`sub`), `roles`, `groups`, `department`. Missing `sub` -> `401`; missing roles/groups/department -> corresponding access rules deny. Never read identity attributes from request bodies, headers other than the bearer token, query parameters, or app-level filters.
- Reject tokens with group-claim overage or marker claims that indicate incomplete group membership (`_claim_names`/groups overage) with `403 forbidden` and reason `incomplete_identity_claims`; MVP does not call Microsoft Graph. This is documented as a production question.
- Authorization is deny-by-default per [ADR-0007](adr-0007-document-authorization.md). Query-only roles cannot upload or mutate; upload requires `knowledge_admin` (or configured ingestion role).
- No anonymous fallback; no dev bypass in application code. Local development/tests use a test identity provider or signed test tokens against a configured test issuer; `AUTH_ISSUER`/`AUTH_AUDIENCE` must be set before the API accepts requests.

### Secrets and credentials

- No credentials, tokens, passwords, connection strings, or private keys in source, tests, fixtures, logs, error responses, or tracked `.env` files. `.env` stays untracked; `.env.example` contains names/non-secret defaults only.
- Deployed environments use Microsoft Entra workload identity and Azure Key Vault; managed data services use Entra/RBAC rather than service API keys (ADR-0011 baseline).
- `Settings` stores secret values in Pydantic `SecretStr` (already true for `DATABASE_URL`/Langfuse secrets); both update types keep `repr`/logs redacted. Never print settings objects.
- Missing required configuration for an enabled feature fails with an error naming the setting; do not silently fall back to an insecure default.
- A suspected credential exposure triggers revocation/rotation and incident handling per `SECURITY.md`; removing the value from a later commit does not revoke it.

### Logging and telemetry restrictions

| Allowed in logs/traces | Forbidden in logs/traces |
|---|---|
| Timestamp, level, logger, service, environment, request ID | Document text, chunk text, titles/section paths when derived from document content |
| Opaque `document_id`, `version_id`, `chunk_id`, `query_id`/request ID | Query/question text, prompts, model completions, embeddings/vectors |
| Action/operation, status/error code, reason code, counts, durations, token counts, cost estimates | Access tokens, authorization headers, cookies, API keys, connection strings, passwords |
| Role/group policy version or configuration hash, decision outcome | Personal data (names, emails, phone numbers, employee records), raw principal email/name |
| Stage names and latency | Raw provider SDK payloads or stack traces in client responses |

- Logs are structured JSON (existing `JsonLogFormatter`) on stdout; emit identifiers, outcomes, durations, and error codes only.
- Redaction is centralized in the logging/telemetry layer, not left to individual call sites. Debug/content capture is disabled by default; any temporary capture requires explicit time-bound authorization and audit and must not be added in the MVP.
- OpenTelemetry spans cover API request, auth, retrieval, context assembly, generation, citation validation, and ingestion stages with stage latency/counts; attributes must not include content or raw provider errors. Spans are not sampled for security-relevant error events (errors preserved).
- Stack traces stay in diagnostic storage, never in API responses or logs visible to clients.
- Quality/cost records and evaluation captures are access-controlled separately from diagnostic telemetry; they contain identifiers/scores, not raw document text by default.

### Audit events

Record security-relevant events separately from logs/traces, append-only and access-controlled:

- Authentication success/failure reason (no token material).
- Authorization allow/deny at request level: principal ID, action, decision, reason code, policy/config version, request ID, timestamp.
- Document upload/version creation, status transitions, retry/failure, deletion request/purge, admin mutations.
- Post-retrieval/citation denial or withholding: resource/version ID, reason, disposition (`withheld`), whether a security event was raised.
- Evaluation run start/result/gate decision and actor.
- Audit writes must not include document content, query text, prompts, completions, or personal data. If the audit sink is unavailable, fail closed for security-relevant operations rather than silently continuing.

### Security gaps and excluded controls

- **Malware scanning** (FR-1.4): no scanner stage/state/interface in the shared contracts; excluded from MVP and tracked as a production blocker/open question. Upload validation is not a substitute for AV scanning.
- **Per-document ACL, explicit deny, site scope, tenant isolation** (FR-8.3, design authorization model): not represented in `UserContext`/`DocumentMetadata`; ADR-0007 defines the allowed baseline subset.
- **Production readiness endpoint** (FR-11.6): not in the shared API contract; only existing `/health` remains.
- **Automated secret/dependency scanning and CI security gates**: existing repository policy calls for them; no workflow change is made in this MVP documentation task. Track as release gate.
- **Data residency, provider retention, regional deployment, private endpoints**: ADR-0011 leaves these for production; verify contractual/regional requirements before production data is processed.

## Trade-offs

| Dimension | Accepted cost | Why acceptable |
|---|---|---|
| Security | Missing malware scan/ACL richness/tenant isolation in MVP | Contract-aligned baseline; production blocked until gaps addressed; deny-by-default preserved |
| Operability | JWKS/claim configuration, audit sink, redaction tests required | Required for enterprise identity and incident review |
| Performance | Per-request JWT verification and metadata re-checks | Local validation with bounded JWKS cache; small policy checks |
| Cost | Audit storage and telemetry pipeline | Required evidence; sampling applies to diagnostics, not security events |
| Complexity | Separate redaction/audit layer | Prevents sensitive content leakage and keeps audit independent |

## Consequences

### Positive

- Only authenticated, authorized principals reach document operations.
- Secrets stay out of source and logs; telemetry is content-free by default.
- Security decisions are attributable and auditable.

### Negative

- Tokens with group overage are denied until Graph resolution or role-based redesign.
- Several security requirements cannot be met until shared contracts are extended (malware scan, tenant, explicit deny/site scope, readiness).
- Audit sink outage blocks security-relevant operations (fail closed).

### Neutral

- The MVP is single-tenant and has no tenant field.
- Local development uses test identities without application auth bypasses.

## Validation

- Unit/integration tests: missing/expired/wrong-audience/wrong-issuer tokens -> 401; missing role -> 403; policy matrix -> deny; overage claims -> 403; redaction tests with synthetic canary tokens/content ensure no content/token in logs/traces/responses.
- Adversarial suite: unauthorized retrieval/citation zero; prompt injection canary leakage zero; no existence disclosure in errors/counts.
- Secret review: tracked files and `.env.example` contain no secrets; `.env` untracked; CI secret scanning added when workflow changes are permitted.
- Reopen when malware scanning, tenant isolation, document ACL/site scope, or readiness contracts are added; production launch requires those gaps closed or explicitly risk-accepted by the owner.

## References

- [Security architecture](../architecture/security-architecture.md)
- [Threat model](../security/threat-model.md)
- [Data protection](../security/data-protection.md)
- [Security specification](../specifications/security.md)
- [ADR-0007](adr-0007-document-authorization.md)
- [ADR-0011](adr-0011-azure-technology-stack.md)
