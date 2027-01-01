# Scripts

## Purpose

This directory holds repository automation: validation, local setup helpers, corpus generation, benchmark orchestration, and operational utilities. Python 3.12 with uv is the selected repository toolchain (ADR-0011, coding standards). The container entrypoint is the first committed script; the remaining automation scripts are `Planned`.

## Current State

- `docker-entrypoint.sh` is the container entrypoint. It optionally applies PostgreSQL migrations when `AKSARA_RUN_MIGRATIONS=true` and then executes the container command.
- The performance benchmark runner is implemented as the package CLI `python -m aksara.benchmark` (`src/aksara/benchmark/`); see [benchmarks/README.md](../benchmarks/README.md).
- The application and infrastructure baseline, shared contracts, and test foundation exist.
- Documentation validation is currently performed manually; link and diagram checks are `Planned`.

## Planned Scripts

| Script | Purpose | Status |
|---|---|---|
| Docker entrypoint | Apply pending migrations when enabled, then exec the container command | Implemented (`scripts/docker-entrypoint.sh`, see [Docker](../docs/development/docker.md)) |
| Link checker | Verify relative Markdown links resolve | Planned |
| Structure checker | Verify required documentation files exist | Planned |
| Secret scan wrapper | Run the approved scanner and fail on findings | Planned |
| Mermaid validator | Parse Mermaid blocks for syntax errors | Planned |
| Corpus generator | Produce the synthetic benchmark corpus deterministically | Planned |
| Benchmark runner | Execute performance runs and store results | Implemented (`python -m aksara.benchmark`, see [benchmarks](../benchmarks/README.md)) |
| Index rebuild | Rebuild an index version with progress reporting | Planned |
| Deletion verifier | Confirm no residual content after a purge | Planned |

## Rules for Scripts

1. Never embed credentials, tokens, endpoints, or personal data.
2. Read configuration from the environment or documented arguments.
3. Default destructive operations to dry-run; require an explicit flag to execute.
4. Be idempotent where the operation allows it.
5. Print a clear usage message and exit non-zero on failure.
6. Validate inputs and fail with an actionable error.
7. Do not silently install dependencies at runtime.
8. Document each script in this file when it is added.

## Language and Tooling

Repository scripts use the selected Python 3.12 toolchain and uv where practical (ADR-0011, [coding standards](../docs/development/coding-standards.md)); a portable shell may be used for minimal wrappers with strict error handling. Script conventions and linting remain `Planned` until the first scripts are added.

## Status

The container entrypoint is `Implemented`. All other automation scripts are `Planned`.
