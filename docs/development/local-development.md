# Local Development

## Purpose

This document describes the intended local development workflow for Aksara. Because no technology stack has been selected, the concrete commands are `TBD`. The workflow below defines what must be true once implementation begins.

## Current State

- No application code, dependency manifest, container definition, or local service exists.
- No dependencies are installed by this repository.
- The only runnable content is documentation and repository configuration.

## Prerequisites

The final prerequisites depend on the selected language and services. The following will be required in some form:

| Capability | Purpose | Status |
|---|---|---|
| Language runtime and package manager | Application and tooling | TBD |
| Container runtime | Local dependencies such as search and metadata stores | TBD |
| Git | Version control | Required |
| Access to a development identity provider or local stub | Authentication testing | TBD |
| Synthetic corpus | Ingestion and retrieval testing | Planned |

## Setup Outline

1. Clone the repository.
2. Copy `.env.example` to `.env` and leave values empty until a local stack is documented.
3. Install dependencies with the project's locked package manager command (`TBD`).
4. Start local dependencies with the documented command (`TBD`).
5. Load the synthetic corpus (`TBD`).
6. Run the documented test and lint commands (`TBD`).

No step may require a real credential or production endpoint. If a provider is needed for local work, use a sandbox account with least-privilege, non-production credentials stored outside the repository.

## Environment Variables

- `.env.example` lists provisional variable names.
- `.env` is ignored and must never be committed.
- Variable names will change as decisions are made; the example file is the source of truth for names.
- Secrets are injected by the local environment, never hard-coded.
- A missing required variable must fail at startup with a clear message.

## Local Services

The eventual local stack is expected to include:

- The query API.
- The ingestion worker.
- A metadata store.
- A search or vector index.
- A queue.
- A local identity stub or development tenant.

Whether these run as containers, embedded processes, or remote development services is `TBD`. The choice must keep setup reproducible and must not require cloud credentials for core development.

## Synthetic Data

- All local data is synthetic.
- Thai and English fixtures cover policy, procedure, safety, and maintenance document types.
- Restricted and injection fixtures are included for security testing.
- Fixtures never contain real names, employee records, or production excerpts.
- Corpus versions used for evaluation are recorded.

## Testing Locally

The intended commands are:

| Check | Command |
|---|---|
| Format | `TBD` |
| Lint | `TBD` |
| Type check | `TBD` |
| Unit tests | `TBD` |
| Integration tests | `TBD` |
| Security tests | `TBD` |
| Benchmark smoke run | `TBD` |

Tests that require a model provider must be skippable or runnable against a deterministic fake, so that contributors without provider access can still work.

## Debugging

- Use correlation IDs to trace a request across services.
- Debug logging must not print document content, query text, or tokens.
- If content capture is unavoidable, use a local-only flag, synthetic data, and delete the output afterward.
- Never point a local environment at production data stores.

## Common Problems

| Symptom | Likely cause | Resolution |
|---|---|---|
| Startup fails on missing configuration | `.env` not created or required value absent | Follow the startup error; do not hard-code a secret |
| Authentication fails locally | Identity stub not running or wrong issuer | Start the stub; verify issuer and audience |
| Search returns nothing | Index not loaded or wrong index version | Load the synthetic corpus; check index alias |
| Provider calls fail | Missing sandbox credential or quota | Use the fake provider or request sandbox access |
| Tests pass locally but fail in CI | Environment or version drift | Align with the locked toolchain and CI configuration |

## Related Documents

- [Coding standards](coding-standards.md)
- [Git workflow](git-workflow.md)
- [Contributing](../../CONTRIBUTING.md)
- [Security policy](../../SECURITY.md)
