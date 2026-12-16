# Authorization Model Design

## Purpose

This document defines how Aksara decides whether a principal may read a document, retrieve its chunks, or receive a citation to it. Authorization is deny-by-default and enforced at multiple points in the request path.

**MVP alignment.** The MVP implements the contract-aligned subset in [ADR-0007](../decisions/adr-0007-document-authorization.md) and the [security specification](../specifications/security.md): `UserContext` roles/groups/department from the validated JWT and document `classification` plus `department`/effective dates. Tenant, site scope, explicit deny, per-document grants, directory lookups, and permission caches are target-design extensions not present in the MVP contract (Q5). No per-request authorization decision cache exists in the MVP.

## Responsibilities

- Resolve a principal's effective attributes from trusted identity claims.
- Evaluate document policy for a requested action.
- Produce an authorization scope usable by retrieval.
- Re-check access at citation time.
- Audit allow and deny decisions.
- Keep administrative privileges separate from query access.

## Subjects, Resources, and Actions

### Subjects

| Subject | Description |
|---|---|
| Employee | Authenticated user who can query and read authorized answers |
| Knowledge administrator | Manages documents, metadata, and corpus operations |
| Security administrator | Manages classification and access policy; reviews audit |
| Platform operator | Operates infrastructure; does not automatically read content |
| Evaluator | Runs and reviews evaluations; access is scoped to synthetic data |
| Workload | Service identity used for internal calls |

### Resources

- Document and document version.
- Chunk and citation.
- Corpus or collection.
- Query.
- Evaluation dataset and run.
- Policy and configuration.

### Actions

`read`, `query`, `create`, `update`, `delete`, `manage-access`, `archive`, `reindex`, `evaluate`, `administer`.

## Policy Inputs

| Attribute | Source | Example |
|---|---|---|
| Tenant | Identity and request context | `varnethara` |
| Principal ID | Identity provider | Opaque subject identifier |
| Roles | Identity provider and platform roles | `employee`, `hr-reader`, `knowledge-admin` |
| Groups | Identity provider | `station-operations`, `fuel-safety` |
| Department | Identity provider or directory | `operations`, `human-resources` |
| Site scope | Identity provider or assignment | `station-varnethara-central`, `terminal-north-gateway` |
| Document classification | Document metadata | `Internal`, `Confidential`, `Restricted` |
| Document owner and ACL | Metadata store | Department, groups, explicit users |
| Document state | Lifecycle metadata | `Active`, `Superseded`, `Archived` |
| Effective dates | Document metadata | Valid-from and valid-to |

## Policy Semantics

- **Deny by default.** A request is allowed only if an explicit allow rule matches.
- **Explicit deny overrides allow.** A deny rule for a principal, group, or classification wins.
- **Attribute completeness.** If required attributes are missing, the decision is deny, not a broader match.
- **State awareness.** Only effective, active versions are readable through default query access. Archived and superseded versions require a reviewer role and an explicit request.
- **No client-supplied authority.** Tenant, department, and role claims come from validated identity or platform metadata, never from request parameters.
- **Administrative separation.** Query access does not imply document management. Document management does not imply policy management.

## Enforcement Points

```mermaid
flowchart LR
    TOK["Validated identity token"] --> RES["Resolve attributes"]
    RES --> PDP["Policy decision"]
    PDP --> SCOPE["Authorization scope"]
    SCOPE --> RET["Retrieval filter"]
    RET --> CAND["Authorized candidates"]
    CAND --> POST["Post-retrieval re-check"]
    POST --> CTX["Context assembly"]
    CTX --> CIT["Citation re-check"]
    CIT --> RESP["Response"]
    PDP --> AUD["Audit event"]
    POST --> AUD
    CIT --> AUD
```

1. **API edge.** Reject invalid tokens and requests for actions the principal cannot perform at all.
2. **Retrieval.** Apply the scope inside lexical and dense queries. Unauthorized chunks are not scored or counted.
3. **Post-retrieval.** Re-evaluate candidates against current metadata before they enter the prompt. This catches permission changes during the request.
4. **Citation.** Re-evaluate cited documents before the response is released. A failure is a security event.
5. **Document operations.** Check ownership and administrative role on every mutation.

