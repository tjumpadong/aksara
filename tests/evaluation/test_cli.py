from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from aksara.evaluation.__main__ import main
from tests.evaluation.production_support import PRODUCTION_REPORT_PATH, run_production_smoke
from tests.evaluation.support import (
    DEFAULT_THRESHOLDS_PATH,
    GOLDEN_DATASET_PATH,
    run_contract_smoke,
)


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


def test_cli_compare_reports_threshold_failures_and_exit_status(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = asyncio.run(run_production_smoke())
    report_path = tmp_path / "current.json"
    report_path.write_text(
        json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "comparison.json"

    exit_code = main(
        [
            "compare",
            "--baseline",
            str(report_path),
            "--current",
            str(report_path),
            "--thresholds",
            str(DEFAULT_THRESHOLDS_PATH),
            "--recorded-at",
            "2026-12-16T13:00:00Z",
            "--output",
            str(output_path),
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 1
    assert captured.out == ""
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert payload["compatible"] is True
    assert payload["gate"]["decision"] == "fail"
    assert payload["gate"]["advisory"] is True
    assert payload["generated_at"].startswith("2026-12-16T13:00:00")
    assert {failure["metric_id"] for failure in payload["threshold_failures"]} == {
        "recall_at_5",
        "mrr_at_10",
    }
    assert payload["regressions"] == []


def test_cli_compare_passes_identical_reports_without_thresholds(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(
        [
            "compare",
            "--baseline",
            str(PRODUCTION_REPORT_PATH),
            "--current",
            str(PRODUCTION_REPORT_PATH),
            "--recorded-at",
            "2026-12-16T13:00:00Z",
        ]
    )
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 0
    assert payload["gate"]["decision"] == "pass"
    assert payload["regressions"] == []
    assert payload["query_regressions"] == []
    assert payload["thresholds_version"] is None


def test_cli_compare_returns_error_for_missing_thresholds(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(
        [
            "compare",
            "--baseline",
            str(PRODUCTION_REPORT_PATH),
            "--current",
            str(PRODUCTION_REPORT_PATH),
            "--thresholds",
            str(tmp_path / "missing-thresholds.json"),
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    payload = json.loads(captured.err)
    assert payload["status"] == "error"
    assert "thresholds" in payload["error"]


def test_cli_inspect_outputs_retrieval_matches(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output_path = tmp_path / "inspection.json"
    exit_code = main(
        [
            "inspect",
            "--dataset",
            str(GOLDEN_DATASET_PATH),
            "--report",
            str(PRODUCTION_REPORT_PATH),
            "--query-id",
            "q-007",
            "--output",
            str(output_path),
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert captured.out == ""
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert payload["query_id"] == "q-007"
    assert payload["summary"]["total_queries"] == 1
    assert payload["summary"]["queries_with_missing_gold"] == 1
    query = payload["queries"][0]
    assert query["query_id"] == "q-007"
    assert query["missing_gold_chunk_ids"] == ["chk-eval-en-valve-001-01"]
    assert query["recall_at_5"] == 0.0
