# MVP Contracts and Repository Layout

## Purpose

This directory defines the stable MVP contracts that let ingestion, retrieval, generation, and API work proceed independently. The contracts are `Implemented` as definitions in code and documentation; the runtime components that implement them remain `Planned`.

## Minimal Repository Layout

```text
aksara/
├── docs/contracts/                  Contract documentation and flow diagrams
└── src/aksara/
    ├── api/                         HTTP boundary
    │   ├── errors.py                Error envelope and stable error codes
    │   ├── health.py                Existing health route
    │   └── schemas.py               MVP request and response schemas
    ├── domain/                      Shared domain contracts
    │   ├── enums.py                 Formats, languages, states, classifications
    │   ├── errors.py                Typed domain and provider errors
    │   └── models.py                Document, version, chunk, context, answer, citation
    ├── interfaces/                  Provider-agnostic internal boundaries
    │   ├── chunker.py               TextChunker
    │   ├── embeddings.py            EmbeddingProvider
    │   ├── llm.py                   LLMProvider
    │   ├── parser.py                DocumentParser
    │   ├── repository.py            DocumentRepository
    │   └── search.py                SearchProvider
    ├── config.py, main.py, middleware.py, telemetry.py
    ├── ingestion/                   Planned: ingestion orchestration and worker
    ├── retrieval/                   Planned: query and retrieval orchestration
    ├── generation/                  Planned: RAG orchestration and citation validation
    ├── providers/                   Planned: concrete provider adapters
    └── repositories/                Planned: concrete persistence adapters
```

Implementation packages (`ingestion/`, `retrieval/`, `generation/`, `providers/`, and `repositories/`) are reserved names in the layout but are not created until a component needs them. The MVP intentionally has no tenant package, no complex RBAC layer, and no format beyond PDF and plain text.

## How Components Connect

```text
HTTP request
  -> api routes (Planned) + api schemas/errors
  -> orchestration (Planned)
  -> domain models + interfaces (contracts)
  -> adapter implementations (Planned)
```

- **API layer.** Routes validate requests against `api/schemas.py`, resolve a `UserContext` from the verified identity token, and return either a contract response or the `api/errors.py` envelope. Handlers are not implemented by this contract change.
- **Ingestion path.** An orchestration worker loads a `DocumentVersion` from `DocumentRepository`, calls `DocumentParser`, `TextChunker`, `EmbeddingProvider`, and `SearchProvider`, then updates lifecycle status through `DocumentRepository`.
- **Query path.** Query orchestration passes the question and `UserContext` to `SearchProvider`, builds a `RetrievedContext` from authorized `SearchResult` values, calls `LLMProvider`, and returns an `Answer` carrying validated `Citation` values. Abstention is a normal `Answer` disposition.
- **Provider boundaries.** All vendor SDKs stay behind the protocols in `src/aksara/interfaces/`. Domain and API contract modules import no vendor clients.
- **Single source of truth.** Domain identifiers, enums, and model shapes are defined in `src/aksara/domain/` and reused by API schemas and interface request models.

## Contract Documents

| Document | Contents |
|---|---|
| [Domain models](domain-models.md) | Shared models, enums, field constraints, and invariants |
| [API contracts](api-contracts.md) | Upload, document status, submit question, answer with citations, errors, and validation |
| [Internal interfaces](internal-interfaces.md) | Parser, chunker, embedding, document repository, search, and LLM protocols |
| [Flows](flows.md) | Mermaid diagrams for ingestion and question-request flows |

## Status

| Item | Status |
|---|---|
| Domain models and enums | Implemented as contracts |
| Internal interfaces | Implemented as contracts |
| API schemas and error models | Implemented as contracts |
| API route handlers | Planned |
| Provider and repository adapters | Planned |
| Ingestion, retrieval, and generation orchestration | Planned |

## Related Documents

- [Documentation index](../README.md)
- [Architecture components](../architecture/components.md)
- [Data flow](../architecture/data-flow.md)
- [Coding standards](../development/coding-standards.md)
