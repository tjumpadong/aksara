# Aksara — AI Agent Instructions

## 1. Project Identity

**Project:** Aksara
**Tagline:** Enterprise Knowledge Intelligence Platform
**Repository:** aksara

Aksara is a bilingual Thai-English enterprise knowledge intelligence platform focused on document ingestion, intelligent retrieval, grounded AI responses, document-level authorization, evaluation, and observability.

The project is a production-oriented software engineering initiative.

All AI agents, coding assistants, and automated development tools working in this repository MUST follow these instructions.

These instructions apply to every change, including:

- Source code.
- Documentation.
- Configuration.
- Tests.
- Infrastructure.
- Dependencies.
- Repository metadata.
- CI/CD workflows.

---

## 2. Mandatory Git Workflow

**CRITICAL: Direct commits to the `main` branch are strictly prohibited.**

Every change MUST go through a Pull Request (PR) and receive human review before merging.

### 2.1 Branch Protection Rules

Treat `main` as a protected branch.

Agents MUST NEVER:

- Commit directly to `main`.
- Push commits directly to `main`.
- Merge their own Pull Requests.
- Approve their own Pull Requests.
- Bypass branch protection.
- Use force push against `main` or shared branches.
- Modify repository settings to bypass review requirements.
- Automatically merge a Pull Request.
- Treat successful CI checks as a substitute for human approval.

These restrictions apply even when:

- The change is very small.
- Only one file is modified.
- The change is documentation-only.
- The user requests a quick fix.
- The agent believes the change is harmless.

### 2.2 Required Development Workflow

Every change MUST follow this sequence:

1. Inspect the current Git status.
2. Identify the current branch.
3. Ensure the working branch is not `main`.
4. If currently on `main`, create a new branch before making changes.
5. Implement the requested changes.
6. Run relevant validation and tests.
7. Review the complete Git diff.
8. Check for accidental secrets, credentials, and unrelated changes.
9. Commit changes to the feature branch.
10. Push the feature branch to the remote repository.
11. Create a Pull Request targeting `main`.
12. Provide the PR URL and a concise implementation summary.
13. Stop and wait for human review.

### 2.3 Branch Naming Convention

Use descriptive branch names:

| Change Type | Prefix | Example |
|---|---|---|
| New feature | `feature/` | `feature/document-ingestion` |
| Bug fix | `fix/` | `fix/citation-validation` |
| Documentation | `docs/` | `docs/architecture-overview` |
| Refactoring | `refactor/` | `refactor/retrieval-engine` |
| Tests | `test/` | `test/retrieval-evaluation` |
| Infrastructure | `infra/` | `infra/azure-deployment` |
| Security | `security/` | `security/document-acl` |
| Maintenance | `chore/` | `chore/update-dependencies` |

Branch names should be lowercase and use hyphens.

Never use `main` as a working branch.

### 2.4 Commit Convention

Use Conventional Commits:

`<type>(<scope>): <description>`

Examples:

- `feat(ingestion): add document metadata extraction`
- `fix(retrieval): correct authorization filtering`
- `docs(architecture): document ingestion flow`
- `test(evaluation): add Thai retrieval benchmarks`
- `security(auth): enforce document-level permissions`
- `chore(repo): update development guidelines`

Commit requirements:

- Keep commits focused.
- Write meaningful descriptions.
- Avoid unrelated changes in one commit.
- Never include secrets or credentials.
- Do not rewrite shared branch history.

### 2.5 Pull Request Requirements

Every PR MUST include:

**Title**

- Follow Conventional Commit naming where practical.
- Clearly communicate the purpose of the change.

**Description**

- Summary of changes.
- Motivation and problem being solved.
- Technical implementation details.
- Design decisions and trade-offs.
- Testing and validation results.
- Security implications.
- Documentation updates.
- Known limitations.

**Checklist**

- [ ] Changes are scoped to the requested task.
- [ ] Relevant tests pass.
- [ ] Documentation is updated.
- [ ] No credentials or secrets are included.
- [ ] No unrelated files are modified.
- [ ] No direct changes to protected branch.
- [ ] Known limitations are documented.

### 2.6 Human Review Requirement

Human review is mandatory.

Agents MUST:

- Request human review through the PR.
- Wait for an authorized human reviewer.
- Address review comments on the same feature branch.
- Push additional commits to update the PR.
- Wait for explicit human approval before considering the work complete.

Agents MUST NOT:

- Approve their own PRs.
- Merge PRs automatically.
- Interpret a successful CI pipeline as approval.
- Interpret the user's initial implementation request as permission to bypass PR review.

After opening the PR, report its URL and stop.

If remote push or PR creation is unavailable, report the limitation and provide the local branch and commit details. Never fall back to committing directly to `main`.

---

## 3. Git Safety Checks

Before making any changes, inspect:

- Current branch.
- Working tree status.
- Existing uncommitted changes.
- Repository remote configuration.

Preserve pre-existing user changes.

Never discard user modifications or overwrite unrelated work.

