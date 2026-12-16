import asyncio

import psycopg
import pytest
from psycopg.rows import dict_row

from aksara.repositories.migrate import apply_migrations, rollback_last_migration


def _table_names(database_url: str) -> set[str]:
    with psycopg.connect(database_url, row_factory=dict_row) as connection:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name IN "
            "('documents', 'document_versions', 'document_chunks', 'schema_migrations')"
        )
        rows = cursor.fetchall()
        return {row["table_name"] for row in rows}


def _applied_versions(database_url: str) -> set[str]:
    with psycopg.connect(database_url, row_factory=dict_row) as connection:
        cursor = connection.cursor()
        cursor.execute("SELECT version FROM schema_migrations")
        rows = cursor.fetchall()
        return {row["version"] for row in rows}


def test_apply_migrations_creates_schema_and_is_idempotent(database_url: str) -> None:
    async def run() -> list[str]:
        connection = await psycopg.AsyncConnection.connect(database_url)
        try:
            while await rollback_last_migration(connection) is not None:
                continue
            first = await apply_migrations(connection)
            second = await apply_migrations(connection)
            return first + second
        finally:
            await connection.close()

    applied = asyncio.run(run())

    assert applied == ["0001_initial"]
    tables = _table_names(database_url)
    assert {"documents", "document_versions", "document_chunks"} <= tables
    assert _applied_versions(database_url) == {"0001_initial"}


def test_rollback_last_migration_drops_the_schema_and_can_be_reapplied(
    database_url: str,
) -> None:
    async def run() -> list[str]:
        connection = await psycopg.AsyncConnection.connect(database_url)
        try:
            version = await rollback_last_migration(connection)
            reapplied = await apply_migrations(connection)
            return [version or "", *reapplied]
        finally:
            await connection.close()

    results = asyncio.run(run())

    assert results == ["0001_initial", "0001_initial"]
    assert _applied_versions(database_url) == {"0001_initial"}
    assert {"documents", "document_versions", "document_chunks"} <= _table_names(database_url)

    async def rollback_only() -> None:
        connection = await psycopg.AsyncConnection.connect(database_url)
        try:
            await rollback_last_migration(connection)
        finally:
            await connection.close()

    asyncio.run(rollback_only())
    tables = _table_names(database_url)
    assert "documents" not in tables
    assert "document_versions" not in tables
    assert "document_chunks" not in tables
    assert _applied_versions(database_url) == set()

    async def reapply() -> list[str]:
        connection = await psycopg.AsyncConnection.connect(database_url)
        try:
            return await apply_migrations(connection)
        finally:
            await connection.close()

    assert asyncio.run(reapply()) == ["0001_initial"]


def test_migration_tables_enforce_contract_invariants(database_url: str) -> None:
    invalid_status = (
        "INSERT INTO documents (document_id, title, owner, department, classification, "
        "language, effective_from, effective_to, source_reference, latest_version, "
        "latest_version_id, created_at, updated_at) "
        "VALUES ('doc-invalid', 'Invalid', 'owner', 'ops', 'Public', 'th', "
        "'2026-01-01', NULL, 'ref', 1, 'ver-invalid', now(), now())"
    )

    with (
        pytest.raises(psycopg.errors.CheckViolation),
        psycopg.connect(database_url) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(invalid_status)

    invalid_chunk = (
        "INSERT INTO documents (document_id, title, owner, department, classification, "
        "language, effective_from, effective_to, source_reference, latest_version, "
        "latest_version_id, created_at, updated_at) "
        "VALUES ('doc-invalid', 'Invalid', 'owner', 'ops', 'Internal', 'th', "
        "'2026-01-01', NULL, 'ref', 1, 'ver-invalid', now(), now())"
    )
    with psycopg.connect(database_url) as connection, connection.cursor() as cursor:
        cursor.execute(invalid_chunk)

    bad_chunk = (
        "INSERT INTO document_chunks (chunk_id, document_id, version_id, version, "
        "ordinal, text, language, section_path, page, start_offset, end_offset, "
        "token_count, pipeline_version) "
        "VALUES ('chunk-invalid', 'doc-other', 'ver-invalid', 1, 0, 'text', 'th', "
        "'[]'::jsonb, 1, 0, 4, 1, 'mvp-1')"
    )

    with (
        pytest.raises(psycopg.errors.ForeignKeyViolation),
        psycopg.connect(database_url) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(bad_chunk)
