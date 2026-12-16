# Security Policy

## Purpose

This document states how to report security issues in Aksara and the rules every contributor must follow to keep credentials and confidential data out of the repository. It applies to the repository and to any future deployment.

Aksara is currently a documentation baseline plus an application and infrastructure skeleton. The FastAPI skeleton serves `/health`; product capabilities are not implemented and there is no supported release.

## Supported Versions

| Version | Supported |
|---|---|
| None yet | No released version exists |

Security support begins with the first tagged release. Until then, security reports concern documentation, repository configuration, and design flaws.

## Reporting a Vulnerability

Do not open a public issue for a suspected vulnerability. Public disclosure can expose users before a fix is available.

Use one of the following private channels:

- The repository's private security advisory feature, once the repository is hosted on GitHub.
- A security contact designated by the project owner. The address is `TBD` and must be configured before the first public release.

Include:

- A description of the issue and the component or document affected.
- Reproduction steps or a proof of concept.
- Potential impact and affected versions.
- Any suggested remediation.
- Whether the issue is already public.

Do not include real credentials, personal data, or confidential documents in a report. Use synthetic examples.

## Response Expectations

| Stage | Target |
|---|---|
| Acknowledgement | Within 3 business days |
| Initial assessment | Within 10 business days |
| Fix or mitigation plan | Based on severity and complexity; communicated to the reporter |
| Disclosure coordination | Agreed with the reporter after a fix is available |

These targets are goals, not contractual commitments. A formal disclosure timeline will be published before the first production release.

## Out of Scope

- Vulnerabilities in third-party services not controlled by the project.
- Reports requiring access to systems the reporter does not own.
- Social engineering of contributors.
- Denial-of-service tests against infrastructure without prior authorization.
- Findings that only restate documented, accepted residual risks without a new attack path.

## Secret Management Rules

These rules are mandatory for every contributor.

1. Never commit credentials, API keys, tokens, passwords, private keys, or connection strings.
2. Use local environment variables or ignored local configuration files.
3. Use managed identity or an approved secrets manager in deployed environments.
4. Never place secrets in README files, screenshots, logs, test fixtures, or example payloads.
5. Use fictional sample data only.
6. Rotate any credential accidentally exposed.
7. Removing a secret in a later commit does not remove it from Git history.
8. Review staged files before committing.
9. Never use production credentials in development or testing.
10. Use least-privilege credentials.

### If a secret is exposed

1. Revoke or rotate the credential immediately. Assume it is compromised.
2. Determine the exposure window and what the credential could access.
3. Remove the secret from the working tree and history using an approved procedure.
4. Review audit logs for misuse.
5. Record the incident and the remediation.
6. Update tests or checks that would have caught the exposure.

History rewriting is destructive and requires the repository owner's authorization.

## Repository Protections

The following protections are configured or documented:

- `.gitignore` blocks environment files, key material, credential files, and infrastructure state.
- `.gitattributes` enforces LF line endings and marks binary files.
- `.env.example` is the only environment template and contains no values.
- Secret scanning is a required future CI check. No scanner is installed in this initialization phase.
- Branch protection, required reviews, and signed commits are `Planned` once the repository is hosted.

## Security Principles

- Least privilege.
- Defense in depth.
- Zero-trust assumptions.
- Secure by default.
- Data minimization.
- Secrets management.
- Auditability.

The design-level controls are specified in [docs/architecture/security-architecture.md](docs/architecture/security-architecture.md). Threats and mitigations are in [docs/security/threat-model.md](docs/security/threat-model.md).

## No Warranty

The documentation describes intended controls. It does not certify that any control is implemented or effective. Security claims require verification through [security testing](docs/security/security-testing.md).

## Related Documents

- [Contributing guide](CONTRIBUTING.md)
- [Threat model](docs/security/threat-model.md)
- [Data protection](docs/security/data-protection.md)
- [Security testing](docs/security/security-testing.md)
