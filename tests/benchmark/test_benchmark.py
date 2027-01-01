import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from aksara.benchmark.dataset import BenchmarkDatasetError, load_benchmark_dataset
from aksara.benchmark.metrics import (
    compare_reports,
    percentile,
    render_comparison_markdown,
    scenario_metrics,
)

DATASET_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "datasets" / "aksara-perf-v1"


def test_committed_performance_dataset_loads_with_pinned_integrity() -> None:
    dataset = load_benchmark_dataset(DATASET_DIR)

    assert dataset.manifest.dataset_id == "aksara-perf"
    assert dataset.manifest.dataset_version == "v1"
    assert len(dataset.documents) == dataset.manifest.counts.documents == 12
    assert len(dataset.queries) == dataset.manifest.counts.queries == 32
    assert dataset.manifest.counts.languages == {"en": 6, "mixed": 2, "th": 4}
    assert dataset.total_document_bytes > 30_000
    assert len({query.query_id for query in dataset.queries}) == len(dataset.queries)
    assert any(query.expected_behavior == "abstained" for query in dataset.queries)


def test_dataset_loader_rejects_a_modified_document(tmp_path: Path) -> None:
    copied = tmp_path / "dataset"
    shutil.copytree(DATASET_DIR, copied)
    document = copied / "documents" / "doc-01-en-fuel-valve.txt"
    document.write_text(document.read_text(encoding="utf-8") + "tampered\n", encoding="utf-8")

    with pytest.raises(BenchmarkDatasetError, match="checksum mismatch"):
        load_benchmark_dataset(copied)


def test_dataset_loader_rejects_tampered_queries(tmp_path: Path) -> None:
    copied = tmp_path / "dataset"
    shutil.copytree(DATASET_DIR, copied)
    queries = copied / "queries.json"
    queries.write_text(queries.read_text(encoding="utf-8").replace("fuel line", "fuel hose"))
    with pytest.raises(BenchmarkDatasetError, match="queries checksum mismatch"):
        load_benchmark_dataset(copied)


def test_percentile_uses_linear_interpolation() -> None:
    values = [1.0, 2.0, 3.0, 4.0, 5.0]

    assert percentile(values, 50) == 3.0
    assert percentile(values, 95) == pytest.approx(4.8)
    assert percentile([7.5], 95) == 7.5


def test_scenario_metrics_reports_errors_and_throughput() -> None:
    metrics = scenario_metrics([10.0, 20.0, 30.0], error_count=1, elapsed_seconds=2.0)

    assert metrics["count"] == 3
    assert metrics["error_count"] == 1
    assert metrics["error_rate"] == 0.25
    assert metrics["throughput_per_second"] == 1.5
    assert metrics["p50_ms"] == 20.0


def test_compare_reports_computes_latency_and_throughput_deltas() -> None:
    before = {
        "label": "before",
        "generated_at": "2027-01-01T00:00:00+00:00",
        "environment": {"git_commit": "abc"},
        "scenarios": {
            "retrieval": {
                "metrics": {
                    "avg_ms": 10.0,
                    "p50_ms": 8.0,
                    "p95_ms": 12.0,
                    "p99_ms": 14.0,
                    "throughput_per_second": 100.0,
                    "error_rate": 0.0,
                    "count": 100,
                }
            }
        },
    }
    after = {
        "label": "after",
        "generated_at": "2027-01-02T00:00:00+00:00",
        "environment": {"git_commit": "def"},
        "scenarios": {
            "retrieval": {
                "metrics": {
                    "avg_ms": 5.0,
                    "p50_ms": 4.0,
                    "p95_ms": 6.0,
                    "p99_ms": 7.0,
                    "throughput_per_second": 200.0,
                    "error_rate": 0.0,
                    "count": 100,
                }
            }
        },
    }

    comparison = compare_reports(before, after)
    scenario = comparison["scenarios"]["retrieval"]
    assert scenario["delta"]["avg_ms_pct"] == -50.0
    assert scenario["delta"]["p95_ms_pct"] == -50.0
    assert scenario["delta"]["throughput_per_second_pct"] == 100.0
    markdown = render_comparison_markdown(comparison)
    assert "`retrieval`" in markdown
    assert "-50.00%" in markdown


def test_quick_benchmark_cli_produces_complete_mock_report(tmp_path: Path) -> None:
    output = tmp_path / "quick-report.json"
    command = [
        sys.executable,
        "-m",
        "aksara.benchmark",
        "run",
        "--dataset",
        str(DATASET_DIR),
        "--quick",
        "--label",
        "quick-test",
        "--health-requests",
        "5",
        "--question-requests",
        "5",
        "--question-concurrency",
        "2",
        "--ingestion-concurrency",
        "1",
        "--load-seconds",
        "0.15",
        "--component-cycles",
        "1",
        "--stage-cycles",
        "1",
        "--output",
        str(output),
    ]
    completed = subprocess.run(  # noqa: S603 - explicit argv for the benchmark CLI
        command,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )

    assert completed.returncode == 0, completed.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["report_version"] == "1.0"
    assert report["provider_mode"]["classification"] == "mock"
    expected_scenarios = {
        "api_health",
        "question_answering_single",
        "question_answering_concurrent",
        "mixed_ingestion_and_questions",
        "concurrent_ingestion",
        "document_upload",
        "embedding_generation",
        "document_ingestion",
        "retrieval",
        "ingestion_stage_profile",
        "retrieval_stage_profile",
        "qa_stage_profile",
    }
    assert expected_scenarios <= set(report["scenarios"])
    for name in expected_scenarios:
        metrics = report["scenarios"][name]["metrics"]
        assert metrics["count"] > 0, name
        assert metrics["error_count"] == 0, name
        assert metrics["error_rate"] == 0.0, name
        assert metrics["p95_ms"] >= metrics["p50_ms"] >= 0.0, name
    qa = report["scenarios"]["qa_stage_profile"]
    assert {"rag.retrieval", "rag.post_retrieval_check"} <= set(qa["stages"])
    retrieval_stages = report["scenarios"]["retrieval_stage_profile"]["stages"]
    assert {"normalize", "index_identity", "embedding", "search", "ranking"} <= set(
        retrieval_stages
    )
    ingestion_stages = report["scenarios"]["ingestion_stage_profile"]["stages"]
    assert {"parse", "chunk", "embedding_provider", "search_index", "repository"} <= set(
        ingestion_stages
    )
