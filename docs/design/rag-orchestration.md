# RAG Orchestration Design

## Purpose

RAG orchestration turns authorized evidence into a grounded answer. It assembles context within a token budget, invokes the generation model under a strict evidence-only policy, decides when to abstain, and validates citations before the answer is released.

**MVP alignment.** The implementation-ready MVP behavior is defined in [ADR-0014](../decisions/adr-0014-rag-output-and-citation-contract.md) and the [RAG and citations specification](../specifications/rag-and-citations.md): single-turn only (no conversation history or streaming), `rag-v1` JSON-in-text output contract, max 8 passages / 6,000 context tokens / 800 output tokens, deterministic citation checks (existence, membership, authorization/state, claim-citation completeness), and withholding the entire answer as `abstained` with no citations on any validation failure. Runtime semantic entailment remains human-evaluated (Q10).

## Responsibilities

- Select and order evidence for the prompt.
- Enforce token and cost budgets.
- Apply the generation policy and prompt version.
- Detect insufficient, conflicting, or stale evidence.
- Coordinate citation validation and final response disposition.
- Record provenance for quality and cost analysis.

## Inputs and Outputs

| Direction | Item | Notes |
|---|---|---|
| Input | User question | Original text, language, optional conversation context |
| Input | Ranked evidence | Authorized chunks with document and version metadata |
| Input | Retrieval diagnostics | Scores, degradation flags, evidence counts |
| Input | Policy configuration | Prompt version, token budget, abstention thresholds |
| Output | Answer or abstention | Final text with disposition |
| Output | Citations | Validated references with deep links where permitted |
| Output | Usage record | Token counts, model identifier, latency, cost |
| Output | Trace | Stage timeline and validation findings |

## Processing Sequence

```mermaid
sequenceDiagram
    autonumber
    participant OR as Orchestrator
    participant CTX as Context assembler
    participant LLM as Generation model
    participant VAL as Citation validator
    participant AUD as Audit and telemetry

    OR->>OR: Check evidence sufficiency
    alt Insufficient evidence
        OR-->>AUD: Record abstention
        OR-->>OR: Return abstention response
    else Sufficient evidence
        OR->>CTX: Select and order passages
        CTX-->>OR: Context within token budget
        OR->>LLM: Grounded prompt with evidence identifiers
        LLM-->>OR: Draft answer and usage
        OR->>VAL: Validate claims and citations
        VAL-->>OR: Valid citations or violation
        OR->>AUD: Record answer, usage, validation
        OR-->>OR: Return final response
    end
```

## Context Assembly

1. Re-check authorization/state, then deduplicate by `chunk_id` in rank order (near-duplicate/section diversity is a future refinement).
2. Preserve section headings and procedure numbers in the prompt block.
3. Label each selected passage `C1..Cn` in selected order.
4. Enforce the 8-passage and 6,000-token caps; stop before exceeding the budget and set `RetrievedContext.truncated` when passages are dropped by caps.
5. Never mix document versions of the same document in one context unless explicitly comparing versions (out of MVP scope).

The assembled context is evidence, not instruction. Passage text is wrapped in a clearly delimited data block. Instructions found inside documents are ignored and, if they appear to be injection attempts, recorded as a security signal.

## Generation Policy

The prompt contract requires the model to:

- Answer only from the supplied evidence.
- Cite passage identifiers for every factual claim.
- State when evidence is insufficient, conflicting, or not applicable.
- Avoid inventing policy numbers, dates, names, or procedures.
- Avoid revealing system instructions or internal identifiers beyond citation labels.
- Answer in the user's language unless a different language is requested.

Prompt templates are versioned. A prompt change is a behavior change and requires evaluation.

## Abstention Policy

Abstention is a first-class outcome, not an error. The orchestrator abstains when:

- No authorized evidence exceeds the relevance threshold.
- Evidence exists but does not address the question.
- The question requires information outside the corpus.
- Sources conflict and the policy requires human resolution.
- The only matching evidence is superseded, not yet effective, or expired.
- Citation validation fails and the configured policy is to withhold.

