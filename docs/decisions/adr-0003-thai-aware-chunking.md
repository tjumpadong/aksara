# ADR-0003: Thai-Aware Chunking Strategy

## Status

`Accepted`

## Date

`2026-12-16`

## Context

Aksara retrieves passages from Thai, English, and mixed-language PDF and UTF-8 plain-text documents. Thai text is not consistently word-delimited, and citations must let a reviewer locate the passage in a specific document version.

The shared MVP contracts fix the chunk shape in [`DocumentChunk`](../../src/aksara/domain/models.py) and the parser output in [`ParsedDocument`](../../src/aksara/interfaces/parser.py). The parser returns normalized text, optional page records, and an optional document language; it does not return a layout tree. The chunker receives `ChunkingRequest` with `max_tokens` and `overlap_tokens` and must be deterministic.

## Problem

Which deterministic chunking and Thai segmentation configuration should the MVP ingestion pipeline use so that chunks preserve provenance, retrieve well in Thai and English, and keep citation boundaries interpretable?

## Decision Drivers

- Thai segmentation must use the same configuration for indexing and queries.
- Chunk offsets, page numbers, and section paths must be reproducible and stable.
- Chunking must work with `ParsedDocument` as defined by the shared contract.
- Chunks must never span documents, versions, or pages when page data exists.
- Token budgets must be measured with one pinned tokenizer configuration.

## Options Considered

### Option 1: Structure-aware deterministic chunking over normalized text (chosen)

**Description.** Normalize text, split at page boundaries and paragraph/line blocks, detect lightweight section headings, accumulate blocks up to a configured token ceiling, and split only overlong blocks at sentence or whitespace boundaries. Thai lexical processing uses PyThaiNLP with a pinned engine and dictionary version; Unicode normalization is NFC.

**Advantages.** Works within the current `ParsedDocument` contract, produces stable offsets and page attribution, keeps Thai/English text verbatim in `DocumentChunk.text`, and is testable without external services.

**Disadvantages.** Section detection is heuristic because `ParsedDocument` has no layout tree. Table headers cannot be reconstructed reliably from flat text. Very long Thai sentences can split at whitespace rather than semantic clauses.

### Option 2: Fixed-size token windows with overlap

**Description.** Split normalized text into windows of 400–500 tokens with a fixed overlap.

**Advantages.** Simple implementation and predictable chunk sizes.

**Disadvantages.** Splits headings, procedures, and sentences; overlap duplicates citations and distorts retrieval recall; page and section provenance are weaker.

### Option 3: Semantic or model-based boundary detection

**Description.** Use an embedding or LLM to place chunk boundaries.

**Advantages.** Potentially better semantic boundaries.

**Disadvantages.** Adds cost, latency, nondeterminism, and an additional model dependency for the MVP; chunking changes become hard to reproduce.

### Option 4: Defer chunking configuration

**Description.** Keep the design TBD and let implementers choose independently.

**Advantages.** Defers cost.

**Disadvantages.** Ingestion and retrieval can disagree on segmentation and token counts; evaluation cannot compare runs.

## Decision

Adopt Option 1.

### Chunking parameters and rules

| Parameter | MVP value | Notes |
|---|---:|---|
| Tokenizer encoding | `cl100k_base` via a pinned token-count helper | Configurable as `AKSARA_TOKENIZER_ENCODING`; the same encoding computes chunk and context budgets |
| `ChunkingRequest.max_tokens` | `500` | Ceiling for a chunk; orchestration passes the configured value |
| `ChunkingRequest.overlap_tokens` | `0` | No overlap by default; continuation splits inside an overlong block may use the configured overlap |
| Thai segmentation engine | PyThaiNLP `newmm` | Pinned in `AKSARA_THAI_TOKENIZER_ENGINE`; applied to both indexed text and queries by the search adapter |
| Unicode | NFC | Applied before offsets are computed |
| PDF page handling | Chunk never spans a page boundary | `DocumentChunk.page` is the exact one-based page |
| Plain-text page handling | `page = null` | Offsets refer to normalized text |
| Section path | List of detected heading labels, outermost first | Detected only from deterministic line patterns; empty when no heading is detected |
| Chunk ID | `chk_` + first 24 hex characters of SHA-256 over `document_id`, `version_id`, `ordinal`, and chunk text | Deterministic for idempotent upsert; no UUID format assumed by clients |

### Deterministic algorithm

