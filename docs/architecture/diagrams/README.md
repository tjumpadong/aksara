# Diagram Conventions

## Purpose

Diagrams explain architecture and process intent. This document defines how they are authored, named, and reviewed so that they stay consistent and render correctly on GitHub.

## Format

- Diagrams are written in Mermaid inside Markdown fenced code blocks tagged `mermaid`.
- A diagram appears near the text that explains it, not in a separate gallery.
- Each diagram has a short caption or a preceding sentence stating what it shows.
- The Markdown file is the source of truth. Exported images are not committed unless a diagram cannot be expressed in Mermaid.

## Authoring Rules

1. Use `flowchart` for structure and process, and `sequenceDiagram` for ordered interactions.
2. Give every node a stable, descriptive identifier (`QO`, `RETRIEVAL`) and a human-readable label.
3. Quote labels that contain spaces, punctuation, parentheses, slashes, or colons.
4. Keep labels short. Move detail into the surrounding prose.
5. Do not encode secrets, internal hostnames, customer names, or real endpoints in diagrams.
6. Use consistent names across documents: `API gateway`, `Query orchestration`, `Hybrid retrieval`, `Metadata and ACL store`, `Search and vector index`.
7. Prefer left-to-right (`LR`) for pipelines and top-to-bottom (`TB`) for context and boundaries.
8. Limit each diagram to one idea. Split diagrams that need more than roughly fifteen nodes.
9. Avoid color and styling directives; GitHub themes handle contrast.
10. Do not use HTML labels or raw HTML inside Mermaid blocks.

## Naming

- File-level diagrams live in the document that owns the concept.
- If a standalone diagram file is added, name it `<topic>-<view>.mmd`, for example `ingestion-states.mmd`.
- Link a standalone diagram from the document that explains it.

## Review Checklist

- The diagram renders on GitHub without a syntax error.
- Every node has a meaningful label and no orphan nodes.
- Arrows express direction and dependency correctly.
- The diagram matches the prose and does not imply implemented behavior.
- The diagram does not contradict [components.md](../components.md) or [data-flow.md](../data-flow.md).
- Status language is accurate: planned components are not drawn as deployed infrastructure.

## Diagram Index

| Diagram | Location | Purpose |
|---|---|---|
| System context | [system-overview.md](../system-overview.md) | Actors and system boundary |
| High-level architecture | [README.md](../../../README.md) | Ingestion and query paths with shared data layer |
| Trust boundaries | [security-architecture.md](../security-architecture.md) | Zones and enforcement points |
| Ingestion flow | [data-flow.md](../data-flow.md) | Asynchronous document processing |
| Query flow | [data-flow.md](../data-flow.md) | Synchronous retrieval and answering |
| Authorization flow | [data-flow.md](../data-flow.md) | Decision path and re-checks |
| Evaluation flow | [data-flow.md](../data-flow.md) | Dataset, run, metrics, gate |
| Update and deletion flow | [data-flow.md](../data-flow.md) | Versioning and purge |
| Ingestion states | [../../design/ingestion-pipeline.md](../../design/ingestion-pipeline.md) | Document version state machine |
| Retrieval stages | [../../design/retrieval-engine.md](../../design/retrieval-engine.md) | Candidate generation, fusion, reranking |
| RAG sequence | [../../design/rag-orchestration.md](../../design/rag-orchestration.md) | Context, generation, validation |
| Evaluation layers | [../../evaluation/evaluation-strategy.md](../../evaluation/evaluation-strategy.md) | Quality layers and gates |

## Rendering

GitHub renders Mermaid in Markdown. Local preview requires a Mermaid-capable editor or renderer; the repository does not install one as part of initialization. Syntax is reviewed manually and, once CI exists, will be validated automatically.
