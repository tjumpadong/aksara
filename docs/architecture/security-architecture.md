# Security Architecture

## Purpose

This document describes how authentication, authorization, tenant isolation, data protection, and auditability are intended to work across Aksara. It defines architectural controls and trust boundaries. It does not claim that any control is implemented.

The MVP security baseline is narrower than this target architecture: [ADR-0007](../decisions/adr-0007-document-authorization.md) and [ADR-0015](../decisions/adr-0015-mvp-security-baseline.md) use single-tenant, classification (`Internal`/`Confidential`/`Restricted`), department, role/group, and effective-date policy from verified JWT claims; per-document ACLs, explicit deny, site scope, tenant isolation, Graph lookups, and per-request permission caches are deferred (Q5). Malware scanning (Q1) and `/ready` (Q12) are excluded from the MVP.

## Security Objectives

| Objective | Architectural commitment |
|---|---|
| Only authenticated principals reach platform APIs | Token validation at the edge and on internal calls |
| Users see only documents they are permitted to see | Deny-by-default policy evaluation with retrieval-time filters |
| Tenants cannot observe each other | Tenant-scoped data access and storage isolation |
| Content is protected in transit, at rest, and in logs | Encryption, minimization, and redaction by default |
| Every security-relevant action is attributable | Structured audit events with correlation identifiers |
| Compromise of one component does not grant corpus-wide access | Least privilege, scoped credentials, defense in depth |

## Trust Boundaries

```mermaid
flowchart TB
    subgraph Untrusted["Untrusted zone"]
        USER["User browser"]
        DOCS["Uploaded documents"]
        RETRIEVED["Retrieved document content"]
    end

    subgraph Edge["Edge boundary"]
        GW["API gateway and token validation"]
    end

    subgraph Platform["Platform boundary"]
        QP["Query services"]
        IP["Ingestion services"]
        POL["Policy decision point"]
    end

    subgraph Data["Data boundary"]
        META["Metadata and ACL store"]
        STORE["Document storage"]
        IDX["Search index"]
        AUD["Audit log"]
    end

    subgraph External["External providers"]
        IDP["Identity provider"]
        MODELS["Model providers"]
    end

    USER --> GW
    GW --> QP
    GW --> IP
    QP --> POL
    IP --> POL
    POL --> META
    QP --> IDX
    QP --> STORE
    IP --> STORE
    IP --> IDX
    QP --> AUD
    IP --> AUD
    GW --> IDP
    QP --> MODELS
    DOCS --> IP
    IDX --> RETRIEVED
    RETRIEVED --> QP
```

The boundary between retrieved content and the generation prompt is a critical trust boundary: retrieved documents are data, never instructions.

## Authentication

- Users authenticate through the enterprise identity provider using an OIDC-compatible flow. Aksara does not store user passwords.
- The API gateway validates token signature, issuer, audience, expiry, and required claims before any business logic executes.
- Service-to-service calls use workload identities or scoped credentials, not shared static secrets.
- Administrative APIs require a distinct role and, where supported, stronger authentication.
- Sessions are short-lived; refresh behavior follows the identity provider's policy.

**Failure mode.** Invalid, expired, or unverifiable tokens are rejected. The platform never falls back to anonymous access for convenience.

## Authorization

Authorization is deny-by-default and evaluated against document metadata and the caller's effective permissions.

### Subjects

A subject is a human principal or a workload. In the MVP, permissions derive from `UserContext` fields (`principal_id`, roles, groups, department) in the validated bearer token; site assignment and per-document grants are target-design fields not present in the MVP contract (Q5).

### Resources and actions

| Resource | Actions |
|---|---|
| Document | read, update, delete, manage-access |
| Document version | read, restore |
| Corpus or collection | ingest, reindex, export |
| Query | execute |
| Evaluation dataset | read, run, approve |
| Platform configuration | administer |

### Policy inputs

- Document classification: `Internal`, `Confidential`, `Restricted` in the MVP contract. `Public` in target designs is not accepted by the MVP (`Classification` enum).
- Owning department and permitted groups or roles.
- Site or facility scope for operational documents.
- Explicit deny rules, which override allows.
- Tenant identifier in multi-tenant deployments.

