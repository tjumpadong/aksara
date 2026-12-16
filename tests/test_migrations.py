from pathlib import Path

import pytest

from aksara.repositories.migrate import Migration, load_migrations


def test_load_migrations_pairs_upgrade_and_downgrade_files() -> None:
    migrations = load_migrations()

    assert migrations
    assert isinstance(migrations[0], Migration)
    initial = migrations[0]
    assert initial.version == "0001_initial"
    assert "CREATE TABLE documents" in initial.upgrade_sql
    assert "CREATE TABLE document_versions" in initial.upgrade_sql
    assert "CREATE TABLE document_chunks" in initial.upgrade_sql
    assert "CREATE TABLE IF NOT EXISTS schema_migrations" not in initial.upgrade_sql
    assert "DROP TABLE IF EXISTS document_chunks" in initial.downgrade_sql
    assert "DROP TABLE IF EXISTS document_versions" in initial.downgrade_sql
    assert "DROP TABLE IF EXISTS documents" in initial.downgrade_sql


def test_load_migrations_requires_matching_downgrade_file(tmp_path: Path) -> None:
    (tmp_path / "0002_incomplete.sql").write_text("SELECT 1;", encoding="utf-8")

    with pytest.raises(RuntimeError, match="down migration"):
        load_migrations(tmp_path)


def test_load_migrations_orders_versions_deterministically(tmp_path: Path) -> None:
    for version in ("0002_second", "0001_first"):
        (tmp_path / f"{version}.sql").write_text("SELECT 1;", encoding="utf-8")
        (tmp_path / f"{version}.down.sql").write_text("SELECT 1;", encoding="utf-8")

    versions = [migration.version for migration in load_migrations(tmp_path)]

    assert versions == ["0001_first", "0002_second"]
