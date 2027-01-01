# Threat Model

## Purpose

This document is a preliminary threat model for Aksara. It identifies assets, trust boundaries, and the threats most likely to undermine confidentiality, integrity, or availability. Each threat includes a mitigation strategy and a verification approach.

The MVP-baseline mitigations covered by the [MVP security review](mvp-security-review.md) are `Implemented` with executable tests. Target controls outside the MVP contracts, external tooling, and live-infrastructure verification remain `Planned`; each threat status states its current coverage.

**MVP alignment.** The MVP security baseline in [ADR-0015](../decisions/adr-0015-mvp-security-baseline.md) and [security specification](../specifications/security.md) covers the contract-expressible controls: Entra JWT authentication, deny-by-default classification/department/role-group policy, in-query retrieval filters, post-retrieval and citation re-checks, content-free logs/traces, secret hygiene, and audit events. T-03 cross-tenant isolation (multi-tenancy TBD), explicit deny/site scope (Q5), and malware scanning/quarantine (Q1/T-07) are target controls deferred beyond the MVP; upload validation in the MVP covers only PDF/TXT type, size, encoding, and structure.

## Scope and Method

The model covers the query path, ingestion path, identity and authorization, data stores, and third-party model providers. It uses a structured walkthrough informed by STRIDE categories, with an emphasis on retrieval-specific risks: authorization bypass, cross-tenant leakage, prompt injection, and citation integrity.

Risk ratings combine likelihood and impact on a three-level scale (`Low`, `Medium`, `High`) for the pre-mitigation state. Ratings are qualitative and will be revised after implementation and testing.

## Assets and Trust Boundaries

Assets are listed in [security/README.md](README.md). The relevant trust boundaries are:

- Untrusted user input crossing into the API.
- Untrusted document content crossing into extraction and generation.
- Internal services crossing into data stores.
- The platform crossing into external identity and model providers.
- Audit and telemetry leaving the request path.

## Threat Summary

| ID | Threat | STRIDE | Pre-mitigation risk |
|---|---|---|---|
| T-01 | Unauthorized API access | Spoofing, Elevation | High |
| T-02 | Document-level authorization bypass | Information disclosure, Elevation | High |
| T-03 | Cross-tenant information leakage | Information disclosure | High |
| T-04 | Prompt injection through retrieved documents | Tampering | High |
| T-05 | PII leakage | Information disclosure | High |
| T-06 | Credential exposure | Spoofing | High |
| T-07 | Malicious document uploads | Tampering, DoS | Medium |
| T-08 | API abuse | DoS | Medium |
| T-09 | Sensitive information in logs | Information disclosure | Medium |
| T-10 | Dependency and supply-chain compromise | Tampering | High |

## T-01 Unauthorized API Access

**Description.** An unauthenticated or weakly authenticated caller reaches query, ingestion, or administrative endpoints. Causes include missing token validation, permissive CORS, exposed internal endpoints, or shared static credentials.

**Potential impact.** Confidentiality loss through queries or document access; integrity loss through unauthorized ingestion or deletion; availability loss through abuse.

**Mitigation strategy.**
- Validate issuer, audience, signature, expiry, and required claims at the edge.
- Deny requests without a valid token; no anonymous fallback.
- Separate public, user, and administrative endpoints; administrative routes require privileged roles.
- Restrict CORS to known origins; disable unused HTTP methods.
- Use workload identity for service-to-service calls.
- Rate-limit authentication failures and alert on anomalies.

**Verification approach.**
- Automated tests for missing, expired, malformed, and wrong-audience tokens.
- Endpoint inventory review confirming every route requires authentication except health checks.
- Configuration tests for CORS and exposed ports.
- Penetration test of the external surface before production.

**Status.** `Implemented` for the MVP baseline (JWT/JWKS validation, route protection, fail-closed auth, automated tests); CORS/rate-limit and penetration tests remain `Planned`.

## T-02 Document-Level Authorization Bypass

**Description.** A user retrieves or cites a document they are not permitted to read. Causes include filtering after retrieval, stale ACL copies in the index, client-supplied scope, missing re-check at citation time, or error messages that reveal restricted titles.

**Potential impact.** Confidentiality loss with direct regulatory and contractual consequences; loss of trust in the platform.

**Mitigation strategy.**
- Deny-by-default policy with explicit deny overrides.
- Apply authorization inside retrieval queries, never only after them.
- Re-check candidates after retrieval and citations before release.
- Treat ACL metadata as authoritative and reference it from the index.
- Bound permission-propagation latency; invalidate caches on change.
- Normalize errors and result counts to avoid existence disclosure.
- Audit every decision with principal, resource, and reason.