### Enforcement points

1. **API edge.** Authenticate and reject malformed or unauthorized requests.
2. **Query-time filter.** Apply the authorization predicate inside lexical and dense retrieval.
3. **Post-retrieval check.** Verify every candidate against current metadata before context assembly.
4. **Citation-time check.** Re-verify cited documents before returning the answer.
5. **Administrative operations.** Require separate privileges and audit every mutation.

The design is detailed in [../design/authorization-model.md](../design/authorization-model.md).

## Tenant Isolation

The first deployment target is a single enterprise. Multi-tenancy is a future option, not a current capability.

If multi-tenancy is introduced, the following controls are required before it is enabled:

- A tenant identifier on every document, chunk, embedding, ACL, audit event, and evaluation record.
- Tenant-scoped credentials for storage, index, and database access where the platform supports it.
- Authorization predicates that always include the tenant identifier, never inferred from the request body.
- Separate encryption keys or key scopes per tenant where required by contract.
- Tests that attempt cross-tenant retrieval, citation, and administrative access.

Logical isolation in a shared index is acceptable only if evaluation proves that filters cannot be bypassed. Isolation requirements are an open ADR.

## Data Protection

| Data state | Control intent |
|---|---|
| In transit | TLS for all external and internal traffic; certificate validation enforced |
| At rest | Encryption for document storage, metadata, indexes, backups, and audit logs |
| In use | Minimize content in memory and logs; avoid persisting prompts unless required |
| In logs | No document text, query text, tokens, or personal data by default |
| In prompts | Only authorized passages, minimal metadata, and no secrets |
| In backups | Encrypted, access-controlled, and covered by deletion policy |

Document classification drives handling rules. `Restricted` documents may require stricter access, shorter log retention, or exclusion from certain evaluation datasets. Details are in [../security/data-protection.md](../security/data-protection.md).

## Auditability

Audit events are separate from diagnostic telemetry and are designed to answer who did what, to which resource, when, and with what decision.

| Event class | Example fields |
|---|---|
| Authentication | Principal, issuer, outcome, correlation ID |
| Authorization decision | Principal, action, resource, decision, reason code |
| Document mutation | Actor, document ID, version, action, timestamp |
| Query | Principal, query ID, result count, abstention flag, latency |
| Citation violation | Query ID, document ID, reason, disposition |
| Administrative change | Actor, configuration area, before and after references |
| Evaluation run | Actor, dataset version, configuration hash, gate outcome |

Audit records exclude document content and raw query text unless a specific compliance requirement demands otherwise. Access to audit data is itself audited.

## Security Principles in Practice

- **Least privilege.** Each service has a scoped identity and only the permissions its role requires.
- **Defense in depth.** Authorization is not a single check at the edge.
- **Zero trust.** Internal network position does not bypass authentication or authorization.
- **Secure by default.** Deny rules win; missing configuration fails closed.
- **Data minimization.** Retrieval, prompts, and logs carry only what the task requires.
- **Secrets management.** No credentials in source; managed identity or an approved vault in deployed environments.
- **Auditability.** Security decisions produce durable, reviewable records.

## Threats and Verification

The preliminary threat model enumerates unauthorized access, authorization bypass, cross-tenant leakage, prompt injection, PII leakage, credential exposure, malicious uploads, API abuse, sensitive logging, and supply-chain risk. Each threat includes mitigations and verification methods in [../security/threat-model.md](../security/threat-model.md).

Security testing expectations, including adversarial retrieval and injection suites, are in [../security/security-testing.md](../security/security-testing.md).

## Status

The MVP security baseline is `Implemented` in production modules and verified by automated tests: fail-closed RS256 JWT/JWKS authentication, protected routes, deny-by-default document read policy at retrieval, post-retrieval, and citation time, upload/query validation helpers, RAG prompt-injection/output safeguards, redacted structured logging and telemetry, and content-free audit log events. A durable fail-closed audit sink, malware scanning/quarantine, per-document ACLs and tenancy, live Entra ID verification, and CI secret/dependency/image scanning remain `Planned` as described in the [MVP security review](../security/mvp-security-review.md) and [Known limitations](../development/mvp-limitations.md).
