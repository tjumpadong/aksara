# Contract-Level Flows

## Purpose

These diagrams show how the MVP contracts connect during ingestion and question answering. They describe intended interactions, not deployed infrastructure; the query, status, health, readiness, ingestion-core, evaluation, and repository paths are implemented in production modules with deterministic provider doubles, while HTTP upload, worker/queue, source storage, and production capture remain `Planned`.

## Ingestion Flow

Documents are accepted synchronously and processed asynchronously.

```mermaid
sequenceDiagram
    autonumber
    actor ADMIN as Administrator
    participant API as Upload and status API
    participant REPO as Document repository
    participant WORKER as Ingestion worker
    participant PARSER as Document parser
    participant CHUNKER as Text chunker
    participant EMBED as Embedding provider
    participant SEARCH as Search provider

    ADMIN->>API: POST /api/v1/documents (file and metadata)
    API->>API: Validate request and metadata
    API->>REPO: create_document(Document, DocumentVersion)
    REPO-->>API: Version stored with status stored
    API-->>ADMIN: 202 DocumentUploadResponse
    WORKER->>REPO: Load stored version
    WORKER->>PARSER: parse(ParseRequest)
    PARSER-->>WORKER: ParsedDocument
    WORKER->>CHUNKER: chunk(ChunkingRequest)
    CHUNKER-->>WORKER: DocumentChunk list
    WORKER->>EMBED: embed(chunk texts)
    EMBED-->>WORKER: EmbeddingResult
    WORKER->>SEARCH: index_chunks(IndexedChunk records)
    WORKER->>REPO: update_version_status(indexed, active)
    ADMIN->>API: GET /api/v1/documents/:document_id
    API->>REPO: get_latest_version(document_id)
    REPO-->>API: DocumentVersion
    API-->>ADMIN: 200 DocumentStatusResponse
```

## Question Request Flow

The query path is synchronous from the caller's perspective and returns either an answered or abstained `Answer`.

```mermaid
sequenceDiagram
    autonumber
    actor USER as User
    participant API as Question API
    participant QUERY as Query orchestration
    participant SEARCH as Search provider
    participant LLM as LLM provider

    USER->>API: POST /api/v1/questions (QuestionRequest)
    API->>API: Resolve UserContext from verified token
    API->>QUERY: Submit question and UserContext
    QUERY->>SEARCH: search(SearchQuery)
    SEARCH-->>QUERY: Authorized SearchResult list
    alt No sufficient evidence
        QUERY-->>API: Answer with disposition abstained
    else Sufficient evidence
        QUERY->>QUERY: Build RetrievedContext within token budget
        QUERY->>LLM: generate(LLMRequest)
        LLM-->>QUERY: LLMResponse
        QUERY->>QUERY: Validate citations and authorization
        QUERY-->>API: Answer with validated Citations
    end
    API-->>USER: 200 Answer
```

## Contract Touchpoints

| Step | Contract used |
|---|---|
| Upload validation | `DocumentMetadata`, `DocumentUploadResponse`, `ErrorResponse` |
| Document and version persistence | `Document`, `DocumentVersion`, `DocumentRepository` |
| Text extraction | `ParseRequest`, `ParsedDocument`, `DocumentParser` |
| Chunking | `ChunkingRequest`, `DocumentChunk`, `TextChunker` |
| Embedding | `EmbeddingResult`, `EmbeddingProvider` |
| Indexing and retrieval | `IndexedChunk`, `SearchQuery`, `SearchResult`, `SearchProvider` |
| Status lookup | `DocumentStatusResponse`, `DocumentRepository` |
| Answer generation | `RetrievedContext`, `LLMRequest`, `LLMResponse`, `LLMProvider` |
| Final response | `Answer`, `Citation` |
