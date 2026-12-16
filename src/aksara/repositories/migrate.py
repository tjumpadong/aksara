import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg import AsyncConnection
from psycopg.rows import tuple_row

from aksara.config import ConfigurationError, get_settings, require_database_url

MIGRATIONS_DIR = Path(__file__).with_name("migrations")
MIGRATION_ADVISORY_LOCK_ID = 7_482_931_001
_CONNECT_TIMEOUT_SECONDS = 5
_MIGRATIONS_TABLE_SQL = (
    "CREATE TABLE IF NOT EXISTS schema_migrations ("
    "version TEXT PRIMARY KEY, "
    "applied_at TIMESTAMPTZ NOT NULL DEFAULT now()"
    ")"
)


@dataclass(frozen=True)
class Migration:
    version: str
    upgrade_sql: str
    downgrade_sql: str


def load_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    paths = sorted(path for path in directory.glob("*.sql") if not path.name.endswith(".down.sql"))
    migrations: list[Migration] = []
    for path in paths:
        downgrade_path = directory / f"{path.stem}.down.sql"
        if not downgrade_path.is_file():
            raise RuntimeError(f"missing down migration for {path.name}")
        migrations.append(
            Migration(
                version=path.stem,
                upgrade_sql=path.read_text(encoding="utf-8"),
                downgrade_sql=downgrade_path.read_text(encoding="utf-8"),
            )
        )
    return migrations


async def apply_migrations(
    connection: AsyncConnection[Any],
    migrations: Sequence[Migration] | None = None,
) -> list[str]:
    loaded = list(migrations) if migrations is not None else load_migrations()
    applied: list[str] = []
    async with connection.transaction():
        await connection.execute(
            "SELECT pg_advisory_xact_lock(%s)",
            (MIGRATION_ADVISORY_LOCK_ID,),
        )
        await connection.execute(_MIGRATIONS_TABLE_SQL)
        cursor = connection.cursor(row_factory=tuple_row)
        try:
            await cursor.execute("SELECT version FROM schema_migrations ORDER BY version ASC")
            rows = await cursor.fetchall()
            existing = {str(row[0]) for row in rows}
            for migration in loaded:
                if migration.version in existing:
                    continue
                await cursor.execute(migration.upgrade_sql)
                await cursor.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s)",
                    (migration.version,),
                )
                applied.append(migration.version)
        finally:
            await cursor.close()
    return applied


async def rollback_last_migration(
    connection: AsyncConnection[Any],
    migrations: Sequence[Migration] | None = None,
) -> str | None:
    loaded = {
        migration.version: migration
        for migration in (load_migrations() if migrations is None else migrations)
    }
    async with connection.transaction():
        await connection.execute(
            "SELECT pg_advisory_xact_lock(%s)",
            (MIGRATION_ADVISORY_LOCK_ID,),
        )
        await connection.execute(_MIGRATIONS_TABLE_SQL)
        cursor = connection.cursor(row_factory=tuple_row)
        try:
            await cursor.execute(
                "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
            )
            row = await cursor.fetchone()
            if row is None:
                return None
            version = str(row[0])
            migration = loaded.get(version)
            if migration is None:
                raise RuntimeError(f"migration files for {version} were not found")
            await cursor.execute(migration.downgrade_sql)
            await cursor.execute(
                "DELETE FROM schema_migrations WHERE version = %s",
                (version,),
            )
            return version
        finally:
            await cursor.close()


async def _run_cli(*, downgrade: bool) -> int:
    try:
        database_url = require_database_url(get_settings())
    except ConfigurationError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    try:
        connection = await AsyncConnection.connect(
            database_url,
            connect_timeout=_CONNECT_TIMEOUT_SECONDS,
        )
    except psycopg.Error as exc:
        print(f"database connection failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    try:
        if downgrade:
            version = await rollback_last_migration(connection)
            if version is None:
                print("no migrations to roll back")
            else:
                print(f"rolled back {version}")
        else:
            applied = await apply_migrations(connection)
            if applied:
                print(f"applied migrations: {', '.join(applied)}")
            else:
                print("database is up to date")
    except (psycopg.Error, RuntimeError) as exc:
        print(f"migration failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        await connection.close()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply Aksara PostgreSQL migrations")
    parser.add_argument(
        "--down",
        action="store_true",
        help="Roll back the most recent applied migration",
    )
    args = parser.parse_args(argv)
    return asyncio.run(_run_cli(downgrade=args.down))


if __name__ == "__main__":
    raise SystemExit(main())
