# Problem Statement

## Purpose

This document explains the enterprise knowledge failures that motivate Aksara, the cost of those failures, and the boundaries of the problem the platform intends to solve.

## Context

The initial business context is **Varnethara Group**, a Thai transportation and energy enterprise. It operates urban rail stations, intercity terminals, and fuel-handling facilities. Its workforce is bilingual: Thai is the working language for most operational staff, while engineering, safety, and vendor documentation is frequently written in English. Some documents mix both languages in the same section.

The organization and its documents are fictional, created for this project. See the [repository disclaimer](../../README.md#disclaimer).

The document estate includes:

- HR policies and employee handbooks.
- Station operation manuals.
- Standard operating procedures.
- Fuel handling and safety regulations.
- Emergency response procedures.
- Equipment maintenance documentation.

These documents are revised on different schedules, owned by different departments, and restricted to different audiences. None of these conditions is unusual. Together they make reliable self-service knowledge hard.

## Problem 1: Knowledge Fragmentation

Authoritative information is spread across file shares, content management systems, intranets, and personal archives. Employees do not know which repository is current, and search tools index file names better than content.

The practical result is a dependency on colleagues. A station supervisor asks a senior operator which procedure applies during a fuel delivery; an HR coordinator asks a peer which version of a leave policy is in force. Answers are fast but unauditable, and they disappear when the person leaves.

**What a solution must change.** Retrieve from a governed corpus rather than from wherever a file happens to live, and make the source of every answer visible.

## Problem 2: Multilingual Retrieval Difficulty

Thai text does not use consistent word delimiters. Technical vocabulary is often English or a transliteration, and the same concept may appear as Thai prose in one document and as an English heading in another. Keyword search fails when the query and document use different surface forms. Embeddings trained primarily on English may underperform on Thai operational language.

A query such as "ขั้นตอนการตรวจสอบถังน้ำมันก่อนรับน้ำมัน" (fuel tank inspection before receiving fuel) may need to match a document section titled "Fuel receiving checklist" with Thai annotations. A purely lexical system will miss it; a purely semantic system may miss the exact procedure identifier.

**What a solution must change.** Combine Thai-aware processing, lexical retrieval, and multilingual semantic retrieval, and evaluate each language stratum separately.

## Problem 3: Document Version Inconsistency

Policies and procedures are revised, superseded, and locally adapted. File names carry dates inconsistently. A document may be approved but not yet effective, or effective but not yet distributed. Without effective-date and version metadata, a retrieval system can cite an obsolete emergency procedure with full confidence.

**What a solution must change.** Treat documents as versioned records with effective dates, supersession links, and explicit lifecycle states; exclude non-effective versions from default retrieval; surface version and effective date in citations.

## Problem 4: Lack of Answer Traceability

Chat-style assistants produce fluent answers that cannot be audited. In safety, HR, and compliance contexts, an answer without a verifiable source is not actionable. Reviewers need to open the exact passage, confirm its version, and see why the system selected it.

**What a solution must change.** Require citations for supported claims, validate those citations against retrieved evidence, and present enough context for a human to verify the answer quickly.

## Problem 5: Access Control Challenges

Document permissions are not uniform. HR policies may be restricted to certain departments; fuel-handling procedures may be limited to certified staff at specific sites; incident reports may be confidential. A retrieval system that ignores permissions becomes a data leak, and one that applies permissions only after retrieval can leak information through counts, scores, snippets, or citations.

Permission changes also happen independently of content. A user may lose access between the moment a document is indexed and the moment it is cited.

**What a solution must change.** Enforce authorization inside retrieval and again at citation time, deny by default, avoid disclosing the existence of inaccessible documents, and audit every decision.

## Problem 6: AI Reliability and Cost Challenges

Language models can hallucinate, over-answer, and follow instructions embedded in retrieved text. They also cost money and add latency. Without measurement, teams cannot tell whether a change improved quality or merely changed its style. Without budgets, a single pathological query can consume a disproportionate share of the operating cost.

**What a solution must change.** Constrain generation to retrieved evidence, support explicit abstention, validate citations, evaluate quality against a versioned dataset, and attribute latency and cost per request and per stage.

## Scope Boundaries

In scope:

- Document ingestion and lifecycle for a governed enterprise corpus.
- Thai-English retrieval, reranking, grounded answering, and citations.
- Document-level authorization and auditability.
- Evaluation, observability, and cost measurement.

Out of scope for the initial product:

- Authoring or editing documents inside Aksara.
- Replacing the enterprise identity provider or content management system.
- Real-time collaboration, chat, or workflow automation.
- Guaranteeing legal or regulatory compliance on the enterprise's behalf.
- General-purpose web search or question answering outside the corpus.

## Success Condition

The problem is solved when an employee can ask a natural question in Thai, English, or a mixture, receive a correct and grounded answer limited to documents they are allowed to see, open every cited source, and trust that the system will say "I do not have enough evidence" when that is the honest answer. The evaluation framework in [../evaluation/evaluation-strategy.md](../evaluation/evaluation-strategy.md) defines how that condition is measured.

## Related Documents

- [Objectives and success metrics](objectives-and-success-metrics.md)
- [Functional requirements](functional-requirements.md)
- [Threat model](../security/threat-model.md)
