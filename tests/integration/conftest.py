import asyncio
import os
from collections.abc import Iterator

import psycopg
import pytest
from psycopg.rows import dict_row

from aksara.repositories.database import PostgresDatabase
from aksara.repositories.migrate import apply_migrations

TEST_DATABASE_URL_VARIABLE = "AKSARA_TEST_DATABASE_URL"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    value = os.environ.get(TEST_DATABASE_URL_VARIABLE, "").strip()
    if not value:
        pytest.skip(f"set {TEST_DATABASE_URL_VARIABLE} to a disposable PostgreSQL database")
    yield value


@pytest.fixture
def migrated_database(database_url: str) -> Iterator[PostgresDatabase]:
    async def run() -> None:
        connection = await psycopg.AsyncConnection.connect(database_url)
        try:
            await apply_migrations(connection)
        finally:
            await connection.close()

    asyncio.run(run())
    with (
        psycopg.connect(database_url, row_factory=dict_row) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute("DELETE FROM document_chunks")
        cursor.execute("DELETE FROM document_versions")
        cursor.execute("DELETE FROM documents")
    yield PostgresDatabase(database_url)
