# Data Flow

## Purpose

This document describes the five flows that define Aksara's behavior: document ingestion, query execution, authorization, evaluation, and document update or deletion. Each flow names its participants, ordering guarantees, and failure behavior.

The MVP implements the query, authorization, evaluation, and ingestion-core portions of these flows in production modules, exercised with deterministic provider doubles and a disposable PostgreSQL database; deployed asynchronous ingestion (HTTP upload, queue/worker, source storage, sweeps), a durable audit sink, and production evaluation capture remain `Planned`. The MVP narrows these flows per [ADR-0012](../decisions/adr-0012-mvp-scope-and-document-support.md) and the [MVP specifications](../specifications/README.md): no update/delete HTTP endpoints, no per-document ACL/site/tenant fields, no per-request permission cache, and no malware-scan stage are in the MVP; contracts and specifications take precedence where this target design differs.

## 1. Document Ingestion Flow

Ingestion is asynchronous. The submitter receives acceptance only after the document and its metadata are durably stored; retrieval availability follows later.

```mermaid
sequenceDiagram
    autonumber
    actor ADM as Administrator
    participant API as Ingestion API
    participant ST as Document storage
    participant MD as Metadata and ACL store
    participant Q as Processing queue
    participant WK as Processing worker
    participant EM as Embedding service
    participant IX as Search index

    ADM->>API: Submit document and metadata
    API->>API: Authenticate, authorize, validate
    API->>ST: Store immutable source object
    API->>MD: Create document version and ACL snapshot
    API->>Q: Enqueue processing job
    API-->>ADM: Accepted with version ID
    Q->>WK: Deliver job
    WK->>ST: Read source and checksum
    WK->>WK: Extract, normalize, detect language, segment, chunk
    WK->>EM: Embed chunks
    EM-->>WK: Vectors with model metadata
    WK->>IX: Index chunks with document and ACL references
    WK->>MD: Mark version indexed
    WK->>Q: Acknowledge job
```

**Ordering guarantees.**

- Metadata and source content are written before the job is enqueued.
- Chunks are not visible to queries until the version is marked indexed.
- A new version does not automatically replace an old version in retrieval; effective dates and supersession metadata decide which version is active.

**Failure handling.** Jobs are retried with backoff up to a configured limit, then moved to a dead-letter queue. A version that fails validation never becomes retrievable. Processing is idempotent per document version and pipeline version.

## 2. Query Execution Flow

The query path is synchronous from the client's perspective. Stages run in a fixed order, with bounded parallelism where safe.

```mermaid
sequenceDiagram
    autonumber
    actor EMP as Employee
    participant GW as API gateway
    participant IDP as Identity provider
    participant QO as Query orchestration
    participant AZ as Authorization
    participant HR as Hybrid retrieval
    participant IX as Search index
    participant RR as Reranking
    participant RAG as RAG orchestration
    participant LLM as Generation model
    participant CV as Citation validation

    EMP->>GW: Ask a question
    GW->>IDP: Validate identity token
    IDP-->>GW: Claims
    GW->>QO: Query request with principal
    QO->>AZ: Resolve effective permissions
    AZ-->>QO: Authorization scope
    QO->>HR: Retrieve with scope and filters
    HR->>IX: Lexical and dense queries with ACL filter
    IX-->>HR: Authorized candidates
    HR-->>QO: Fused candidate set
    QO->>RR: Rerank candidates
    RR-->>QO: Ranked evidence
    QO->>RAG: Assemble context and answer
    RAG->>LLM: Grounded generation request
    LLM-->>RAG: Draft answer and usage
    RAG->>CV: Validate citations and authorization
    CV-->>RAG: Validated citations or violation
    RAG-->>GW: Answer or abstention
    GW-->>EMP: Response with citations
```

**Stage contracts.**

| Stage | Input | Output | Bound |
|---|---|---|---|
| Authentication | Bearer token | Principal and claims | Provider latency |
| Authorization | Principal, requested action | Effective scope | No per-request decision cache in MVP; JWKS cache <= 300s |
| Query analysis | Question | Normalized query, language, intent hints | Fixed budget |
| Retrieval | Query, scope, filters | Candidate set | Candidate limit |
| Reranking | Query, candidates | Ordered evidence | Latency budget |
| Context assembly | Evidence | Prompt context | Token budget |
| Generation | Prompt, parameters | Draft answer, usage | Provider timeout |
| Citation validation | Answer, evidence | Final answer or violation | Fixed budget |