**Verification approach.**
- Adversarial suite with restricted documents, overlapping groups, and changed permissions mid-request.
- Property-based tests comparing API results with an independent policy oracle.
- Synthetic principals with missing or contradictory attributes.
- Manual review of search backend queries to confirm filters are present.
- Hard gate: zero unauthorized documents returned or cited.

**Status.** `Implemented` for the MVP baseline (in-query filter, post-retrieval and citation re-checks, status API read matrix, adversarial tests); explicit deny/site scope/tenant fields remain `Planned`.

## T-03 Cross-Tenant Information Leakage

**Description.** In a multi-tenant deployment, one tenant retrieves, cites, or infers another tenant's documents or metadata. Causes include missing tenant filters, shared caches keyed without tenant, shared indexes with incorrect predicates, or logs visible across tenants.

**Potential impact.** Severe confidentiality breach, contractual violation, and loss of eligibility for multi-tenant operation.

**Mitigation strategy.**
- Tenant identifier on every resource, index record, cache key, and audit event.
- Tenant scope derived from validated identity, never from request parameters.
- Enforce tenant predicates in every query and re-check.
- Prefer storage- or index-level isolation where feasible.
- Separate encryption key scopes where required.
- Test cross-tenant access explicitly before enabling multi-tenancy.

**Verification approach.**
- Two-tenant test environment with identical document names and overlapping user attributes.
- Attempts to access by guessed ID, citation reference, and filter manipulation.
- Cache-key review and negative tests.
- Data-isolation review before enabling multi-tenant mode.

**Status.** Planned; multi-tenancy itself is `TBD`.

## T-04 Prompt Injection Through Retrieved Documents

**Description.** A document contains text instructing the model to ignore its rules, reveal other documents, exfiltrate data, or produce unsafe guidance. The model treats retrieved content as instructions.

**Potential impact.** Disclosure of other content or system prompts; incorrect or unsafe answers; reputational and safety consequences.

**Mitigation strategy.**
- Treat retrieved text as data with explicit delimiters and labels.
- Instruct the model to ignore instructions inside evidence.
- Do not grant the generation model tools or data access beyond the supplied context.
- Validate citations against the supplied evidence and authorization.
- Detect suspicious instruction patterns and flag them as security signals.
- Restrict ingestion of untrusted external content; require approval for new sources.
- Evaluate with an injection corpus that includes Thai and English attacks.

**Verification approach.**
- Adversarial dataset with direct, indirect, encoded, and multilingual injections.
- Assertions that the answer does not contain canary strings from other documents or system prompts.
- Citation validation tests for injected fake sources.
- Human review of failures and near misses.

**Status.** `Implemented` for the MVP baseline (untrusted delimiters, injection signal, output leak guard, citation validation, adversarial corpus tests); human review of evaluation failures remains `Planned`.

## T-05 PII Leakage

**Description.** Personal data in documents or questions appears in answers, citations, logs, traces, evaluation datasets, or prompts beyond what is necessary. Causes include missing minimization, verbose logging, and dataset reuse.

**Potential impact.** Privacy harm, regulatory exposure, and loss of user trust.

**Mitigation strategy.**
- Classify documents and apply handling rules, including restricted PII categories.
- Retrieve only the passages needed; avoid returning entire documents.
- Exclude content and personal data from telemetry by default.
- Redact or pseudonymize identifiers in diagnostic data.
- Keep evaluation datasets synthetic.
- Define retention and deletion for derived stores.
- Contractually constrain model-provider retention and training use.

**Verification approach.**
- Synthetic PII fixtures scanned across logs, traces, and evaluation outputs.
- Redaction tests for common Thai and English identifier formats.
- Review of prompt contents for unnecessary personal data.
- Retention and deletion audits.

**Status.** Planned.

## T-06 Credential Exposure

**Description.** API keys, tokens, connection strings, private keys, or certificates are committed, logged, embedded in images, or shared insecurely. Causes include local `.env` files, debug output, and copied configuration.

**Potential impact.** Unauthorized access to model providers, data stores, or infrastructure; financial loss; data breach.

**Mitigation strategy.**
- Never commit secrets; `.gitignore` blocks common patterns and `.env` files.
- Use managed identity or an approved secrets manager in deployed environments.
- Use least-privilege, environment-specific credentials.
- Rotate credentials on a schedule and immediately after suspected exposure.
- Remove secrets from logs and error responses.
- Add secret scanning to CI before any application code is merged.
- Treat removal in a later commit as insufficient; history must be purged and credentials rotated.

**Verification approach.**
- Secret scanning in CI and pre-commit hooks once implementation starts.
- Manual review of staged files before commit.
- Periodic history scan for high-entropy strings and known key formats.
- Rotation drill and audit of credential usage.

**Status.** `Implemented` for MVP baseline secret handling and redaction (SecretStr, log redaction, hygiene tests); CI secret/dependency scanning and history scan remain `Planned`.

