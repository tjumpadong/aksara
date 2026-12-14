# Security Documentation

## Purpose

This section specifies how Aksara protects confidential documents, identities, and derived data. It contains a preliminary threat model, data-protection requirements, and the security testing approach. It does not claim that controls are implemented.

## Documents

| Document | Purpose |
|---|---|
| [Threat model](threat-model.md) | Threats, impact, mitigations, and verification approaches |
| [Data protection](data-protection.md) | Classification, lifecycle, encryption, minimization, and retention |
| [Security testing](security-testing.md) | Test levels, adversarial suites, and release gates |

## Security Principles

1. **Least privilege.** Every human and workload receives the minimum permissions required for its role.
2. **Defense in depth.** Authorization is enforced at the edge, in retrieval, after retrieval, and at citation time.
3. **Zero trust.** Network location does not establish trust. Every call is authenticated and authorized.
4. **Secure by default.** Deny-by-default policy, encrypted transport, closed administrative surfaces, and no permissive fallbacks.
5. **Data minimization.** Retrieve, prompt, log, and retain only what the task requires.
6. **Secrets management.** No credentials in source control; managed identity or an approved secrets manager in deployed environments.
7. **Auditability.** Security-relevant actions are recorded in an immutable, access-controlled audit trail.

## Assets

| Asset | Sensitivity |
|---|---|
| Source documents | High; may contain confidential or restricted information |
| Extracted text and chunks | High; derived from source |
| Embeddings and indexes | High; can reveal content through inversion or retrieval |
| Identities and group memberships | High; personal and organizational data |
| Document ACLs and classification | High; defines access |
| Credentials and keys | Critical |
| Audit logs | High; contain behavioral metadata |
| Evaluation datasets | Medium; synthetic but may embed operational details |
| Telemetry | Medium; must exclude content and personal data |

## Trust Boundaries

- User browser to API gateway.
- API gateway to internal services.
- Ingestion services to uploaded content.
- Retrieved content to generation prompt.
- Platform to external identity and model providers.
- Platform to storage, index, and audit backends.

The full boundary diagram is in [../architecture/security-architecture.md](../architecture/security-architecture.md).

## Status

| Area | Status |
|---|---|
| Threat model | Implemented as documentation; controls `Planned` |
| Data protection requirements | Implemented as documentation; controls `Planned` |
| Security test plan | Implemented as documentation; tests `Planned` |
| Secret scanning in CI | Planned |
| Vulnerability disclosure process | TBD; see [SECURITY.md](../../SECURITY.md) |

## Related Documents

- [Security architecture](../architecture/security-architecture.md)
- [Authorization model](../design/authorization-model.md)
- [Contributing guide](../../CONTRIBUTING.md)
- [Runbook](../operations/RUNBOOK.md)