**Failure behavior.** Authentication failures return `401`; authorization failures return `403` without revealing document existence. Query-embedding failure degrades to lexical-only search with the same filters; reranker failure falls back to RRF order; search service failure returns `503 dependency_unavailable`; never an unfiltered result. Generation failure returns `503 dependency_unavailable` and does not trigger a broader search. Citation validation failure withholds the whole answer as `abstained` with no citations.

## 3. Authorization Flow

Authorization is evaluated at multiple points. The flow below shows the decision path for a document access.

```mermaid
flowchart TD
    REQ["Request with identity token"] --> AUTHN{"Token valid?"}
    AUTHN -->|"No"| DENY1["401 Unauthorized"]
    AUTHN -->|"Yes"| SCOPE["Resolve roles, groups, department"]
    SCOPE --> POLICY{"Document policy allows action?"}
    POLICY -->|"No"| DENY2["Deny and audit"]
    POLICY -->|"Yes"| FILTER["Apply authorization filter to retrieval"]
    FILTER --> RESULT["Authorized candidates"]
    RESULT --> RECHECK{"Re-check at citation time"}
    RECHECK -->|"Allowed"| ALLOW["Return answer and citations"]
    RECHECK -->|"Denied or changed"| DENY3["Withhold evidence and audit"]
```

**Rules.**

- Deny by default; absence of a matching allow rule is a denial.
- Filters are applied inside the search query so unauthorized chunks are not scored, counted, or returned.
- The MVP does not cache authorization decisions or resolved permissions per request; claims are read from the validated token, metadata is fetched fresh, and JWKS keys are cached at most 300 seconds. Citations are re-checked against current metadata before release.
- Denials are audited with the resource identifier and decision reason, but response bodies do not disclose whether the document exists.

The full model is in [../design/authorization-model.md](../design/authorization-model.md) and [security-architecture.md](security-architecture.md).

## 4. Evaluation Flow

Evaluation exercises the same interfaces as production, with pinned inputs and recorded provenance.

```mermaid
flowchart LR
    DS["Golden dataset and corpus snapshot"] --> RUN["Evaluation run"]
    CFG["Configuration under test"] --> RUN
    RUN --> Q["Query API"]
    Q --> R["Retrieval results"]
    Q --> A["Answers and citations"]
    R --> M["Metric computation"]
    A --> M
    M --> CMP["Baseline comparison"]
    CMP --> GATE{"Quality gates pass?"}
    GATE -->|"Yes"| ACCEPT["Record result and permit release"]
    GATE -->|"No"| BLOCK["Block release and report regressions"]
```

**Provenance.** Each run records dataset version, corpus version, code revision, prompt version, embedding model version, reranker version, generation model version, and configuration hash. Results without complete provenance are not comparable and cannot satisfy a gate.

**Security cases.** Unauthorized-access and prompt-injection cases run in the same harness but are reported as separate security results. A single unauthorized retrieval is a hard failure.

## 5. Document Update and Deletion Flow (out of MVP HTTP scope)

Updates produce new versions. Deletion removes content from every derived store and is audited. No HTTP endpoint exposes update, archive, or deletion in the MVP contract (ADR-0012/0013); these are internal/operator semantics and need contract extensions (Q2/Q3, including index removal) before being enabled through the API.

```mermaid
sequenceDiagram
    autonumber
    actor ADM as Administrator
    participant API as Document API
    participant MD as Metadata store
    participant Q as Queue
    participant WK as Worker
    participant ST as Document storage
    participant IX as Search index
    participant AU as Audit log

    ADM->>API: Update or delete document
    API->>MD: Verify ownership and permission
    alt Update
        API->>MD: Create new version and effective date
        API->>Q: Enqueue reprocessing
        Q->>WK: Process new version
        WK->>IX: Index new chunks
        WK->>MD: Mark old version superseded
    else Delete
        API->>MD: Mark version deleted
        API->>Q: Enqueue purge
        Q->>WK: Purge derived content
        WK->>IX: Delete chunks and vectors
        WK->>ST: Delete source object or schedule retention
        WK->>MD: Confirm purge
    end
    API->>AU: Record mutation
    API-->>ADM: Accepted
```

**Consistency requirements.**

- A deleted document must disappear from retrieval before the deletion is reported complete.
- Superseded versions remain stored for audit but are excluded from default retrieval by effective-date policy.
- A deletion request that partially fails is retried and remains open in an operational queue; it is never marked complete while any derived copy remains.
- Index entries carry document and version identifiers so that purge can be exhaustive.

## Related Documents

- [Components](components.md)
- [Security architecture](security-architecture.md)
- [Ingestion pipeline design](../design/ingestion-pipeline.md)
- [Retrieval engine design](../design/retrieval-engine.md)
- [RAG orchestration design](../design/rag-orchestration.md)
