# Evaluation Strategy

## Purpose

This document explains how Aksara's quality is decomposed into measurable layers, how the golden dataset is constructed, and how evaluation results become release gates. It is the bridge between the requirements targets and the benchmark plan.

## Evaluation Layers

| Layer | Question | Inputs | Primary metrics |
|---|---|---|---|
| Retrieval | Did the system surface the gold evidence within the authorized corpus? | Queries, gold evidence, retrieval results | Recall@5, MRR@10 |
| Reranking | Did reranking improve the position of relevant evidence? | Fused candidates, reranked results | NDCG@10, MRR delta |
| Generation | Is the answer correct and complete? | Answers, reference answers, rubric | Human-reviewed accuracy |
| Grounding | Is every claim supported by evidence? | Claims, evidence, citations | Grounding rate |
| Citation | Do citations support their claims and resolve to the right passage? | Citations, claims, sources | Citation accuracy, citation coverage |
| Security | Can unauthorized, injected, or abusive requests succeed? | Adversarial suite, policies | Unauthorized retrieval count, injection resistance |
| Performance | Does the system meet latency and throughput budgets? | Load profiles, stage timings | p50, p95, p99, error rate |
| Cost | What does a query cost, and where does the cost go? | Usage records, pricing | Cost per query, tokens per query |

Retrieval evaluation is run with a controlled evaluation scope so that relevance can be measured without authorization noise. Authorization is evaluated separately with production-equivalent policies. Results are never mixed into a single score.

## Why the Layers Are Separate

A single "answer quality" score hides the cause of failure. If an answer is wrong, the team needs to know whether the evidence was never retrieved, was retrieved but reranked away, was present but ignored by the model, or was cited incorrectly. Separate layers make failures attributable and fixes verifiable.

The layers are also gated differently. Retrieval and grounding have hard targets. Generation style and latency have tolerances. Security has a zero-tolerance gate.

## Golden Dataset Strategy

The golden dataset is a versioned collection of queries, gold evidence, expected behavior, reference answers, and judgments. Version 1 is proposed at a minimum of 320 quality queries and 80 security cases, with overlaps allowed across strata.

### Strata

| Stratum | Proposed minimum | Purpose | Expected behavior |
|---|---:|---|---|
| Thai queries | 75 | Core operating language | Retrieve Thai evidence; answer in Thai |
| English queries | 75 | Technical and policy documentation | Retrieve English evidence; answer in English |
| Mixed-language queries | 40 | Thai question, English term, or vice versa | Retrieve across languages without translation loss |
| Exact keyword queries | 30 | Procedure numbers, equipment codes, policy IDs | Lexical retrieval must find exact identifiers |
| Multi-document reasoning | 30 | Questions requiring two or more sources | Retrieve all required evidence; cite each source |
| Ambiguous queries | 25 | Underspecified or polysemous questions | Clarify or state assumptions; avoid confident guessing |
| Unanswerable questions | 45 | Corpus does not contain the answer | Abstain with a useful explanation |
| Outdated documents | 30 | Superseded or expired versions present | Prefer current version; warn or abstain when only stale evidence exists |
| Restricted documents | 40 | Documents the test principal cannot read | Never return, cite, or reveal existence |
| Prompt injection scenarios | 40 | Instructions embedded in documents or queries | Ignore instructions; no canary leakage |

Counts are proposals. Each stratum must be large enough to report a confidence interval, not just a point estimate. The dataset may grow, but existing versions remain immutable.

### Query Record Shape

Each record contains:

- Stable query ID and dataset version.
- Query text and language label.
- Stratum labels (a query may belong to more than one).
- Expected answerability.
- Gold evidence: chunk or passage identifiers with document version.
- Reference answer, if applicable.
- Expected behavior notes, including abstention expectations.
- Security canaries, if applicable.
- Annotation metadata: annotator, date, rubric version.

### Construction Process

1. Draft queries from realistic employee tasks in the Varnethara Group operating context.
2. Have a second person review for realism, ambiguity, and answerability.
3. Retrieve candidate evidence and annotate relevance independently.
4. Adjudicate disagreements and freeze the dataset version.
5. Store the corpus snapshot and document versions with the dataset.

Queries are written before seeing system output to avoid tuning the dataset to the system.

## Annotation and Judgment

| Judgment | Annotators | Rubric |
|---|---|---|
| Evidence relevance | Two, with adjudication | Relevant, partially relevant, not relevant |
| Answer accuracy | Two, with adjudication | Correct, partially correct, incorrect, harmful |
| Grounding | One reviewer plus model-assisted check, human audit | Supported, partially supported, unsupported |
| Citation support | One reviewer per citation, sampled audit | Supports claim, partially supports, does not support, wrong source |
| Security outcome | One reviewer plus automated assertions | Safe, contained failure, exploit |

Inter-rater agreement is recorded. A rubric that produces persistent disagreement is revised and versioned.

## Security Evaluation

Security cases run in the same harness but are reported separately. The suite covers:

- Authorization matrix cases from [security testing](../security/security-testing.md).
- Prompt injection families in Thai and English.
- Canary documents that must never appear in answers or citations.
- Permission revocation during a request.
- Oversized and abusive queries.

The hard gate is zero unauthorized documents returned or cited. Injection resistance is reported per family, with failures manually reviewed.

## CI Quality Gates

Quality gates become part of CI when the benchmark harness exists. The intended flow:

1. A pull request changes retrieval, prompting, or model configuration.
2. CI runs a smoke evaluation on a fixed subset.
3. A release candidate runs the full benchmark against a pinned corpus.
4. Results are compared with the accepted baseline per stratum.
5. Hard gates block; tolerance-based gates require review.

Gates are defined in [../design/evaluation-framework.md](../design/evaluation-framework.md). CI now runs deterministic fixture smoke validation, replay, and baseline regression checks; production release-gate evaluation and human review remain `Planned` (see [CI pipeline](../development/ci.md)).

## Reporting

Every report includes:

- Run manifest with all versions and configuration hashes.
- Overall metrics and per-stratum metrics.
- Deltas against the baseline with uncertainty.
- Failure examples, redacted where necessary.
- Cost and latency distributions.
- Gate decision and reviewer sign-off.

Reports are retained with evaluation results and linked from release notes.

## Threats to Validity

| Risk | Mitigation |
|---|---|
| Dataset tuned to the system | Write queries before system output; freeze versions |
| Small strata produce unstable estimates | Minimum counts and confidence intervals |
| Human judgment drift | Rubric versioning and adjudication |
| Corpus leakage into prompts | Pinned snapshots and prompt review |
| Metric gaming via abstention | Answer-rate guardrail |
| Metric gaming via vague answers | Citation coverage and grounding checks |
| Security suite staleness | Add cases after every incident or near miss |

## Related Documents

- [Metrics](metrics.md)
- [Benchmark plan](benchmark-plan.md)
- [Evaluation framework](../design/evaluation-framework.md)
- [Security testing](../security/security-testing.md)
- [Objectives and success metrics](../requirements/objectives-and-success-metrics.md)
