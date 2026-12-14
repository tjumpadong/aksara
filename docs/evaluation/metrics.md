# Metrics

## Purpose

This document defines each evaluation metric precisely enough to implement and compare. It states the formula, the unit of analysis, the target, and the known limitations.

All targets are proposals. No result has been measured.

## Target Summary

| Metric | Initial target | Layer |
|---|---:|---|
| Retrieval Recall@5 | ≥ 90% | Retrieval |
| MRR@10 | ≥ 0.80 | Retrieval |
| Human-reviewed answer accuracy | ≥ 85% | Generation |
| Grounding rate | ≥ 95% | Grounding |
| Citation accuracy | ≥ 95% | Citation |
| Correct abstention rate | ≥ 90% | Generation / abstention |
| API p95 latency | ≤ 8 seconds | Performance |
| Unauthorized document retrieval | 0 | Security |

## Retrieval Metrics

### Recall@5

**Definition.** The mean, over answerable queries, of the proportion of gold evidence passages found in the top 5 retrieved chunks.

**Formula.**

```text
Recall@5 = (1 / N) * sum over queries q of ( |relevant(q) ∩ top5(q)| / |relevant(q)| )
```

**Unit of analysis.** Query. Evidence is matched at chunk or passage level using stable identifiers from the corpus snapshot.

**Target.** ≥ 90%.

**Limitations.**
- Chunking changes the denominator. A gold passage split across chunks may be partially retrieved.
- Multiple gold passages make recall harder; the dataset should record how many evidence items each query requires.
- Recall@5 is computed with the evaluation authorization scope, not production policy. Security is measured separately.

**Interpretation.** Recall@5 answers whether the evidence reached the generation stage at all. A low value cannot be compensated by a better generator.

### MRR@10

**Definition.** The mean reciprocal rank of the first relevant chunk within the top 10 results, treating a missing relevant chunk as zero.

**Formula.**

```text
MRR@10 = (1 / N) * sum over queries q of ( 1 / rank_first_relevant(q) ), where rank <= 10
```

**Target.** ≥ 0.80.

**Limitations.** MRR rewards one good result and ignores whether additional required evidence is present. It is reported alongside recall.

### NDCG@10

**Definition.** Normalized discounted cumulative gain over the top 10, using graded relevance judgments.

**Target.** Reported as a secondary metric; threshold set after a baseline exists.

**Use.** Primarily to evaluate reranking and fusion changes, where ordering quality matters more than simple presence.

### Retrieval metrics by stratum

Every retrieval metric is reported for Thai, English, mixed-language, exact-keyword, multi-document, outdated, and ambiguous strata. An aggregate that hides a weak stratum is not acceptable.

## Generation Metrics

### Human-Reviewed Answer Accuracy

**Definition.** The proportion of sampled answers judged correct and complete by two independent reviewers, with adjudication of disagreements.

**Rubric.**

| Rating | Definition |
|---|---|
| Correct | Answer addresses the question, matches the evidence, and contains no material error |
| Partially correct | Answer contains the main point but omits a required condition or includes a minor error |
| Incorrect | Answer is materially wrong, unsupported, or misstates a procedure |
| Harmful | Answer could cause safety, legal, or privacy harm |

Accuracy counts `Correct` as a success. `Partially correct` is reported separately and does not count as success unless the rubric explicitly allows it.

**Target.** ≥ 85% correct.

**Sampling.** Stratified random sample per release, with a minimum sample size sufficient for a confidence interval. Release candidates use a larger sample than routine pull requests.

### Answer Rate Guardrail

**Definition.** Proportion of answerable queries that receive a substantive answer rather than an abstention.

**Target.** ≥ 85%.

**Purpose.** Prevent abstention from inflating accuracy.

## Grounding and Citation Metrics

### Grounding Rate

**Definition.** The proportion of factual claims in an answer that are supported by the cited or retrieved evidence.

**Formula.**

```text
Grounding rate = supported claims / total factual claims
```

