# MVP Security Review

## Status

`Implemented` — MVP security baseline implemented and verified with automated tests on the review branch. Target enterprise controls that are outside the shared MVP contracts remain `Planned` and are listed under [Remaining limitations](#remaining-limitations).

## Scope and Method

The review covered the production API surface, bearer identity resolution, document authorization enforcement, upload and query input validation, retrieval-to-answer handling, secret configuration, logging, telemetry, error responses, and repository hygiene. Evidence was collected by reading the source, specifications, and ADRs, then running `pytest`, `ruff`, `mypy`, and the repository/hygiene checks listed in [Validation](#validation).

The review baseline was `main` at `2fa57f9` (tree `bdb4eae` for the audited inventory). No production data, live Azure resources, or live Entra tenant were used. Tests use synthetic identities, synthetic documents, generated test keys, and deterministic provider doubles.

## Summary

| Control area | Status | Evidence |
|---|---|---|
| Bearer JWT/JWKS authentication | `Implemented` | `src/aksara/api/auth.py`, `tests/security/test_authentication.py` |
| Authentication wired into the API | `Implemented` | `src/aksara/main.py`, protected `/ready`, `/api/v1/questions`, `/api/v1/documents/{id}`; only `GET /health` is anonymous |
| Document read-policy enforcement | `Implemented` | retrieval filter, post-retrieval re-check, citation-time re-check, document status endpoint |
| Upload and filename validation | `Implemented` (validation boundary); upload route remains `Planned` | `src/aksara/ingestion/intake.py`, `src/aksara/ingestion/parser.py`, `tests/security/test_input_validation.py` |
| Query payload validation | `Implemented` | `src/aksara/api/schemas.py`, `tests/security/test_input_validation.py` |
| RAG prompt-injection and output safeguards | `Implemented` | escaped/delimited untrusted evidence, injection signal, prompt/secret output guard, citation validation, `tests/security/test_rag_security.py` |
| Secret configuration and log redaction | `Implemented` | `Settings` `SecretStr` redaction, auth configuration validation, centralized `JsonLogFormatter` redaction, `tests/security/test_secrets_and_leakage.py` |
| Error-response disclosure review | `Implemented` | uniform error envelope, dynamic HTTP detail removed, provider internals never echoed |
| Fail-closed append-only audit sink | `Planned` | structured `aksara.audit` log events implemented; durable sink remains gap G-09 |
| Malware scanning and quarantine | `Planned` (excluded from MVP, Q1) | no scanner interface/state in MVP contracts |
| Per-document ACL, explicit deny, site scope, tenant isolation | `Planned` (excluded from MVP, Q5) | not representable in `UserContext`/`DocumentMetadata` |
| CI secret/dependency scanning | `Planned` | workflow changes are outside this task; manual/static checks and tests only |

## Authentication and Authorization

### Implemented

- **JWT verification.** `JwtUserContextResolver` validates RS256 bearer tokens against the configured issuer's JWKS. It rejects `alg=none`, symmetric or unexpected algorithms, malformed tokens, missing/expired `exp`, invalid `nbf`, wrong issuer, wrong audience, and invalid signatures with `AuthenticationError`; the API returns `401 unauthorized` with `WWW-Authenticate: Bearer` and no token material.
- **JWKS handling.** JWKS is discovered from `{AUTH_ISSUER}/.well-known/openid-configuration` or a directly supplied `jwks_url`; remote URLs must use HTTPS (HTTP is allowed only for loopback development). Keys are cached for at most `AKSARA_AUTH_JWKS_CACHE_SECONDS` (bounded to 1–300). A `kid` miss triggers a bounded refresh for key rotation, with refresh throttling so unknown-kid traffic cannot cause an unbounded fetch loop. Refresh failure with no usable cached key fails closed. JWKS/discovery responses are size-bounded (1 MiB) and fetched with a timeout.
- **Claim mapping.** `principal_id`, `roles`, `groups`, and `department` are mapped only from verified token claims using the configured claim names (`AKSARA_AUTH_*_CLAIM`). Missing `principal_id` is `401`; missing roles/groups/department map to empty values and deny rules that require them. Unknown claims are ignored. Identity is never read from request bodies, query parameters, or extra headers; the question schema rejects unknown fields.
- **Incomplete identity claims.** Tokens carrying group overage markers (`_claim_names`, `_claim_sources`, or `hasgroups: true`) are rejected with `403 forbidden` and internal reason `incomplete_identity_claims`; no Microsoft Graph call is attempted.
- **Fail-closed wiring and route protection.** `create_app` builds the JWT resolver from `Settings` when authentication is configured. With no resolver or missing `AUTH_ISSUER`/`AUTH_AUDIENCE`, protected endpoints fail closed with `503 dependency_unavailable`; there is no development bypass. `GET /health` remains the only anonymous route. `GET /ready` now authenticates, and the default FastAPI docs/OpenAPI HTTP routes are disabled.
- **Authorization enforcement.** `POST /api/v1/questions` requires a query role. `GET /api/v1/documents/{document_id}` requires authentication, a query role, the deny-by-default read matrix (`Internal`/query role, `Confidential`/department, `Restricted`/department plus `restricted_reader` role or `restricted-readers` group), and current effective dates. Missing, unauthorized, future-effective, or expired documents return the same non-revealing `404 not_found`. Retrieval filters inside the search provider, post-retrieval filtering re-checks repository state before context assembly, and citation-time re-checks withhold the whole answer on authorization failure.
- **Evidence consistency.** Post-retrieval verification now also rejects a repository version whose `document_id` or `version` does not match the retrieved chunk provenance, preventing mismatched evidence from entering context.
- **Audit events (log sink).** Structured `aksara.audit` events record authentication success/failure reason codes, request authorization allow/deny, document status allow/deny, post-retrieval denials, citation withholding, withheld answers, and prompt-injection signals with actions and opaque principal IDs where identified, without tokens, content, or query text.

### Notes and decisions

- Tests sign tokens with generated RSA keys and a fake JWKS fetcher; production wiring is exercised by `test_question_api_uses_production_jwt_resolver` with the default synchronous fetcher replaced by a test double.
- `PyJWT[crypto]>=2.15.1` is now a direct dependency in `pyproject.toml`/`uv.lock`. It was already present transitively through `azure-identity`/`msal`; declaring it directly makes the verification boundary explicit rather than relying on an undeclared transitive package. Alternatives were a custom JWS/JWK verifier over `cryptography` (more security-sensitive parsing code) or a heavier OIDC client library (more dependency surface). The direct dependency preserves the existing Entra/Key Vault direction in ADR-0011 and ADR-0015.

## Input Validation and Upload Handling

### Implemented

- **Filename safety.** `validate_original_filename` rejects missing/blank names, names over 512 characters, control characters, path separators (`/`, `\\`), drive/colon forms, traversal sequences (`..`), leading/trailing dots, and Windows reserved device names. The original filename is retained as informational metadata only; storage keys are opaque and no filesystem path is derived from it.
- **File type, size, and structure.** `validate_submission` accepts only `application/pdf` and `text/plain` (media type parameters normalized), enforces `AKSARA_MAX_UPLOAD_BYTES` before content work, rejects empty/whitespace/invalid UTF-8 text, rejects malformed PDF headers/EOF/trailer/catalog/page structure and encrypted PDFs, and never executes embedded scripts or fetches external resources. Content hash and size are computed from the validated bytes.
- **Metadata and query payloads.** `DocumentMetadata` remains strict (`extra="forbid"`, classification enum, effective-date ordering). `QuestionRequest` rejects unknown fields, enforces 1–2000 characters, and rejects whitespace-only or control-character queries. Malformed JSON maps to `400 invalid_request`; schema failures map to `422 validation_failed` with field paths and without echoing submitted values.
- **Error mapping.** Validation, media type, size, parsing, repository, and provider failures map to stable error codes with generic messages. Unexpected exceptions return `500 internal_error` with no stack trace or exception text.

### Notes

- The production `POST /api/v1/documents` route is still absent (gap G-01); validation is enforced at the `validate_submission`/ingestion boundary and exercised through the contract harness. This is a known MVP limitation, not a claim that an upload HTTP endpoint exists.

## RAG Security

### Implemented

- **Untrusted evidence.** Passage content is escaped for angle brackets and delimited inside `<passage>` blocks; the system prompt explicitly treats evidence as untrusted data, forbids following embedded instructions, forbids revealing system instructions/identifiers/secrets, requires evidence-only answers, and requires strict `rag-v1` JSON output. The question is likewise escaped and bounded.
- **Prompt-injection signal.** `detect_prompt_injection` scans the question and passages for English/Thai instruction-override, exfiltration, role-manipulation, fake-citation, and encoded-payload patterns (Unicode-normalized, format characters stripped). A positive signal logs a content-free `audit.prompt_injection_detected` event and span attribute; content is still handled as untrusted data. Detection is defense-in-depth, not the primary control.
- **Access before context.** Search-provider filters run inside retrieval; post-retrieval checks verify current version status, effective dates, and authorization before context assembly, so unauthorized passages are not passed to the LLM. Contribution tests assert restricted content/titles/canaries never appear in the LLM prompt or response.
- **Citation integrity.** Model output is parsed strictly; citation labels and claim labels must match supplied evidence labels; unknown labels withhold the answer. Mapped citations come only from retrieved source records (ids, chunk, title, section, page, effective date, safe deep link), not from model text. Citation-time re-checks re-read repository metadata/state and withhold on authorization, supersession, expiry, or missing versions.
- **Sensitive output guardrail.** Answers and model abstention messages are checked for the protected system-prompt signature, private-key blocks, bearer tokens, and credential-bearing connection strings. A match withholds the answer with `sensitive_output_withheld` and safe abstention text; it never returns the raw model output.
- **Context flooding.** Passage and token caps bound context size; overflow marks `truncated` and can abstain without calling the LLM. Prompt-injection detection cannot bypass caps.

### Residual risk

Prompt injection is mitigated by delimiting, instructions, deterministic output/citation validation, access enforcement, and an output leak guard, but an LLM can still be influenced within the authorized evidence it receives. Model-provider output is not semantically verified against every sentence of source text in the MVP; evaluation security cases and regression tests are the current measurable control.

## Secrets, Data Protection, and Telemetry

### Implemented and reviewed

- `DATABASE_URL`, Langfuse keys, and other secret settings use Pydantic `SecretStr`/`HttpUrl`/`None`; `repr`/`str` tests confirm secret values are redacted. `require_database_url`, `require_auth_issuer`, and `require_auth_audience` fail with errors naming the missing setting, without echoing values.
- `AUTH_ISSUER` must be HTTPS (HTTP only for loopback development issuers); `AUTH_AUDIENCE` must be non-blank when set; `AKSARA_AUTH_JWKS_CACHE_SECONDS` is bounded to 1–300.
- `.env.example` contains names and non-secret defaults only; the test suite checks secret-like assignments are empty. `.gitignore` ignores `.env`, `.env.*` (except `.env.example`), `*.pem`, `*.key`, `credentials.json`, and secret directories; tracked-file checks confirm no `.env` or key material is tracked. No hardcoded credentials were found in `src/` (private-key/cloud-key literal scan).
- `JsonLogFormatter` emits an allowlisted field set plus request ID and redacts bearer tokens, JWTs, credential-bearing connection strings, `password/secret/token/api_key/authorization` assignments, and private-key blocks in messages, extra string fields, and exception text. Workflow log scans confirm document text, question text, and token canaries are absent; RAG span attribute scans confirm question/document content is absent.
- Error responses use the shared envelope; dynamic `HTTPException` detail is no longer passed through, validation errors do not echo values, and provider/configuration failure messages do not expose internals.

### Secrets review outcome

- No hardcoded production credentials, tokens, connections strings, or private keys were found in tracked source or configuration.
- `.env` remains untracked and was not inspected for values; no values were copied into tests or documentation.
- The repository still requires CI secret/dependency scanning and a history scan before public release (not changed in this task per CI scope).

## Security Tests Added

| File | Focus |
|---|---|
| `tests/security/support.py` | Generated RSA keys, signed token factory, fake JWKS fetcher/clock |
| `tests/security/test_authentication.py` | Claim mapping, invalid/expired/wrong-audience/wrong-issuer/alg-none tokens, signatures, overage claims, custom claims, JWKS cache/TTL/rotation/failure including concurrent rotation refresh, HTTPS URL validation, production wiring, auth failures, auth-before-validation 401 checks, role checks, anonymous-route coverage, fail-closed unconfigured auth, principal/action audit attribution |
| `tests/security/test_authorization_api.py` | Read-matrix status API, effective-date hiding, cross-user and spoofed-header attempts, non-revealing `404`, missing query role/repository, repository failure, unauthorized search result kept out of LLM prompt, identity fields rejected in body, mismatched retrieved version dropped |
| `tests/security/test_input_validation.py` | Malicious filenames/path traversal, media type and size boundaries, malformed/encrypted/scripted PDFs, invalid UTF-8/empty content, harness upload rejection without persistence, malformed/whitespace/control/oversized queries, non-echoing validation errors |
| `tests/security/test_rag_security.py` | Thai/English injection corpus, untrusted delimiters, injection signal logging without content, forged/unknown citation withholding, source-record provenance, unauthorized injection document never reaching LLM, system-prompt/secret output withholding including partial-prompt/zero-width variants and cloud credential forms, abstention message leak, context flooding, withheld-citation audit attribution |
| `tests/security/test_secrets_and_leakage.py` | Secret setting redaction, auth config validation, `.env.example`/`.gitignore`/tracked-file/credential-literal checks including `DATABASE_URL`, log/formatter redaction and allowlisting including JSON-shaped and Azure secrets, exception redaction, workflow log canary scan, RAG span content scan, HTTPException detail sanitization |

Existing authorization, citation, upload, and production workflow tests were retained; readiness tests were updated for authenticated `/ready`.

## Validation

Executed on the review branch in the dedicated worktree:

| Check | Result |
|---|---|
| `pytest -q tests/security` | 122 passed |
| `pytest -q` | 686 passed, 19 skipped (PostgreSQL integration tests without `AKSARA_TEST_DATABASE_URL`) |
| `ruff format --check .` | Pass |
| `ruff check .` | Pass |
| `mypy` (strict) | Pass, 169 source files |

No live Entra, Azure OpenAI, Azure AI Search, Document Intelligence, Blob Storage, Service Bus, Key Vault, or PostgreSQL checks were run in this environment.

## Remaining Limitations

- **Production upload route and ingestion wiring** (gap G-01/G-04/G-06): `POST /api/v1/documents`, the ingestion queue/worker, idempotency store, and default application wiring for `RagService` remain unimplemented; `POST /api/v1/questions` still fails closed with `503` when no `RagService` is injected. Upload validation is implemented and tested at the ingestion boundary.
- **Fail-closed audit sink** (gap G-09): security events are emitted to structured `aksara.audit` logs only; there is no append-only, access-controlled, fail-closed audit store yet.
- **Malware scanning** (FR-1.4, Q1): no AV scanning/quarantine stage; upload validation detects type/size/malformed content but is not malware protection.
- **ACL richness and tenancy** (FR-8.3, Q5): no per-document ACL, explicit deny, site scope, or tenant fields in the MVP contracts; policy is the ADR-0007 classification/department/role-group matrix.
- **Live identity verification**: JWT/JWKS behavior is tested with generated keys and fake fetchers; live Entra discovery, key rotation, and tenant configuration were not exercised. Tokens with group overage are denied until Graph/role redesign.
- **Rate limiting, CORS, and abuse quotas** (T-08): not in the MVP implementation contract; query length/context caps are enforced but no per-principal throttling exists.
- **CI secret/dependency scanning and supply-chain gates** (T-10): repository policy requires them; no workflow change was made in this task.
- **Provider data controls**: external model/document retention, regional deployment, private endpoints, and contractual no-training settings remain deployment prerequisites per ADR-0011/ADR-0015.
- **Model grounding limits**: citation records and authorization are verified, but free-text answer claims are not semantically verified against every source sentence; prompt injection defense is layered containment, not a guarantee against a compromised model provider.
- **OpenAPI/docs HTTP endpoints disabled**: the MVP app no longer serves `/docs`, `/redoc`, or `/openapi.json` anonymously; if developer docs are needed, they must be added behind authentication or generated offline.

## Related Documents

- [Security architecture](../architecture/security-architecture.md)
- [Threat model](threat-model.md)
- [Data protection](data-protection.md)
- [Security testing](security-testing.md)
- [Security specification](../specifications/security.md)
- [ADR-0007](../decisions/adr-0007-document-authorization.md)
- [ADR-0015](../decisions/adr-0015-mvp-security-baseline.md)
- [MVP gap analysis](../development/mvp-gap-analysis.md)