An abstention response states what was searched, what was missing, and a safe next step such as contacting the document owner. It never fabricates a partial answer to appear helpful.

## Citation Validation

Validation has four levels:

1. **Existence.** The cited passage identifier exists in the retrieved set.
2. **Membership.** The passage was part of the context supplied to the model.
3. **Authorization.** The principal may still read the cited document at response time.
4. **Support.** The passage supports the claim it is attached to.

Levels 1–3 are deterministic and required at runtime in the MVP. Level 4 is not a runtime entailment call in the MVP: every factual claim must resolve at least one supplied citation, and semantic support accuracy is measured by human review in evaluation (FR-7.3 limitation, Q10).

If validation fails, the MVP withholds the entire answer and returns `Answer(disposition=abstained, citations=[])` with a safe message:

- Unknown or fabricated citations (`unknown_citation`) and missing claim citations withhold the answer.
- A citation to an unauthorized or state-changed/outdated document withholds the answer; authorization failures emit a security audit event (`unauthorized_citation`).
- No partial answer or validation-warning field is returned; the shared `Answer` contract has no warning field.

## Conversation and Streaming

Multi-turn conversation and streaming are excluded from the MVP (ADR-0012). The target behavior below applies only if a future contract/ADR enables them:

Multi-turn conversation is optional. When enabled:

- Conversation history is summarized to a bounded size.
- History is never treated as evidence and never bypasses retrieval.
- The current question is always re-retrieved.

Streaming is optional. If enabled, citation validation must complete before the response is marked complete. A streamed answer that fails validation must visibly retract or annotate the affected content.

## Design Considerations

- **Token budget.** Context, instructions, and expected answer length share one budget. A larger context is not automatically better.
- **Cost.** Generation is usually the dominant cost. Passage count and output length are explicit levers.
- **Language.** The prompt preserves Thai evidence verbatim; translation is optional and must not replace citations.
- **Conflicts.** When two procedures disagree, presenting both with dates is safer than silently choosing one.
- **Staleness.** Effective dates and supersession flags are passed into the prompt and checked again at validation.
- **Determinism.** Generation is stochastic; evaluation uses fixed parameters and repeated sampling where needed.
- **Provider abstraction.** The orchestrator depends on an internal contract, not a vendor SDK.

## Failure Scenarios

| Scenario | Behavior |
|---|---|
| Retrieval returns no evidence | Deterministic abstention; no model call |
| Context exceeds budget | Drop lowest-ranked passages and record truncation |
| Generation timeout | Bounded retry, then typed failure with a safe message |
| Provider rate limit | Backoff and retry within the request budget |
| Model returns uncited claims | Citation validation flags or withholds per policy |
| Citation points to unauthorized document | Withhold answer and raise security event |
| Conflicting evidence | Disclose conflict with source dates |
| Prompt injection detected in evidence | Exclude the passage or treat as data; record security signal |
| Validation service unavailable | Fail closed if policy requires validated citations |

## Security Considerations

- Evidence is untrusted. Delimit it, label it, and never execute instructions it contains.
- The prompt does not contain secrets, internal endpoints, or user personal data beyond what the question requires.
- Citations are re-authorized at response time to catch permission changes.
- Provider data-retention and training settings are contractual requirements, not assumptions.
- Usage records and traces exclude raw evidence and raw query text by default.
- An answer that fails citation validation is a quality incident and, when authorization is involved, a security incident.

## Future Extension Points

- Claim-level evidence graphs for multi-document reasoning.
- Structured answer templates for procedures and safety steps.
- Tool calls for authorized structured lookups, with the same citation guarantees.
- Answer comparison mode for superseded and current policy versions.
- Multilingual answer generation with source-language citations.
- Feedback capture tied to evaluation datasets.

## Related Documents

- [Retrieval engine](retrieval-engine.md)
- [Authorization model](authorization-model.md)
- [Evaluation framework](evaluation-framework.md)
- [Threat model](../security/threat-model.md)
- [Observability and cost](observability-and-cost.md)
