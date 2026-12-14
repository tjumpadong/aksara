# Scripts

## Purpose

This directory will hold repository automation: validation, local setup helpers, corpus generation, benchmark orchestration, and operational utilities. It is empty because no toolchain or runtime has been selected.

## Current State

- No scripts exist.
- No dependencies are installed.
- Documentation validation is performed manually during initialization.

## Planned Scripts

| Script | Purpose | Status |
|---|---|---|
| Link checker | Verify relative Markdown links resolve | Planned |
| Structure checker | Verify required documentation files exist | Planned |
| Secret scan wrapper | Run the approved scanner and fail on findings | Planned |
| Mermaid validator | Parse Mermaid blocks for syntax errors | Planned |
| Corpus generator | Produce the synthetic benchmark corpus deterministically | Planned |
| Benchmark runner | Execute evaluation runs and store results | Planned |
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

Script language, shebang conventions, and linting are `TBD`. The choice should favor the repository's primary language or a portable shell with strict error handling.

## Status

All scripts are `Planned`. No code has been added during repository initialization.
