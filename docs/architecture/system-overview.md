# System Overview

## Purpose

This document defines the system boundary, external actors, and major responsibilities of Aksara. It is the entry point for readers who need the whole picture before diving into components and flows.

## System Boundary

Aksara is a knowledge intelligence platform that sits between an enterprise document estate and its employees. Inside the boundary:

- Document ingestion, processing, embedding, and indexing.
- Document metadata, versioning, and access-control metadata.
- Query analysis, hybrid retrieval, reranking, and context assembly.
- Grounded answer generation and citation validation.
- Identity integration and policy enforcement.
- Evaluation, observability, and audit.

Outside the boundary:

- The enterprise identity provider, which authenticates users and issues tokens.
- Source systems that hold original documents (content management, file shares, HR systems).
- External model providers, if a managed LLM or embedding service is selected.
- The enterprise network, endpoint devices, and browsers used by employees.
- Downstream ticketing or messaging systems that may later consume answers.

Aksara does not own the source of truth for documents. It maintains derived representations (extracted text, chunks, embeddings, indexes) that must be rebuildable from source and metadata.

## External Actors

| Actor | Interaction | Trust level |
|---|---|---|
| Employee | Asks questions, reads answers and citations | Authenticated, authorized per document policy |
| Knowledge administrator | Uploads, updates, archives, and deletes documents; manages metadata | Authenticated, privileged for corpus operations |
| Security administrator | Manages classification rules and access policy; reviews audit events | Authenticated, privileged for policy operations |
| Platform operator | Monitors health, manages incidents, performs deployments | Authenticated, infrastructure-scoped access |
| Evaluator | Runs benchmarks, reviews quality, approves releases | Authenticated, access to evaluation datasets and reports |
| Identity provider | Issues and validates identity tokens | Trusted external service |
| Model provider | Produces embeddings and generated text | Trusted by contract, not by content |
| Source document system | Supplies documents and metadata | Trusted for content integrity, validated on ingest |

## System Context

```mermaid
flowchart TB
    EMP["Employee"]
    ADM["Knowledge administrator"]
    SEC["Security administrator"]
    OPS["Platform operator"]
    IDP["Enterprise identity provider"]
    SRC["Source document systems"]
    LLM["Model providers"]
    AK["Aksara platform"]
    AUD["Audit and monitoring consumers"]

    EMP -->|"question, feedback"| AK
    ADM -->|"documents, metadata, ACL"| AK
    SEC -->|"policy, review"| AK
    OPS -->|"operations"| AK
    AK -->|"authentication"| IDP
    SRC -->|"documents"| AK
    AK -->|"embedding, generation"| LLM
    AK -->|"audit events, telemetry"| AUD
```

The diagram shows logical interactions. Network placement, private connectivity, and provider residency are deployment decisions recorded in future ADRs.

## Main Responsibilities

| Responsibility | Description | Owner component |
|---|---|---|
| Corpus management | Register documents, track versions and effective dates, archive and delete | Ingestion and metadata services |
| Content processing | Extract text and structure, detect language, segment Thai, chunk with provenance | Processing service |
| Semantic representation | Generate embeddings for chunks and queries | Embedding service |
| Retrieval | Produce authorized lexical and dense candidates, fuse and rerank | Retrieval engine |
| Answering | Compose context, generate grounded answers, abstain when evidence is insufficient | RAG orchestration |
| Traceability | Attach and validate citations; expose source passages to authorized users | Citation validation |
| Access control | Resolve identity, evaluate policy, filter results, audit decisions | Authorization service |
| Quality measurement | Run offline and regression evaluations against versioned datasets | Evaluation harness |
| Operations | Emit traces, metrics, logs, and cost data; support incident response | Observability pipeline |

## Runtime View

Two runtime paths share the same data and policy layer.

**Ingestion path.** An administrator registers a document or a source sync discovers one. The document is validated, stored, queued, processed, embedded, and indexed. Metadata and ACLs are written before the document becomes retrievable. The path is asynchronous: each stage acknowledges work and persists progress so that retries are safe.

**Query path.** An authenticated employee submits a question. The query is analyzed, authorized, and executed against the index with an authorization filter. Candidates are fused and reranked. Context is assembled within a token budget. Generation produces an answer or an abstention. Citations are validated against the retrieved evidence. The response and an audit record are returned.

The two paths meet at the index and the metadata store. Index writes are derived and replayable; metadata writes are authoritative.

## Data View

| Data class | Examples | System of record | Retention intent |
|---|---|---|---|
| Source documents | Policies, manuals, SOPs | Document storage | Per enterprise retention policy |
| Extracted content | Normalized text, tables, headings | Derived store | Rebuildable; follows source retention |
| Chunk metadata | Document ID, version, section, page, ACL snapshot | Metadata store | Follows document lifecycle |
| Embeddings and index | Vectors, lexical terms | Search index | Rebuildable; deleted with document |
| Identity and policy | Subjects, roles, document ACLs | Metadata store / identity provider | Per policy and audit requirements |
| Audit events | Query, authorization, mutation records | Audit log | Per compliance policy |
| Telemetry | Traces, metrics, logs | Observability backend | Short, privacy-constrained |
| Evaluation data | Golden queries, judgments, run results | Evaluation store | Versioned, long-lived |

## Constraints and Assumptions

- Documents may be Thai, English, or mixed within a single file.
- Some documents contain tables, headings, and procedure numbering that must survive chunking.
- Document permissions can change independently of document content; stale permission copies are a correctness risk.
- The generation provider may be unavailable, rate-limited, or costly; the system must degrade predictably.
- Retrieved documents are untrusted input and may contain prompt injection attempts.
- The platform must be operable by a small team; complexity must be justified by a requirement.

## Accepted Decisions and Remaining Open Items

The platform decisions that shape this overview are accepted:

- Platform stack, search backend, queue/worker architecture, observability, and deployment foundation in [ADR-0011](../decisions/adr-0011-azure-technology-stack.md).
- Thai-aware chunking, hybrid retrieval, reranking, authorization policy, and evaluation harness in [ADR-0003](../decisions/adr-0003-thai-aware-chunking.md), [ADR-0004](../decisions/adr-0004-hybrid-retrieval.md), [ADR-0005](../decisions/adr-0005-reranking-approach.md), [ADR-0007](../decisions/adr-0007-document-authorization.md), and [ADR-0008](../decisions/adr-0008-evaluation-framework.md).
- MVP scope, ingestion lifecycle, RAG/citations, and security baseline in [ADR-0012](../decisions/adr-0012-mvp-scope-and-document-support.md) through [ADR-0015](../decisions/adr-0015-mvp-security-baseline.md).

Remaining items are model/quality validation, production hardening, and future contract extensions in [Open Questions](../decisions/open-questions.md). The MVP narrows this target view per [MVP scope specification](../specifications/mvp-scope.md).

## Related Documents

- [Components](components.md)
- [Data flow](data-flow.md)
- [Security architecture](security-architecture.md)
- [Functional requirements](../requirements/functional-requirements.md)
