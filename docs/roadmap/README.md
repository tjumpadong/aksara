# Roadmap

## Purpose

This document defines the phased delivery plan for Aksara, the exit criteria for each phase, and the risks that could change the sequence. It is a plan, not a schedule commitment.

## Phase Overview

| Phase | Scope | Exit criteria | Status |
|---|---|---|---|
| 0 | Documentation baseline and repository initialization | Complete documentation set and secret-safe Git configuration | Implemented |
| 1 | Architecture and technology research | Accepted ADRs for search, embeddings, chunking, reranking, queueing, authorization, evaluation, observability, and deployment | In Progress |
| 2 | Ingestion vertical slice | Synthetic Thai and English documents ingest, chunk, embed, index, and activate with version metadata | In Progress |
| 3 | Retrieval and authorization | Hybrid retrieval, fusion, reranking, and ACL enforcement meet initial quality and security targets | In Progress |
| 4 | Grounded answering | RAG orchestration, abstention, citation validation, and answer review pass quality gates | In Progress |
| 5 | Evaluation automation | Reproducible benchmark runs and CI quality gates with stored baselines | In Progress |
| 6 | Operational hardening | Observability, runbooks, load tests, cost controls, and recovery drills | In Progress |
| 7 | Security validation | Threat-model tests, adversarial evaluation, dependency and secret scanning in CI | In Progress |
| 8 | Production launch | Reference corpus, benchmark report, and operational readiness review | Planned |

Phases 2–7 have implemented MVP components, passing automated tests, and reproducible local/CI evidence, but not all exit criteria are met (HTTP upload/worker, live provider verification, release-gate evaluation, human review, deployed SLOs, scanning/external review); they remain `In Progress`. The [MVP acceptance report](../release/mvp-acceptance-report.md) records the current evidence and limitations.

## Phase Details

### Phase 0: Documentation Baseline

Deliverables: requirements, architecture, design, security, evaluation, operations, development, decisions, roadmap, governance files, and repository protections.

Not delivered: application code, infrastructure, workflows, dependency installation, technology selection.

### Phase 1: Architecture and Technology Research

Questions to resolve:

- Platform technology stack — accepted in [ADR-0011](../decisions/adr-0011-azure-technology-stack.md).
- MVP scope, chunking, hybrid retrieval, reranking, authorization policy, ingestion lifecycle, RAG/citations, and evaluation framework — accepted in [ADR-0003](../decisions/adr-0003-thai-aware-chunking.md), [ADR-0004](../decisions/adr-0004-hybrid-retrieval.md), [ADR-0005](../decisions/adr-0005-reranking-approach.md), [ADR-0007](../decisions/adr-0007-document-authorization.md), [ADR-0008](../decisions/adr-0008-evaluation-framework.md), and [ADR-0012](../decisions/adr-0012-mvp-scope-and-document-support.md) through [ADR-0015](../decisions/adr-0015-mvp-security-baseline.md); see the [MVP decision summary](../decisions/mvp-decision-summary.md).
- Search and embedding fit, measured on the golden dataset (open questions Q8/Q9).
- Evaluation harness implementation and CI integration (later phase; Q11).
- Progressive delivery mechanism and environment topology details.

Exit criteria: each decision has an accepted ADR with evaluated options, trade-offs, and a validation plan.

### Phase 2: Ingestion Vertical Slice

Build the smallest end-to-end path: submit a synthetic document, process it, embed it, index it, and confirm it is retrievable with correct metadata.

Exit criteria: idempotent processing, version metadata, ACL metadata, and a reproducible local setup.

### Phase 3: Retrieval and Authorization

Implement lexical and dense retrieval, fusion, reranking, and authorization filters. Evaluate on the golden dataset.

Exit criteria: Recall@5 and MRR@10 targets met or a documented deviation; zero unauthorized retrieval in the adversarial suite.

### Phase 4: Grounded Answering

Implement context assembly, generation policy, abstention, and citation validation.

Exit criteria: human-reviewed accuracy, grounding, citation accuracy, and abstention targets met on the benchmark.

### Phase 5: Evaluation Automation

Automate dataset versioning, benchmark execution, baseline comparison, and gate reporting.

Exit criteria: a pull request that regresses quality is blocked automatically.

### Phase 6: Operational Hardening

Add dashboards, alerts, load testing, cost controls, runbooks, and recovery drills.

Exit criteria: service-level objectives are measured; a recovery drill meets RTO and RPO.

### Phase 7: Security Validation

Execute the full security test plan, dependency and secret scanning, and an external review.

Exit criteria: no unresolved high-severity findings; security gates enforced in CI.

### Phase 8: Production Launch

Publish a synthetic reference corpus, a benchmark report with methodology, and operational readiness evidence.

Exit criteria: operational, security, and evaluation gates verified; the benchmark is reproducible from the repository.

## Milestones

| Milestone | Definition |
|---|---|
| M1: Decisions accepted | Phase 1 ADRs approved |
| M2: First indexed document | Phase 2 complete |
| M3: First grounded answer | Phase 4 complete |
| M4: First gated release | Phase 5 complete |
| M5: Operationally ready | Phase 6 complete |
| M6: Security reviewed | Phase 7 complete |
| M7: Production release | Phase 8 complete |

## Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Thai retrieval quality below target | Product value reduced | Early model and chunking experiments; stratified evaluation |
| Authorization complexity | Security exposure or delayed delivery | Simple policy model first; adversarial tests from day one |
| Model cost or latency | Budget or UX failure | Provider abstraction; budgets; caching where safe |
| Synthetic corpus unrealistic | Misleading benchmark | Diverse document structures; documented limitations |
| Scope expansion | Delay and complexity | ADR-gated expansion; out-of-scope list |
| Provider model drift | Silent quality change | Pinned versions; re-baseline on change |

## Status Rules

A phase is `Implemented` only when its exit criteria are verified with evidence. Documentation describing a phase does not move it to `In Progress`. The status of each capability is tracked in the [README](../../README.md) and updated in the pull request that delivers it.

## Related Documents

- [Requirements](../requirements/README.md)
- [Architecture](../architecture/README.md)
- [Decisions](../decisions/README.md)
- [Evaluation strategy](../evaluation/evaluation-strategy.md)
- [Deployment strategy](../operations/deployment-strategy.md)
