from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from aksara.evaluation.__main__ import main
from tests.evaluation.support import GOLDEN_DATASET_PATH, run_contract_smoke


def test_cli_validate_prints_machine_readable_dataset_summary(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(["validate", "--dataset", str(GOLDEN_DATASET_PATH)])
    captured = capsys.readouterr()

    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["status"] == "valid"
    assert payload["dataset_id"] == "aksara-golden"
    assert payload["dataset_version"] == "v1"
    assert payload["tier"] == "smoke"
    assert payload["release_gate_eligible"] is False
    assert payload["counts"]["quality_queries"] > 0
    assert payload["counts"]["security_cases"] > 0


def test_cli_validate_reports_checksum_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "broken"
    source.mkdir()
    for filename in (
        "manifest.json",
        "corpus.json",
        "quality_queries.json",
        "security_cases.json",
    ):
        data = (GOLDEN_DATASET_PATH / filename).read_bytes()
        if filename == "corpus.json":
            data += b"\n"
        (source / filename).write_bytes(data)

    exit_code = main(["validate", "--dataset", str(source)])
    captured = capsys.readouterr()

    assert exit_code == 1
    payload = json.loads(captured.err)
    assert payload["status"] == "error"
    assert "checksum" in payload["error"]


def test_cli_replay_reproduces_report_without_network(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = asyncio.run(run_contract_smoke())
    report_path = tmp_path / "source-report.json"
    report_path.write_text(
        json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "replayed-report.json"

    exit_code = main(
        [
            "replay",
            "--dataset",
            str(GOLDEN_DATASET_PATH),
            "--report",
            str(report_path),
            "--output",
            str(output_path),
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert captured.out == ""
    replayed = json.loads(output_path.read_text(encoding="utf-8"))
    assert replayed == report.model_dump(mode="json")
    assert replayed["manifest"]["run"]["evaluation_scope"] == "contract_fixture_smoke"
    assert replayed["generated_at"].startswith("2026-12-16T12:00:00")

    exit_code_stdout = main(
        [
            "replay",
            "--dataset",
            str(GOLDEN_DATASET_PATH),
            "--report",
            str(report_path),
            "--run-id",
            "replayed-run",
        ]
    )
    stdout_payload = json.loads(capsys.readouterr().out)
    assert exit_code_stdout == 0
    assert stdout_payload["manifest"]["run"]["run_id"] == "replayed-run"


def test_cli_errors_when_source_report_missing(tmp_path: Path) -> None:
    exit_code = main(
        [
            "replay",
            "--dataset",
            str(GOLDEN_DATASET_PATH),
            "--report",
            str(tmp_path / "missing.json"),
        ]
    )
    assert exit_code == 1