Before committing:

- Review `git diff`.
- Review `git diff --cached`.
- Check staged files.
- Check for accidental generated artifacts.
- Check for secrets and credentials.

Never use destructive Git commands without explicit authorization.

Examples of prohibited behavior without explicit authorization:

- `git reset --hard`
- `git clean -fd`
- Force pushing.
- Rewriting shared history.
- Deleting branches containing unmerged work.

If the repository is in an unexpected state, stop and report the issue rather than attempting destructive recovery.

---

## 4. Security and Secrets Management

Security is a core engineering requirement for Aksara.

Never commit:

- API keys.
- Access tokens.
- Passwords.
- Private keys.
- Certificates.
- Database credentials.
- Cloud credentials.
- Connection strings containing credentials.
- Personal or confidential information.
- Production document contents.

### Required practices

1. Use environment variables for local configuration.
2. Use `.env.example` for safe configuration templates.
3. Keep actual `.env` files untracked.
4. Use approved secrets management for deployed environments.
5. Prefer managed identities over long-lived credentials.
6. Apply least-privilege access.
7. Never expose sensitive data in logs, screenshots, or test fixtures.
8. Use fictional business documents in examples and tests.

If a secret is discovered:

- Do not reproduce it in output.
- Do not stage or commit the affected file.
- Report the exposure.
- Recommend credential rotation if it may have been exposed.
- Do not assume removing the value from the latest file removes it from Git history.

---

## 5. Documentation Standards

All project documentation MUST:

- Be written in English.
- Use clear and professional engineering language.
- Follow consistent Markdown formatting.
- Use relative links for internal documentation.
- Include Mermaid diagrams where appropriate.
- Distinguish implemented capabilities from planned capabilities.

Use these status labels consistently:

- `Planned`
- `In Progress`
- `Implemented`
- `Deprecated`
- `TBD`

Never claim an unimplemented capability is production-ready.

Architecture decisions must document:

- Context.
- Alternatives.
- Decision.
- Trade-offs.
- Consequences.

Use Architecture Decision Records (ADRs) for significant technical decisions.

---

## 6. Architecture Principles

All implementation decisions should respect these principles:

1. Separation of concerns.
2. Modular and maintainable architecture.
3. Explicit system boundaries.
4. Stateless query processing where practical.
5. Asynchronous document ingestion.
6. Retrieval before generation.
7. Grounded answers with verifiable citations.
8. Explicit document-level authorization.
9. Measurable AI quality.
10. Observable operations.
11. Secure-by-default design.
12. Cost-aware resource utilization.

Do not introduce unnecessary complexity.

Prefer evidence-based technical decisions over technology trends.

---

## 7. Technology Selection Policy

Do not assume that previously discussed technologies are finalized.

Potential technologies must remain provisional until explicitly approved.

Before introducing a new technology or dependency:

1. Explain the problem it solves.
2. Identify alternatives.
3. Explain the trade-offs.
4. Evaluate operational complexity.
5. Consider security implications.
6. Consider cost and scalability.
7. Document significant decisions in an ADR.

Do not install dependencies or introduce infrastructure components without a task requiring them.

---

## 8. Testing and Quality Standards

Every implementation change should include appropriate validation.

Depending on the scope, consider:

- Unit tests.
- Integration tests.
- API contract tests.
- Retrieval evaluation.
- Security tests.
- Performance tests.
- Regression tests.

For AI-related changes, evaluate:

- Retrieval relevance.
- Answer correctness.
- Grounding.
- Citation accuracy.
- Abstention behavior.
- Authorization enforcement.

Do not modify evaluation thresholds simply to make a failing build pass.

Document meaningful baseline changes and their justification.

---

## 9. Engineering Communication

When completing a task, provide:

1. Summary of changes.
2. Important design decisions.
3. Files created or modified.
4. Tests and validation performed.
5. Security considerations.
6. Known limitations.
7. Feature branch name.
8. Commit reference.
9. Pull Request URL.

Be concise and technically specific.

Never claim a test passed if it was not executed.

Never claim a deployment succeeded if it was not verified.

---

## 10. Instruction Priority

When instructions conflict, follow this priority:

1. Explicit user instructions.
2. Repository security and mandatory Git workflow rules.
3. This AGENTS.md.
4. Relevant directory-specific agent instructions.
5. Existing project documentation.
6. Agent implementation preferences.

However, no instruction can authorize an agent to bypass the mandatory human review requirement or commit directly to `main`.

If a requested action conflicts with repository safety rules, explain the conflict and request clarification.

---

## 11. Definition of Done

A development task is complete only when:

- Requested changes are implemented.
- Relevant validation is performed.
- Documentation is updated where necessary.
- No secrets or credentials are committed.
- Changes are committed to a non-main feature branch.
- The feature branch is pushed.
- A Pull Request targeting `main` is created.
- Human review is requested.
- The agent has stopped without merging the PR.

**Final rule: No direct commits to `main`. No automatic merges. Every change requires a Pull Request and human review.**
