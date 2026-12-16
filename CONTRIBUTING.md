# Contributing to Aksara

## Purpose

This guide explains how to contribute to Aksara, what standards apply, and how to keep the repository safe for public viewing. The documentation baseline is complete and implementation has started within the stack accepted in [ADR-0011](docs/decisions/adr-0011-azure-technology-stack.md).

## Before You Start

1. Read the [README](README.md) for project scope and status.
2. Read the [documentation index](docs/README.md) and the section relevant to your change.
3. Check [docs/decisions/README.md](docs/decisions/README.md) for decisions already made or still open.
4. For security issues, follow [SECURITY.md](SECURITY.md). Do not open a public issue.

## Mandatory Workflow

`main` is protected. Every change, including documentation and configuration, must go through a short-lived branch and a pull request targeting `main`. Human review is mandatory.

- Never commit or push directly to `main`.
- Never force-push `main` or a shared branch.
- Never approve or merge your own pull request.
- Never enable auto-merge for your own pull request.
- Do not treat passing checks as human approval.
- After opening a pull request, stop and wait for an authorized human reviewer.

These rules apply to human contributors and AI agents. The complete agent instruction set is in [AGENTS.md](AGENTS.md).

## What You Can Contribute Now

- Corrections and clarifications to requirements, architecture, design, security, evaluation, or operations documentation.
- Application changes within the accepted stack that are scoped to a roadmap phase.
- CI, container, and OpenTofu improvements that keep the baseline reproducible and secure.
- Additional threat scenarios, evaluation strata, or failure-mode analysis with a clear rationale.
- Synthetic example material that follows the rules in [examples/README.md](examples/README.md).

## What Is Out of Scope

- Replacing an accepted technology decision without a superseding ADR.
- Production credentials, real enterprise documents, customer data, or personal data.
- Cloud resources created or deployed from a pull request without an approved change.
- Technology selections presented as final without an ADR.
- Marketing claims or status inflation.

## Contribution Workflow

1. Open an issue or discussion for anything beyond a small correction.
2. Start from an up-to-date `main` and create a short-lived branch using the prefixes in [Git workflow](docs/development/git-workflow.md). Never work on `main`.
3. Make the change with the smallest scope that solves the problem.
4. Run the checks relevant to the change. For application changes: `uv run ruff format --check .`, `uv run ruff check .`, `uv run mypy`, and `uv run pytest`. For infrastructure changes: `tofu fmt -check -recursive infra` and `tofu -chdir=infra validate`. Verify documentation links and Mermaid syntax manually.
5. Open a pull request targeting `main` using the template.
6. Address review comments on the same branch and keep it current with `main`.
7. An authorized human reviewer merges the pull request after approval. Authors and agents must not merge their own pull requests.

## Documentation Standards

- Write in English; Thai examples are welcome where they clarify bilingual behavior.
- Begin each document with a short purpose section.
- Use meaningful heading levels, tables for structured information, and Mermaid for diagrams.
- Use relative links to related documents.
- Use the status labels `Planned`, `In Progress`, `Implemented`, `Deprecated`, and `TBD` consistently.
- Do not use emojis or marketing language.
- State targets as targets. Never present a proposed metric as a measured result.
- Update status labels in the same pull request as the change they describe.
- Mark procedures that need implementation-specific commands as `TBD`.

## Architecture and Design Changes

A material change requires an ADR before implementation. Examples:

- Selecting or replacing a database, search backend, queue, model provider, or cloud service.
- Changing the authorization model or an enforcement point.
- Changing chunking, embedding, fusion, reranking, or prompt strategy in a way that affects quality.
- Introducing multi-tenancy or a new external data flow.
- Changing evaluation gates, targets, or benchmark methodology.

Use the [ADR template](docs/decisions/adr-template.md). Accepted ADRs are not edited to change their decision; create a superseding ADR instead.

## Security Rules

These rules are mandatory.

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

If you discover a committed secret, stop, revoke it, and follow the incident steps in [SECURITY.md](SECURITY.md). Do not attempt to hide the exposure with another commit.

## Review Expectations

Reviewers check:

- Accuracy against requirements and design.
- Security implications, including authorization and data handling.
- Status label correctness.
- Link and diagram validity.
- Scope discipline: no unrelated edits; the change matches the accepted ADR and roadmap phase.
- Clarity for a reader who is new to the project.

Human approval is required before merge. Successful CI is not a substitute for human review. The author and any agent must not approve or merge their own pull request.

A pull request that changes authorization, citation validation, or evaluation gates requires a second reviewer with the relevant expertise.

## Commit and Pull Request Conventions

- Commit messages are imperative and focused.
- Conventional Commits are used for release-affecting changes, for example `docs(security): clarify rotation procedure`.
- Pull requests state what changed, why, how it was verified, and what security or documentation impact it has.
- Keep pull requests reviewable in one sitting.
- Do not rewrite or force-push shared branch history.
- Agents must not approve, auto-merge, or merge their own pull requests.

## Code of Conduct Expectations

Be direct, specific, and respectful. Critique ideas and artifacts, not people. Do not include confidential information from an employer or client. Assume good faith while requiring evidence for technical claims.

## License

By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE), with the copyright holder as configured by the project owner.

## Related Documents

- [AI agent instructions](AGENTS.md)
- [Documentation index](docs/README.md)
- [Git workflow](docs/development/git-workflow.md)
- [Coding standards](docs/development/coding-standards.md)
- [Security policy](SECURITY.md)
