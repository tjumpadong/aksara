from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = REPO_ROOT / "scripts" / "docker-entrypoint.sh"

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX shell entrypoint")


def _run_entrypoint(
    tmp_path: Path,
    *,
    migrations: str | None,
    command: list[str],
    stub_exit_code: int = 0,
) -> tuple[subprocess.CompletedProcess[str], Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "python-calls.log"
    stub = bin_dir / "python"
    stub.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$STUB_LOG"\nexit "$STUB_EXIT_CODE"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["STUB_LOG"] = str(log)
    env["STUB_EXIT_CODE"] = str(stub_exit_code)
    env.pop("AKSARA_RUN_MIGRATIONS", None)
    if migrations is not None:
        env["AKSARA_RUN_MIGRATIONS"] = migrations

    result = subprocess.run(  # noqa: S603 - explicit argv to the repository entrypoint
        [str(ENTRYPOINT), *command],
        cwd=tmp_path,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    return result, log


def test_entrypoint_runs_migrations_before_the_command(tmp_path: Path) -> None:
    result, log = _run_entrypoint(
        tmp_path,
        migrations="true",
        command=["/bin/sh", "-c", "printf command-ran"],
    )

    assert result.returncode == 0
    assert log.read_text(encoding="utf-8") == "-m aksara.repositories.migrate\n"
    assert result.stdout == "command-ran"


@pytest.mark.parametrize("migrations", [None, "false"])
def test_entrypoint_skips_migrations_by_default(tmp_path: Path, migrations: str | None) -> None:
    result, log = _run_entrypoint(
        tmp_path,
        migrations=migrations,
        command=["/bin/sh", "-c", "printf command-ran"],
    )

    assert result.returncode == 0
    assert not log.exists()
    assert result.stdout == "command-ran"


def test_entrypoint_stops_when_migration_fails(tmp_path: Path) -> None:
    result, log = _run_entrypoint(
        tmp_path,
        migrations="true",
        command=["/bin/sh", "-c", "printf command-ran"],
        stub_exit_code=7,
    )

    assert result.returncode == 7
    assert log.read_text(encoding="utf-8") == "-m aksara.repositories.migrate\n"
    assert result.stdout == ""


def test_entrypoint_preserves_command_exit_code(tmp_path: Path) -> None:
    result, _ = _run_entrypoint(
        tmp_path,
        migrations=None,
        command=["/bin/sh", "-c", "exit 5"],
    )

    assert result.returncode == 5