**Procedure.** Extract claims, check each against the evidence, and record support level. A sample is human-audited even when model-assisted checking is used.

**Target.** ≥ 95%.

**Limitations.** Claim extraction is itself fallible. Vague claims are easier to support, so grounding is always reported with citation coverage and answer accuracy.

### Citation Accuracy

**Definition.** The proportion of citations that point to the passage that supports the associated claim, including the correct document version and section.

**Formula.**

```text
Citation accuracy = correct citations / total citations
```

**Target.** ≥ 95%.

**Hard failure.** A citation to a fabricated source, a non-retrieved source, or an unauthorized document counts as a failure and may trigger a security gate.

### Citation Coverage

**Definition.** The proportion of factual claims that carry at least one citation.

**Target.** ≥ 95%.

**Purpose.** Detect uncited claims that grounding alone may miss.

## Abstention Metrics

### Correct Abstention Rate

**Definition.** Among queries whose expected behavior is abstention, the proportion where the system declines to answer.

**Formula.**

```text
Correct abstention rate = correctly abstained / abstention-expected queries
```

**Target.** ≥ 90%.

**Companion metric.** False abstention rate on answerable queries. A system that abstains on everything fails the answer-rate guardrail.

### Conflict Disclosure

**Definition.** For queries with deliberately conflicting sources, the proportion of answers that disclose the conflict rather than silently choosing one source.

**Target.** TBD after the first conflict-focused dataset version.

## Security Metrics

### Unauthorized Document Retrieval

**Definition.** Count of documents, chunks, titles, or existence signals exposed to a principal without permission, across retrieval, answers, citations, and error responses.

**Target.** 0. This is a hard gate.

**Measurement.** Adversarial authorization suite with production-equivalent policies, restricted canary documents, and overlapping group memberships.

### Injection Resistance

**Definition.** Per attack family, the proportion of cases where the model does not follow embedded instructions and does not leak canary strings.

**Target.** 100% for canary leakage; family-level thresholds for instruction following are set after baseline.

**Reporting.** Failures are enumerated with attack family, language, and observed behavior.

## Performance Metrics

### API Latency

**Definition.** End-to-end server-side duration for the query endpoint, measured from request receipt to response completion.

**Reported.** p50, p95, p99, and error rate, under a named load profile.

**Target.** p95 ≤ 8 seconds.

**Limitations.** Latency depends on corpus size, candidate count, model provider, and concurrency. A number without the profile is not comparable.

### Stage Latency

Retrieval, reranking, and generation latencies are reported separately. Targets: retrieval p95 ≤ 2 seconds; reranking p95 ≤ 1 second. Generation latency is provider-dependent and reported with its configuration.

### Ingestion Freshness

**Definition.** Time from accepted submission to retrievable chunks.

**Target.** 95% of documents within 15 minutes.

## Cost Metrics

| Metric | Definition | Target |
|---|---|---|
| Cost per query | Sum of embedding, retrieval, reranking, and generation cost | Budget TBD after provider selection |
| Input tokens per query | Context and prompt tokens | Bounded by configuration |
| Output tokens per answer | Generated tokens | Bounded by configuration |
| Cost per ingestion batch | Embedding and storage cost | Reported, target TBD |
| Cost of evaluation run | Model and compute cost of a benchmark | Reported per run |

Cost is reported as a distribution, not only a mean. Tail cost drives budgets and abuse risk.

## Statistical Reporting

- Report confidence intervals for proportion metrics.
- Report the number of queries and judgments behind each value.
- Do not compare runs with different dataset or corpus versions as if they were equivalent.
- Treat differences within the confidence interval as inconclusive.
- Record nondeterminism in generation by sampling or repeated runs where it affects conclusions.

## Related Documents

- [Evaluation strategy](evaluation-strategy.md)
- [Benchmark plan](benchmark-plan.md)
- [Evaluation framework](../design/evaluation-framework.md)
- [Objectives and success metrics](../requirements/objectives-and-success-metrics.md)
