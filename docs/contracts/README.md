# MVP Contracts and Repository Layout

## Purpose

This directory defines the stable MVP contracts that let ingestion, retrieval, generation, and API work proceed independently. The contracts are `Implemented` as definitions in code and documentation; MVP runtime components in `src/aksara/` implement the question, status, health/readiness, ingestion-core, retrieval, generation, PostgreSQL, evaluation, and observability paths. The HTTP upload route, production composition root, ingestion worker/queue, source blob storage, idempotency store, lifecycle sweeps, and production evaluation capture remain `Planned`.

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
    ├── ingestion/                   Implemented: intake, parsing, chunking, embeddings batch, lifecycle pipeline (worker/queue Planned)
    ├── retrieval/                   Implemented: normalization, filters, mapping, ranking, orchestration
    ├── generation/                  Implemented: RAG orchestration, prompts, citations, abstention
    ├── providers/                   Implemented: Azure OpenAI and Azure AI Search adapters (tested with doubles)
    └── repositories/                Implemented: PostgreSQL repositories and migrations
```

Implementation packages exist for the implemented MVP components. The MVP intentionally has no tenant package, no complex RBAC layer, and no format beyond PDF and plain text.

## How Components Connect

```text
HTTP request
  -> api routes (questions/status/health/ready implemented; upload Planned) + api schemas/errors
  -> orchestration (RAG/retrieval/ingestion implemented; production composition root Planned)
  -> domain models + interfaces (contracts)
  -> adapter implementations (PostgreSQL and Azure providers implemented; blob/queue Planned)
```

- **API layer.** Routes validate requests against `api/schemas.py`, resolve a `UserContext` from the verified identity token, and return either a contract response or the `api/errors.py` envelope. Question, document status, health, and readiness handlers are implemented; the upload handler is `Planned`.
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
| API route handlers | Implemented: questions, document status, health, readiness; upload `Planned` |
| Provider and repository adapters | Implemented: PostgreSQL repositories and Azure OpenAI/AI Search adapters (tested with doubles); blob and queue adapters `Planned` |
| Ingestion, retrieval, and generation orchestration | Implemented in Python modules; ingestion worker/queue and production composition root `Planned` |

## Related Documents

- [Documentation index](../README.md)
- [Architecture components](../architecture/components.md)
- [Data flow](../architecture/data-flow.md)
- [Coding standards](../development/coding-standards.md)
