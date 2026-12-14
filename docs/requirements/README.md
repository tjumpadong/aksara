# Requirements Documentation

## Purpose

This section defines why Aksara exists, what it must do, and how success will be judged. It is the reference for architecture and design decisions, and the basis for the evaluation plan.

## Documents

| Document | Purpose |
|---|---|
| [Problem statement](problem-statement.md) | The enterprise failures Aksara is designed to address |
| [Objectives and success metrics](objectives-and-success-metrics.md) | Goals, proposed targets, and measurement methods |
| [Functional requirements](functional-requirements.md) | Numbered capabilities with acceptance criteria |
| [Non-functional requirements](non-functional-requirements.md) | Security, reliability, performance, and operational qualities |

## Requirement Structure

- Functional requirements use identifiers `FR-<group>.<n>`, for example `FR-4.2`.
- Non-functional requirements use `NFR-<group>.<n>`, for example `NFR-1.3`.
- Every requirement states an acceptance criterion that can be verified.
- Target values are proposals. They are not commitments until validated against a baseline and approved through an ADR or decision record.
- Requirements describe intended behavior. Their status reflects implementation, not documentation.

## Status Labels

| Label | Meaning in this section |
|---|---|
| `Planned` | Accepted as required for the product; not implemented |
| `TBD` | Needs clarification, research, or a decision |
| `Implemented` | Delivered and verifiable in the repository |
| `Deprecated` | No longer required; retained for history |

At the time of repository initialization, all product requirements are `Planned` or `TBD`. No application code exists.

## Change Control

- A change to a target metric requires an update to [objectives-and-success-metrics.md](objectives-and-success-metrics.md) and, if it alters system behavior, an ADR.
- A new functional requirement must name its acceptance criterion and its evaluation impact.
- Requirements are removed only when they are marked `Deprecated` with a reason and a replacement reference.
- Security requirements are reviewed with the threat model in [../security/threat-model.md](../security/threat-model.md).

## Related Documents

- [Architecture overview](../architecture/README.md)
- [Evaluation strategy](../evaluation/evaluation-strategy.md)
- [Roadmap](../roadmap/README.md)
