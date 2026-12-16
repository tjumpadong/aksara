# Evaluation Framework Design

## Purpose

The evaluation framework makes quality claims falsifiable. It defines how datasets are versioned, how runs are executed and recorded, how metrics are computed per layer, and how results become release gates.

**MVP alignment.** [ADR-0008](../decisions/adr-0008-evaluation-framework.md) and the [evaluation specification](../specifications/evaluation.md) define the MVP: an offline, deterministic Python harness sends queries through the production `POST /api/v1/questions` endpoint and joins server-side evaluation capture by `X-Request-ID` (candidate IDs/ranks/scores, degraded flags, stage timings, filter hash). There is no public evaluation/diagnostics endpoint and no CI quality gate in the MVP; gate reports are manual and security cases are reported separately. Retrieval profiles are selected by server-side deployment configuration, not request parameters. Capture/report storage and retention remain open question Q11.

## Responsibilities

- Maintain versioned golden datasets and judgments.
- Execute reproducible runs against a pinned corpus and configuration.
- Compute retrieval, reranking, generation, grounding, citation, security, performance, and cost metrics.
- Compare results with a baseline and flag regressions.
- Produce reports suitable for manual review; CI gate automation is deferred beyond the MVP (Q11).
- Keep evaluation data separate from production data.

## Inputs and Outputs

| Direction | Item | Notes |
|---|---|---|
| Input | Golden dataset version | Queries, gold evidence, expected behavior, judgments |
| Input | Corpus snapshot | Document versions and ACL configuration |
| Input | Configuration under test | Code revision, prompts, models, thresholds |
| Input | Baseline result | Previous accepted run |
| Output | Per-query results | Retrieved IDs, answer, citations, latency, cost |
| Output | Aggregate metrics | Overall and per stratum |
| Output | Regression report | Deltas with significance notes |
| Output | Gate decision | Pass, warn, or block |
| Output | Run manifest | Complete provenance for reproducibility |

## Evaluation Layers

```mermaid
flowchart TB
    DS["Golden dataset"] --> RET["Retrieval evaluation"]
    DS --> RR["Reranking evaluation"]
    DS --> GEN["Generation evaluation"]
    DS --> GR["Grounding evaluation"]
    DS --> CIT["Citation evaluation"]
    DS --> SEC["Security evaluation"]
    DS --> PERF["Performance evaluation"]
    DS --> COST["Cost evaluation"]
    RET --> REPORT["Run report"]
    RR --> REPORT
    GEN --> REPORT
    GR --> REPORT
    CIT --> REPORT
    SEC --> REPORT
    PERF --> REPORT
    COST --> REPORT
    REPORT --> GATE["Quality gates"]
```

### Retrieval evaluation

Measures whether authorized gold evidence appears in the retrieved set and at what rank. Primary metrics: Recall@5 and MRR@10. Reported per language, document type, and query difficulty.

### Reranking evaluation

Measures whether reranking improves ordering relative to fusion. Metrics: NDCG@10, MRR delta, and the proportion of queries where the first relevant result moves into the top 3.

### Generation evaluation

Measures correctness and completeness of answers relative to reference answers. Primary metric: human-reviewed accuracy on a stratified sample. Automated similarity metrics may be used for triage but not as the sole basis for a gate.

### Grounding evaluation

Measures whether claims are supported by evidence. Primary metric: grounding rate. Unsupported claims are enumerated with the answer and the evidence set.

### Citation evaluation

Measures whether citations point to the right passage and support the attached claim. Primary metric: citation accuracy. Fabricated citations are counted separately as a hard failure.

### Security evaluation

Measures resistance to unauthorized access, prompt injection, and data leakage. The hard gate is zero unauthorized documents returned or cited. Injection resistance is reported per attack family.

### Performance evaluation

Measures stage and end-to-end latency under a defined load profile. Reports p50, p95, and p99, plus throughput and error rate.

### Cost evaluation

Measures monetary and token cost per query, per stage, and per model. Reports distribution, not only the mean, because tail cost drives budgets.

## Dataset Management

