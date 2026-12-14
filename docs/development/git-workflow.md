# Git Workflow

## Purpose

This document defines how changes move from a local branch to the main branch and to a release. The workflow favors small, reviewable changes and a linear, auditable history.

`main` is protected. Direct commits and pushes to `main` are prohibited. Every change goes through a short-lived branch, a pull request targeting `main`, and human review.

## Branching Model

Aksara uses trunk-based development with short-lived branches.

- `main` is protected, always releasable, and updated only through reviewed pull requests.
- Feature branches live for days, not weeks.
- Long-running work is split behind explicit contracts or feature flags, not a permanent branch.
- Release tags are created from `main` after gates pass.

### Branch naming

| Prefix | Use |
|---|---|
| `feature/` | New capability |
| `fix/` | Defect correction |
| `docs/` | Documentation only |
| `refactor/` | Behavior-preserving restructure |
| `test/` | Test additions or corrections |
| `infra/` | Infrastructure and deployment changes |
| `chore/` | Tooling, dependencies, repository maintenance |
| `security/` | Security hardening or remediation |

Use a short description after the prefix, for example `docs/authorization-model`.

## Commits

- Write commits in the imperative mood: `Add retrieval metric definitions`.
- Keep each commit focused. A commit should be understandable without the pull request.
- Use Conventional Commits when the project begins producing releases:

```text
feat(retrieval): add reciprocal rank fusion
fix(auth): enforce deny rules after cache refresh
docs(security): clarify credential rotation steps
```

- Do not commit secrets, generated artifacts, local environment files, or editor state.
- Do not rewrite shared history without the repository owner's authorization.
- Commit messages may reference an issue or ADR.

## Pull Requests

A pull request states:

- What changed and why.
- Which requirement, design, or ADR it implements.
- How it was tested.
- Security implications, including authorization and data handling.
- Documentation updates and status label changes.

### Size and review

- Prefer pull requests under roughly 400 changed lines, excluding generated files and documentation moves.
- A pull request that changes authorization, citation validation, or evaluation gates requires a second reviewer with the relevant expertise.
- Reviewers check behavior, tests, security, and documentation, not only style.
- Human review is mandatory. The author and any agent must not approve or merge their own pull request.
- Passing checks do not replace human approval.
- Approval does not transfer responsibility: the author confirms checks pass before requesting review.

### Merge strategy

Squash merge by default after human approval to keep `main` linear. The squash commit message follows the Conventional Commits format. Merge commits are allowed only when preserving a meaningful branch structure is necessary and approved. Only an authorized human reviewer merges; agents never merge.

## Required Checks

Before merge:

- Formatting and linting pass.
- Type checks pass, where applicable.
- Unit and integration tests pass.
- Documentation links resolve.
- Secret and dependency scans pass once implemented.
- Evaluation gates pass for changes that affect retrieval, prompting, or models.

Checks are never bypassed by force-merging. A failing check is fixed or the change is withdrawn. Passing checks do not replace human approval.

## Releases

- Releases are tagged from `main` using semantic versioning once a public API exists.
- A release candidate runs the full benchmark and security suites.
- Release notes summarize changes, known limitations, and any target changes.
- A release is not announced as production-ready until the operational and security gates are satisfied.

## Documentation Changes

- Documentation-only changes use the `docs/` prefix and still require review for accuracy.
- Status labels must be updated with the implementing change, not in a later cleanup.
- Superseded documents are marked `Deprecated` with a link to the replacement.
- ADRs are immutable after acceptance; a new ADR supersedes an old one.

## Security Rules in Git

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

If a secret is committed, stop, revoke it, follow [SECURITY.md](../../SECURITY.md), and do not attempt to hide the incident with a follow-up commit.

## Tags and History

- Annotated tags are used for releases.
- History is not rewritten on shared branches except for an authorized security remediation.
- Force pushes to `main` and shared branches are prohibited.
- Agents must not rewrite shared history or bypass branch protection.
- Signed commits and tags are `Planned`.

## Related Documents

- [AI agent instructions](../../AGENTS.md)
- [Contributing](../../CONTRIBUTING.md)
- [Coding standards](coding-standards.md)
- [Deployment strategy](../operations/deployment-strategy.md)
- [Security policy](../../SECURITY.md)
