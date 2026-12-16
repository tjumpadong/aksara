CREATE TABLE documents (
    document_id TEXT PRIMARY KEY CHECK (char_length(document_id) BETWEEN 1 AND 128),
    title TEXT NOT NULL CHECK (char_length(title) BETWEEN 1 AND 500),
    owner TEXT NOT NULL CHECK (char_length(owner) BETWEEN 1 AND 200),
    department TEXT NOT NULL CHECK (char_length(department) BETWEEN 1 AND 200),
    classification TEXT NOT NULL CHECK (classification IN ('Internal', 'Confidential', 'Restricted')),
    language TEXT NOT NULL CHECK (language IN ('th', 'en', 'mixed')),
    effective_from DATE NOT NULL,
    effective_to DATE,
    source_reference TEXT NOT NULL CHECK (char_length(source_reference) BETWEEN 1 AND 1000),
    latest_version INTEGER NOT NULL CHECK (latest_version >= 1),
    latest_version_id TEXT NOT NULL CHECK (char_length(latest_version_id) BETWEEN 1 AND 128),
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    CHECK (effective_to IS NULL OR effective_to >= effective_from)
);

CREATE TABLE document_versions (
    version_id TEXT PRIMARY KEY CHECK (char_length(version_id) BETWEEN 1 AND 128),
    document_id TEXT NOT NULL REFERENCES documents (document_id) ON DELETE CASCADE,
    version INTEGER NOT NULL CHECK (version >= 1),
    status TEXT NOT NULL CHECK (
        status IN (
            'received',
            'rejected',
            'stored',
            'processing',
            'retry_pending',
            'failed',
            'indexed',
            'active',
            'superseded',
            'archived',
            'deletion_requested',
            'purged'
        )
    ),
    title TEXT NOT NULL CHECK (char_length(title) BETWEEN 1 AND 500),
    owner TEXT NOT NULL CHECK (char_length(owner) BETWEEN 1 AND 200),
    department TEXT NOT NULL CHECK (char_length(department) BETWEEN 1 AND 200),
    classification TEXT NOT NULL CHECK (classification IN ('Internal', 'Confidential', 'Restricted')),
    language TEXT NOT NULL CHECK (language IN ('th', 'en', 'mixed')),
    effective_from DATE NOT NULL,
    effective_to DATE,
    source_reference TEXT NOT NULL CHECK (char_length(source_reference) BETWEEN 1 AND 1000),
    format TEXT NOT NULL CHECK (format IN ('pdf', 'txt')),
    media_type TEXT NOT NULL CHECK (char_length(media_type) BETWEEN 1 AND 100),
    original_filename TEXT NOT NULL CHECK (char_length(original_filename) BETWEEN 1 AND 512),
    size_bytes BIGINT NOT NULL CHECK (size_bytes >= 0),
    content_hash TEXT NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    created_at TIMESTAMPTZ NOT NULL,
    indexed_at TIMESTAMPTZ,
    failure_code TEXT CHECK (
        failure_code IS NULL OR char_length(failure_code) BETWEEN 1 AND 64
    ),
    failure_message TEXT CHECK (
        failure_message IS NULL OR char_length(failure_message) BETWEEN 1 AND 500
    ),
    UNIQUE (document_id, version),
    UNIQUE (version_id, document_id),
    CHECK (effective_to IS NULL OR effective_to >= effective_from),
    CHECK ((failure_code IS NULL) = (failure_message IS NULL))
);

CREATE INDEX document_versions_status_idx ON document_versions (status);
CREATE INDEX document_versions_document_id_idx ON document_versions (document_id, version DESC);

CREATE TABLE document_chunks (
    chunk_id TEXT PRIMARY KEY CHECK (char_length(chunk_id) BETWEEN 1 AND 128),
    document_id TEXT NOT NULL CHECK (char_length(document_id) BETWEEN 1 AND 128),
    version_id TEXT NOT NULL CHECK (char_length(version_id) BETWEEN 1 AND 128),
    version INTEGER NOT NULL CHECK (version >= 1),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    text TEXT NOT NULL CHECK (char_length(text) >= 1),
    language TEXT NOT NULL CHECK (language IN ('th', 'en', 'mixed')),
    section_path JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(section_path) = 'array'),
    page INTEGER CHECK (page IS NULL OR page >= 1),
    start_offset INTEGER NOT NULL CHECK (start_offset >= 0),
    end_offset INTEGER NOT NULL CHECK (end_offset > start_offset),
    token_count INTEGER NOT NULL CHECK (token_count >= 1),
    pipeline_version TEXT NOT NULL CHECK (char_length(pipeline_version) BETWEEN 1 AND 64),
    UNIQUE (version_id, ordinal),
    FOREIGN KEY (version_id, document_id)
        REFERENCES document_versions (version_id, document_id)
        ON DELETE CASCADE
);

CREATE INDEX document_chunks_document_id_idx ON document_chunks (document_id);