1. Normalize Unicode to NFC, normalize line endings to `\n`, collapse repeated spaces, and trim. Blank lines delimit blocks.
2. Split blocks at page boundaries when `ParsedDocument.pages` is present. The parser contract requires `ParsedDocument.text` to contain page texts in page order; offsets remain offsets into the normalized full text.
3. Detect a section heading only on short lines matching one of: numeric headings (`^[0-9]+(?:\.[0-9]+){0,4}\b`), Thai labels (`^หมวด\b`, `^ข้อ\b`, `^บทที่\b`, `^ส่วนที่\b`), or English labels (`^(SECTION|CHAPTER|ANNEX|APPENDIX)\b`, case-insensitive). Maintain a heading stack by numeric depth; record labels in `section_path`.
4. Accumulate blocks in reading order until adding the next block would exceed `max_tokens`. Flush when the ceiling would be exceeded and the current chunk is non-empty.
5. If one block exceeds `max_tokens`, split it at sentence boundaries (`.`, `!`, `?`, Thai whitespace-delimited clauses, or newline); if a piece still exceeds `max_tokens`, split at whitespace/token boundaries. Only continuation pieces from the same overlong block may use `overlap_tokens`; with the MVP default of `0`, no overlap is emitted.
6. Do not split a line below one token. Merge a trailing chunk into the previous chunk only when both are on the same page, in the same section, and the combined token count is at most `max_tokens`.
7. Compute `start_offset` and `end_offset` as zero-based character offsets into the normalized parsed text. `end_offset` is exclusive and must exceed `start_offset`.
8. Set `language` per chunk by inspecting Thai Unicode letters (`U+0E00`–`U+0E7F`) and Latin letters: Thai only -> `th`, Latin only -> `en`, both -> `mixed`, neither -> declared document language.
9. Set `token_count` from the pinned token counter and `ordinal` from zero in reading order.

### Thai normalization and lexical processing

The chunker preserves the original Thai and English wording in `DocumentChunk.text`; it never translates or transliterates. Thai word segmentation is applied by the search adapter when deriving the lexical field, not written into `DocumentChunk.text`. The adapter uses PyThaiNLP `word_tokenize` with the configured engine (`newmm`) and the same normalization for indexed chunks and queries. Changing the engine, tokenizer encoding, or chunk ceiling is a pipeline configuration change and requires reindexing and re-evaluation.

### Contract limitations

- `ParsedDocument` has no headings, tables, or list-role structure. Section paths are heuristic, and tables are flattened by the parser into reading-order lines (cells separated by ` | `). Table-header-aware chunking is deferred until the parser contract carries layout structure.
- `DocumentChunk.page` is a single page; chunks therefore never cross PDF page boundaries. This may produce shorter chunks near page breaks and is accepted for citation precision.
- `ChunkingRequest` has no separate target-size field; the MVP uses `max_tokens` as the ceiling and does not add a target field to the contract.

## Trade-offs

| Dimension | Accepted cost | Why acceptable |
|---|---|---|
| Retrieval quality | Page and block boundaries can produce short chunks | Precise page citations and deterministic provenance outweigh marginal recall loss; evaluate on golden dataset |
| Security | None directly | Chunk text is data and never instructions |
| Performance | Local token counting and segmentation add worker CPU time | Bounded by document size; no per-chunk model call |
| Cost | No extra model calls during chunking | Embedding cost is proportional to total text |
| Operability | Configuration changes require reindexing | Pipeline version and embedding model are recorded for provenance |
| Complexity | Heuristic heading detection is approximate | Simple deterministic rules; no layout parser dependency in MVP |

## Consequences

### Positive

- Ingestion and retrieval use one pinned Thai segmentation configuration.
- Chunks carry deterministic IDs, exact page attribution, character offsets, and section paths where detectable.
- Idempotent re-delivery produces identical chunks and embeddings.

### Negative

- Chunks cannot represent table header context or rich layout in the MVP.
- Heuristic section paths may be empty for unstructured text.
- Changing chunk size, tokenizer, or segmentation engine requires a re-index and a new dataset baseline.

### Neutral

- Chunk text remains verbatim; lexical normalization is derived in the search adapter.
- PDFs with no extractable text (scanned documents) are rejected by the parser, not chunked.

## Validation

- Unit tests assert determinism over synthetic Thai, English, and mixed PDF/TXT fixtures: identical input produces identical chunk IDs, offsets, token counts, and ordering.
- Tests assert no chunk spans a document, version, or page, and every `DocumentChunk` passes the shared model validator.
- Golden-dataset retrieval evaluation measures Recall@5 and MRR@10 with the chosen tokenizer, `max_tokens`, and segmentation engine.
- Reopen this decision if retrieval Recall@5 or MRR@10 misses the acceptance criteria after tuning, if chunk review shows citations are not readable, or if adoption of structured layout extraction requires a parser-contract change.

## Implementation Notes

- The chunking implementation belongs behind `TextChunker` (`src/aksara/interfaces/chunker.py`); no vendor SDK is imported by the chunker.
- The search adapter must keep the Thai tokenizer engine/dictionary version in the index configuration metadata and reject a query when the configured version differs from the index metadata.
- Existing requirement conflicts are recorded in [MVP decision summary](mvp-decision-summary.md#contract-conflicts-and-gaps) and [open questions](open-questions.md).

## References

- [Shared domain models](../contracts/domain-models.md)
- [Internal interfaces](../contracts/internal-interfaces.md)
- [Ingestion pipeline design](../design/ingestion-pipeline.md)
- [Retrieval engine design](../design/retrieval-engine.md)
- [ADR-0011](adr-0011-azure-technology-stack.md)
- [ADR-0013](adr-0013-ingestion-lifecycle-and-metadata.md)
