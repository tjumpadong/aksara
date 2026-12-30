"""PostgreSQL connection and connectivity helpers."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import psycopg
from psycopg import AsyncConnection
from psycopg.rows import dict_row

from aksara.config import ConfigurationError, Settings, require_database_url
from aksara.domain.errors import DocumentRepositoryError

CONNECT_TIMEOUT_SECONDS = 5


class PostgresDatabase:
    """Open short-lived PostgreSQL connections for repository operations."""

    def __init__(self, database_url: str) -> None:
        if not database_url.strip():
            raise ConfigurationError("DATABASE_URL")
        self._database_url = database_url

    @classmethod
    def from_settings(cls, settings: Settings) -> "PostgresDatabase":
        return cls(require_database_url(settings))

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        try:
            conn = await AsyncConnection.connect(
                self._database_url,
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
                row_factory=dict_row,
            )
        except psycopg.Error as exc:
            raise DocumentRepositoryError("PostgreSQL connection failed") from exc
        try:
            yield conn
        finally:
            await conn.close()

    async def ping(self) -> None:
        async with self.connection() as conn:
            try:
                await conn.execute("SELECT 1")
            except psycopg.Error as exc:
                raise DocumentRepositoryError("PostgreSQL readiness check failed") from exc