## Conceptual ACL Shape (target design, not in MVP contract)

The exact schema is TBD for a future contract extension; the MVP uses only `UserContext` and `DocumentMetadata` fields. The target model requires:

| Field | Purpose |
|---|---|
| `document_id`, `version` | Resource identity |
| `tenant_id` | Isolation scope |
| `classification` | Baseline handling level |
| `owner_department` | Primary accountability |
| `allowed_departments` | Department-level read grants |
| `allowed_groups` | Group-level read grants |
| `allowed_users` | Explicit user grants, used sparingly |
| `site_scope` | Facility restriction, if applicable |
| `deny_rules` | Explicit exclusions that override grants |
| `effective_from`, `effective_to` | Temporal validity |
| `updated_at`, `updated_by` | Change provenance |

ACLs are authoritative in metadata. The search index stores references and the attributes required for filtering; it does not become an independent source of truth.

## Caching and Propagation

**MVP.** Authorization decisions and effective permissions are not cached per request. Claims are taken from the validated token on every request; metadata/state is fetched fresh for post-retrieval and citation re-checks; only JWKS keys are cached, for at most 300 seconds (`AKSARA_AUTH_JWKS_CACHE_SECONDS`). Role/group/department changes take effect when the identity provider reissues the token (target access-token lifetime <= 15 minutes).

**Target design (not MVP).** Effective permissions may be cached with a short TTL, policy-versioned caches invalidated on change, and retrieval filters may include policy version where supported.

## Administrative Roles

| Role | Capabilities | Restrictions |
|---|---|---|
| Knowledge administrator | Upload, update, archive, reindex, manage document ACL within owned departments | Cannot change classification policy or read restricted content outside grants |
| Security administrator | Define classification rules, manage policy, review audit | Cannot modify document content |
| Platform operator | Deploy, monitor, rotate credentials | No default content access; break-glass access is audited |
| Evaluator | Run evaluations, view reports | Synthetic datasets only unless explicitly approved |

## Audit Requirements

Every decision records:

- Principal identifier and effective roles.
- Action and resource identifier.
- Decision and reason code.
- Policy version and attribute source.
- Timestamp and correlation ID.
- Whether the resource was returned, withheld, or not found.

Audit records do not contain document content. Access to audit data is itself audited.

## Design Considerations

- **Leakage through metadata.** Search result counts, timing, and error messages can reveal restricted content. Responses are normalized to avoid this.
- **Group explosion.** Large group memberships complicate filters. The design may need compiled scopes rather than raw group lists.
- **Delegation.** Department administrators may grant access within their scope; delegation rules are TBD.
- **Break-glass access.** Emergency access must be time-bound, justified, and reviewed. It is not a normal role.
- **Multi-tenancy.** If introduced, tenant scope is a mandatory filter on every resource and cache key.
- **Policy testing.** Policies are tested with synthetic principals and documents before production use.

## Failure Scenarios

| Scenario | Behavior |
|---|---|
| Identity provider unavailable | Reject new authentication; existing sessions follow token expiry |
| Policy decision unavailable | Fail closed |
| Attribute claim missing | Deny and audit |
| Permission revoked mid-request | Citation re-check denies and withholds |
| Stale cache after revocation | Bounded by TTL; monitored; forced invalidation where supported |
| Document classified after indexing | Retrieval filter uses current metadata; re-check catches mismatch |
| Audit sink unavailable | Security-relevant operations fail closed or queue durably per policy |

## Future Extension Points

- Attribute-based policy language with versioned rules.
- Time-bound delegated access with approval workflow.
- Purpose-based access for investigations.
- Fine-grained field-level restrictions.
- External policy engine if scale or governance requires it.

## Related Documents

- [Security architecture](../architecture/security-architecture.md)
- [Threat model](../security/threat-model.md)
- [Retrieval engine](retrieval-engine.md)
- [RAG orchestration](rag-orchestration.md)
- [Data protection](../security/data-protection.md)