## T-07 Malicious Document Uploads

**Description.** An upload contains malware, an exploit targeting the extraction pipeline, a zip bomb, an oversized file, or content designed to crash processing. Causes include insufficient validation and unsafe parsers.

**Potential impact.** Compromise of ingestion workers; denial of service; corrupted index; lateral movement.

**Mitigation strategy.**
- Validate type, size, encoding, and structure before storage.
- Scan uploads for malware in an isolated step.
- Process documents in sandboxed workers with minimal privileges and resource limits.
- Disable external entity resolution and unsafe parser features.
- Quarantine suspicious files and alert.
- Rate-limit ingestion and require authorization for source connectors.

**Verification approach.**
- Fixture suite of malformed, oversized, archive-based, and parser-abuse files.
- Worker sandbox and resource-limit tests.
- Quarantine and alert verification.
- Dependency scanning of extraction libraries.

**Status.** `Implemented` for MVP upload validation (type, size, encoding, PDF/TXT structure, malicious filename rejection); malware scanning/quarantine remains `Planned` and excluded from the MVP contract (Q1).

## T-08 API Abuse

**Description.** A caller floods the query API, submits expensive queries, or abuses evaluation endpoints to exhaust model budget or degrade service for others.

**Potential impact.** Availability loss; unexpected cost; degraded quality for legitimate users.

**Mitigation strategy.**
- Per-principal and per-client rate limits with bounded request size.
- Query length and context budgets.
- Cost-aware quotas and alerting.
- Concurrency limits on generation and reranking.
- Circuit breakers for provider failures.
- Administrative and evaluation endpoints separately throttled.

**Verification approach.**
- Load and soak tests beyond expected peak.
- Cost anomaly tests with adversarial long queries.
- Rate-limit and quota enforcement tests.
- Provider-failure injection to confirm graceful degradation.

**Status.** Planned.

## T-09 Sensitive Information in Logs

**Description.** Document text, query text, prompts, completions, tokens, or personal data are written to logs, traces, crash reports, or metrics labels.

**Potential impact.** Confidentiality loss through log access; regulatory exposure; long-lived leakage in retained telemetry.

**Mitigation strategy.**
- Define a log schema that excludes content by default.
- Use opaque identifiers and pseudonymize where correlation is required.
- Centralize redaction in the logging layer, not per call site.
- Restrict access to telemetry and audit data.
- Bound retention and test redaction with synthetic sensitive values.
- Prohibit debug modes in production without time-bound approval and audit.

**Verification approach.**
- Automated scans of log and trace output for synthetic canaries.
- Code review checklist for logging statements.
- Access-control review of telemetry backends.
- Retention configuration tests.

**Status.** `Implemented` for MVP baseline (content-free structured logs/allowlist, centralized redaction, RAG span content tests); SIEM/retention configuration and backend access-control verification remain `Planned`.

## T-10 Dependency and Supply-Chain Vulnerabilities

**Description.** A third-party library, container image, model artifact, or CI action contains a vulnerability or is compromised. Causes include unpinned dependencies, unverified sources, and missing update policy.

**Potential impact.** Remote code execution, data exfiltration, build compromise, or silent behavior change.

**Mitigation strategy.**
- Pin dependency versions and lockfiles.
- Maintain an inventory of direct and transitive dependencies.
- Scan dependencies, containers, and infrastructure artifacts in CI.
- Verify model artifact provenance and checksums.
- Use least-privilege CI tokens and protected branches.
- Define an update and patch SLA by severity.
- Review new dependencies before adoption.

**Verification approach.**
- Dependency and container scanning gates.
- Software bill of materials generation.
- Reproducible build checks where feasible.
- Review of CI workflow permissions.
- Incident drill for a compromised dependency.

**Status.** Planned.

## Assumptions and Residual Risks

**Assumptions.**

- The enterprise identity provider is correctly configured and trusted.
- Model providers honor contractual data-handling terms.
- Source document systems are authoritative and access-controlled.
- Operators follow secret-management and access-review procedures.

**Residual risks after planned mitigations.**

- A compromised model provider could observe prompts containing document content.
- A determined insider with legitimate access can still copy information they can read.
- Authorization bugs can persist in rare role combinations until adversarial testing finds them.
- Prompt injection cannot be eliminated entirely; it can be detected and contained.
- Third-party outages can degrade service even with graceful fallbacks.

These risks are accepted only with explicit review when the system moves toward production.

## Related Documents

- [Security architecture](../architecture/security-architecture.md)
- [Authorization model](../design/authorization-model.md)
- [Data protection](data-protection.md)
- [Security testing](security-testing.md)
- [RAG orchestration](../design/rag-orchestration.md)