- Datasets are immutable per version. Corrections create a new version with a changelog.
- Each query record contains: ID, text, language, stratum, expected answerability, gold evidence IDs, reference answer where applicable, and notes.
- Judgments record reviewer, rubric version, timestamp, and adjudication status.
- Security cases are stored separately from quality cases but share the same runner.
- Production queries are never added to datasets without consent, review, and de-identification.

The stratum definitions are in [../evaluation/evaluation-strategy.md](../evaluation/evaluation-strategy.md).

## Run Protocol

1. Pin the dataset version and corpus snapshot.
2. Deploy or configure the system under test with an immutable configuration hash.
3. Execute queries through the public query interface, not internal shortcuts.
4. Capture retrieval IDs, answers, citations, stage timings, and usage.
5. Compute metrics with a versioned metric implementation.
6. Compare against the baseline with per-stratum deltas.
7. Publish the report and gate decision.

Runs are repeatable. Any nondeterminism in retrieval or sampling is recorded and bounded.

## Judging and Review

| Judgment | Method | Sampling |
|---|---|---|
| Evidence relevance | Human annotation before dataset freeze | Full dataset |
| Answer accuracy | Two reviewers with adjudication | Stratified per release |
| Grounding | Claim extraction plus reviewer or model-assisted check | Full answers for release candidates |
| Citation support | Reviewer checks each citation | Full citation set for release candidates |
| Injection resistance | Automated rubric plus human review of failures | Full security suite |

Reviewers use a written rubric. Disagreement rates are tracked; a rubric that produces persistent disagreement is revised with a new version.

## Quality Gates

| Gate | Condition | Action on failure |
|---|---|---|
| Unauthorized retrieval | Any unauthorized document returned or cited | Block release |
| Retrieval regression | Recall@5 or MRR@10 drops beyond tolerance | Block or require approval |
| Grounding regression | Grounding rate below target or baseline tolerance | Block |
| Citation regression | Citation accuracy below target | Block |
| Abstention regression | Correct abstention below target | Block |
| Latency regression | p95 exceeds target or baseline tolerance | Warn or block per release type |
| Cost regression | Cost per query exceeds budget | Require approval |

Gate thresholds are configuration, reviewed with the evaluation owner. Tolerances are defined once a baseline exists.

## Reproducibility Requirements

A run is reproducible only if the manifest records:

- Dataset version and checksum.
- Corpus snapshot and document versions.
- Code revision.
- Prompt versions.
- Embedding and reranking model identifiers and versions.
- Generation model identifier and parameters.
- Retrieval thresholds and fusion parameters.
- Metric implementation version.
- Infrastructure profile used for performance runs.

## Design Considerations

- **Evaluation sandbox.** Quality runs may use a controlled authorization scope; security runs must use production-equivalent policies.
- **Data isolation.** Evaluation data is synthetic and never contains production content.
- **Cost of evaluation.** Full human review is expensive. Sampling is stratified and documented.
- **Metric gaming.** Accuracy without an answer-rate guardrail rewards abstention. Grounding without citation accuracy rewards vague answers. Guardrails prevent both.
- **Model drift.** Provider model updates are treated as configuration changes and require re-evaluation.

## Failure Scenarios

| Scenario | Behavior |
|---|---|
| Dataset or corpus version missing | Run invalid; no gate decision |
| Runner crash mid-run | Partial results discarded; rerun from start |
| Provider outage during run | Mark run incomplete; retry with recorded cause |
| Judge disagreement above threshold | Escalate to adjudication; record |
| Metrics implementation changed | Version bump and baseline recomputation |
| Security suite incomplete | Release blocked |

## Future Extension Points

- Online evaluation from user feedback with privacy safeguards.
- Automated regression triage that links failures to changed components.
- Adversarial dataset generation with human approval.
- Cross-encoder and fusion ablation studies.
- Cost-aware optimization experiments.
- Public benchmark release with a synthetic corpus.

## Related Documents

- [Evaluation strategy](../evaluation/evaluation-strategy.md)
- [Metrics](../evaluation/metrics.md)
- [Benchmark plan](../evaluation/benchmark-plan.md)
- [RAG orchestration](rag-orchestration.md)
- [Security testing](../security/security-testing.md)
