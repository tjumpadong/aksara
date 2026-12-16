# Coding Standards

## Purpose

This document defines the engineering standards for Aksara code. It records the selected Python toolchain and the rules that apply to implementation. Areas without a final design, such as the SQL schema, remain marked provisional.

## Selected Toolchain

| Concern | Tool | Command |
|---|---|---|
| Runtime | Python 3.12 | `.python-version` |
| Dependencies | uv | `uv sync --frozen` |
| Formatting | Ruff formatter | `uv run ruff format .` |
| Linting | Ruff | `uv run ruff check .` |
| Type checking | mypy (strict) | `uv run mypy` |
| Testing | pytest | `uv run pytest` |

`pyproject.toml` holds the configuration; `uv.lock` is committed. CI runs the same commands.

## General Principles

1. **Clarity over cleverness.** Code is read more often than written. Prefer explicit names and straightforward control flow.
2. **Small, composable units.** Functions and modules have one reason to change.
3. **Explicit contracts.** Public functions and service boundaries have typed inputs, typed outputs, and documented errors.
4. **Fail visibly.** Do not swallow errors or return misleading defaults. A failure must be observable.
5. **Secure defaults.** Deny by default, validate input at boundaries, and never log sensitive content.
6. **No dead code.** Remove unused paths rather than hiding them behind flags.
7. **No secrets.** Credentials, tokens, and connection strings never appear in source, tests, or fixtures.
8. **Document the why.** Comments explain non-obvious constraints and trade-offs, not what the code plainly does.

## Naming

- Use domain terms consistently: `document`, `version`, `chunk`, `evidence`, `citation`, `principal`, `scope`.
- Avoid ambiguous names such as `data`, `item`, `manager`, `helper` when a domain term exists.
- Boolean names read as predicates: `is_authorized`, `has_evidence`.
- Acronyms follow the language's convention and are not mixed within a module.

## Types and Validation

- Validate untrusted input at the boundary: API payloads, uploaded files, provider responses, and configuration.
- Represent domain states with explicit types or enums, not stringly typed values scattered across modules.
- Avoid optional values where a missing value is a programming error; fail fast at construction.
- Keep external provider models behind internal contracts. Do not leak vendor types into domain logic.
- Treat retrieved document content as untrusted data in every type and function signature that handles it.

## Error Handling

- Use typed, domain-specific errors with stable codes.
- Separate expected outcomes (validation failure, abstention, no evidence) from unexpected failures.
- Never catch an error only to log and continue unless the operation is explicitly best-effort.
- Include a correlation ID in errors returned to clients; exclude stack traces and internal details.
- Retries are bounded, jittered, and limited to transient failures.
- Authorization failures fail closed and never fall back to a broader scope.
- A citation validation failure is a security-relevant outcome, not a formatting warning.

## Logging and Telemetry

- Use structured logging with a stable schema.
- Never log document content, query text, prompts, completions, tokens, or personal data.
- Log identifiers, outcomes, durations, and error codes.
- Include the correlation ID on every log line in a request path.
- Use metrics for counts and latency; do not parse logs to compute them.
- Instrument stages with spans that match the trace model in [observability and cost](../design/observability-and-cost.md).

## Security

- Apply least privilege to every service identity and credential.
- Parameterize queries; never construct authorization filters by string concatenation.
- Treat file uploads as hostile: validate type, size, encoding, and structure.
- Do not deserialize untrusted data with unsafe formats.
- Do not disable certificate validation, CORS restrictions, or authorization checks for local convenience.
- Keep dependencies pinned and reviewed.
- Follow the secret rules in [SECURITY.md](../../SECURITY.md).

## Testing

- Every behavioral change has a test that can fail for the right reason.
- Unit tests cover pure logic and policy evaluation.
- Integration tests cover component boundaries with realistic fixtures.
- End-to-end tests cover the query and ingestion paths with synthetic identities.
- Security tests cover authorization, injection, and redaction.
- Evaluation changes require a benchmark run, not only unit tests.
- Tests use synthetic Thai and English content; no production data.
- Flaky tests are fixed or removed; they are not retried into silence.

### Test quality rules

- A test asserts behavior, not implementation details that are free to change.
- A test does not merely restate a constant or mirror the implementation.
- Failure messages identify the expected and actual outcome.
- Fixtures are minimal and named for the scenario they represent.
- A regression test names the defect it prevents.

## Documentation

- Public functions and service interfaces have doc comments describing purpose, inputs, outputs, and errors.
- Architecture or behavior changes update the relevant document in `docs/` in the same pull request.
- Status labels change with the delivering change.
- Decision records are added for material choices.

## Language-Specific Conventions

### Python

The backend is Python 3.12, managed with uv.

- Declare dependencies in `pyproject.toml` and commit `uv.lock`; install with `uv sync`.
- Use type hints on public functions and Pydantic models or dataclasses for domain objects.
- mypy runs in strict mode. Do not add blanket `# type: ignore` comments; fix the type or narrow it.
- Ruff owns formatting and linting. Do not debate style in review.
- Prefer explicit exception classes over broad `except Exception`.
- Use async I/O for network-bound paths; FastAPI handlers and provider clients are async where the client supports it.
- Keep Azure SDK types behind adapters. Domain modules do not import vendor clients.
- Tests use pytest and live under `tests/`. A test that needs a model provider must use a deterministic fake or be skipped explicitly.

### SQL and queries (provisional)

- Use parameterized statements.
- Authorization predicates are generated by a reviewed policy component, not ad hoc.
- Query plans for retrieval and metadata access are reviewed for index usage.
- Migrations are versioned and reversible for at least one release.

## Review Standards

A reviewer checks:

- Behavior matches the requirement and design.
- Authorization, citation validation, and logging rules are respected.
- Tests cover success, failure, and security-relevant paths.
- No secrets, production data, or debug artifacts are included.
- Documentation and status labels are accurate.
- The change is as small as the goal allows.
- New dependencies are justified and reviewed.

## Related Documents

- [Git workflow](git-workflow.md)
- [Local development](local-development.md)
- [Contributing](../../CONTRIBUTING.md)
- [Security testing](../security/security-testing.md)
