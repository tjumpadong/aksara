"""Command-line entry point for Aksara performance benchmarks."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from aksara.benchmark.config import BenchmarkConfig
from aksara.benchmark.dataset import (
    BenchmarkDatasetError,
    default_dataset_path,
    write_json,
)
from aksara.benchmark.errors import BenchmarkError
from aksara.benchmark.metrics import compare_reports, render_comparison_markdown
from aksara.benchmark.runner import emit_progress, run_benchmark
from aksara.benchmark.worker import run_worker_cli

_CONFIG_OVERRIDE_FIELDS = (
    "health_requests",
    "question_requests",
    "question_concurrency",
    "ingestion_concurrency",
    "load_seconds",
    "component_cycles",
    "stage_cycles",
    "embedding_dimensions",
)


def _add_config_overrides(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dataset", default=str(default_dataset_path()))
    parser.add_argument("--output")
    parser.add_argument("--label", default="run")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--health-requests", type=int)
    parser.add_argument("--question-requests", type=int)
    parser.add_argument("--question-concurrency", type=int)
    parser.add_argument("--ingestion-concurrency", type=int)
    parser.add_argument("--load-seconds", type=float)
    parser.add_argument("--component-cycles", type=int)
    parser.add_argument("--stage-cycles", type=int)
    parser.add_argument("--embedding-dimensions", type=int)


def _run_command(args: argparse.Namespace) -> int:
    dataset_path = Path(args.dataset)
    output_path = Path(args.output) if args.output else None
    if args.quick:
        config = BenchmarkConfig.quick(
            dataset_path=dataset_path,
            output_path=output_path,
            label=args.label,
        )
    else:
        config = BenchmarkConfig(
            dataset_path=dataset_path,
            output_path=output_path,
            label=args.label,
        )
    overrides: dict[str, Any] = {
        field: getattr(args, field)
        for field in _CONFIG_OVERRIDE_FIELDS
        if getattr(args, field) is not None
    }
    if overrides:
        config = replace(config, **overrides)
    config.validate()
    report = asyncio.run(run_benchmark(config, progress=emit_progress))
    if config.output_path is not None:
        write_json(config.output_path, report)
        summary = {
            "status": "ok",
            "label": report.get("label"),
            "output": str(config.output_path),
            "generated_at": report.get("generated_at"),
        }
        sys.stdout.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0


def _compare_command(args: argparse.Namespace) -> int:
    try:
        before = json.loads(Path(args.before).read_text(encoding="utf-8"))
        after = json.loads(Path(args.after).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise BenchmarkError(f"cannot read comparison report: {error}") from error
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise BenchmarkError("comparison inputs must be JSON objects")
    comparison = compare_reports(before, after)
    if args.output:
        write_json(Path(args.output), comparison)
    if args.markdown:
        sys.stdout.write(render_comparison_markdown(comparison))
    elif args.output is None:
        sys.stdout.write(json.dumps(comparison, ensure_ascii=False, indent=2) + "\n")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m aksara.benchmark")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="execute the MVP benchmark suite")
    _add_config_overrides(run_parser)
    run_parser.set_defaults(handler=_run_command)

    compare_parser = subparsers.add_parser("compare", help="compare two benchmark reports")
    compare_parser.add_argument("--before", required=True)
    compare_parser.add_argument("--after", required=True)
    compare_parser.add_argument("--output")
    compare_parser.add_argument("--markdown", action="store_true")
    compare_parser.set_defaults(handler=_compare_command)

    serve_parser = subparsers.add_parser("serve", help="serve the benchmark HTTP application")
    serve_parser.add_argument("--dataset", required=True)
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, required=True)
    serve_parser.add_argument("--embedding-dimensions", type=int, default=3072)
    serve_parser.set_defaults(handler=_serve_command)

    worker_parser = subparsers.add_parser(
        "ingest-worker",
        help="run the concurrent ingestion worker scenario",
    )
    worker_parser.add_argument("--dataset", required=True)
    worker_parser.add_argument("--duration", type=float, required=True)
    worker_parser.add_argument("--concurrency", type=int, required=True)
    worker_parser.add_argument("--embedding-dimensions", type=int, default=3072)
    worker_parser.set_defaults(handler=_worker_command)
    return parser


def _serve_command(args: argparse.Namespace) -> int:
    from aksara.benchmark.server import run_server_cli

    return run_server_cli(
        dataset_dir=args.dataset,
        host=args.host,
        port=args.port,
        embedding_dimensions=args.embedding_dimensions,
    )


def _worker_command(args: argparse.Namespace) -> int:
    return run_worker_cli(
        dataset_dir=args.dataset,
        duration_seconds=args.duration,
        concurrency=args.concurrency,
        embedding_dimensions=args.embedding_dimensions,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except (BenchmarkError, BenchmarkDatasetError, ValueError) as error:
        sys.stderr.write(
            json.dumps({"status": "error", "error": str(error)}, ensure_ascii=False) + "\n"
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
