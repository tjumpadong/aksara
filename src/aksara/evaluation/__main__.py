"""Command-line entry point for offline evaluation dataset validation and scoring."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from aksara.domain.models import UserContext
from aksara.evaluation.comparison import compare_evaluations, load_evaluation_report
from aksara.evaluation.dataset import load_dataset
from aksara.evaluation.errors import DatasetValidationError, EvaluationError
from aksara.evaluation.inspection import inspect_retrieval
from aksara.evaluation.runner import (
    DirectoryCaptureReader,
    HttpApiSubject,
    ReplaySubject,
    RunConfiguration,
    run_evaluation,
)
from aksara.evaluation.thresholds import load_thresholds


def _serialize(payload: BaseModel | dict[str, Any]) -> str:
    if isinstance(payload, BaseModel):
        data: Any = payload.model_dump(mode="json")
    else:
        data = payload
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _emit(text: str, output: str | None) -> None:
    if output is None or output == "-":
        sys.stdout.write(text)
        return
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _run_validate(args: argparse.Namespace) -> int:
    dataset = load_dataset(args.dataset)
    payload = {
        "status": "valid",
        "dataset_id": dataset.manifest.dataset_id,
        "dataset_version": dataset.manifest.dataset_version,
        "tier": dataset.manifest.tier,
        "corpus_version": dataset.manifest.corpus_version,
        "rubric_version": dataset.manifest.rubric_version,
        "checksum": dataset.dataset_checksum,
        "counts": dataset.manifest.counts.model_dump(),
        "release_gate_eligible": dataset.release_gate_eligible,
        "release_gate_violations": list(dataset.release_gate_violations()),
    }
    _emit(_serialize(payload), args.output)
    return 0


def _run_replay(args: argparse.Namespace) -> int:
    source_path = Path(args.report)
    try:
        source_payload = json.loads(source_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvaluationError(f"cannot read source report: {error}") from error
    run_payload = source_payload.get("manifest", {}).get("run")
    if not isinstance(run_payload, dict):
        raise EvaluationError("source report is missing manifest.run")
    config = RunConfiguration.model_validate(run_payload)
    if args.run_id is not None:
        config = config.model_copy(update={"run_id": args.run_id})
    recorded_at: datetime | None = None
    if args.recorded_at is not None:
        recorded_at = _parse_timestamp(args.recorded_at)
    elif isinstance(source_payload.get("generated_at"), str):
        recorded_at = _parse_timestamp(source_payload["generated_at"])
    subject = ReplaySubject.from_report(source_path)
    report = asyncio.run(
        run_evaluation(
            args.dataset,
            subject,
            config=config,
            recorded_at=recorded_at,
        )
    )
    _emit(_serialize(report), args.output)
    return 0


def _load_token_map(env_name: str) -> dict[str, str]:
    raw = os.environ.get(env_name)
    if not raw:
        raise EvaluationError(f"token environment variable {env_name!r} is not set")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise EvaluationError(
            f"token environment variable {env_name!r} is not valid JSON"
        ) from error
    if not isinstance(payload, dict) or not payload:
        raise EvaluationError(
            f"token environment variable {env_name!r} must contain a non-empty JSON object"
        )
    tokens: dict[str, str] = {}
    for key, value in payload.items():
        if not isinstance(key, str) or not isinstance(value, str) or not value:
            raise EvaluationError(
                f"token environment variable {env_name!r} must map strings to non-empty strings"
            )
        tokens[key] = value
    return tokens


def _run_http(args: argparse.Namespace) -> int:
    tokens = _load_token_map(args.tokens_env)

    def token_provider(context: UserContext) -> str:
        token = tokens.get(context.principal_id) or tokens.get("*")
        if token is None:
            raise EvaluationError(
                f"no synthetic token configured for principal {context.principal_id}"
            )
        return token

    recorded_at = _parse_timestamp(args.recorded_at) if args.recorded_at is not None else None
    config = RunConfiguration(
        run_id=args.run_id,
        retrieval_profile=args.retrieval_profile,
        prompt_version=args.prompt_version,
        code_revision=args.code_revision,
        embedding_model_id=args.embedding_model_id,
        reranking_model_id=args.reranking_model_id,
        generation_model_id=args.generation_model_id,
        configuration_hash=args.configuration_hash,
        environment=args.environment,
        evaluation_scope="api",
    )
    subject = HttpApiSubject(
        base_url=args.base_url,
        token_provider=token_provider,
        capture_reader=DirectoryCaptureReader(args.capture_dir),
        request_namespace=args.request_namespace,
    )
    report = asyncio.run(
        run_evaluation(
            args.dataset,
            subject,
            config=config,
            recorded_at=recorded_at,
        )
    )
    _emit(_serialize(report), args.output)
    return 0


def _run_compare(args: argparse.Namespace) -> int:
    baseline = load_evaluation_report(args.baseline)
    current = load_evaluation_report(args.current)
    thresholds = load_thresholds(args.thresholds) if args.thresholds is not None else None
    recorded_at = _parse_timestamp(args.recorded_at) if args.recorded_at is not None else None
    comparison = compare_evaluations(
        baseline,
        current,
        thresholds=thresholds,
        generated_at=recorded_at,
    )
    _emit(_serialize(comparison), args.output)
    return 0 if comparison.gate.decision == "pass" else 1


def _run_inspect(args: argparse.Namespace) -> int:
    dataset = load_dataset(args.dataset)
    report = load_evaluation_report(args.report)
    inspection = inspect_retrieval(report, dataset, query_id=args.query_id)
    _emit(_serialize(inspection), args.output)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m aksara.evaluation")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate", help="validate dataset checksums and schemas")
    validate.add_argument("--dataset", required=True)
    validate.add_argument("--output")
    validate.set_defaults(handler=_run_validate)

    replay = subparsers.add_parser("replay", help="recompute metrics from a report's observations")
    replay.add_argument("--dataset", required=True)
    replay.add_argument("--report", required=True)
    replay.add_argument("--output")
    replay.add_argument("--run-id")
    replay.add_argument("--recorded-at")
    replay.set_defaults(handler=_run_replay)

    http = subparsers.add_parser("run-http", help="run the dataset against the question API")
    http.add_argument("--dataset", required=True)
    http.add_argument("--base-url", required=True)
    http.add_argument("--capture-dir", required=True)
    http.add_argument("--tokens-env", required=True)
    http.add_argument("--output")
    http.add_argument("--run-id", required=True)
    http.add_argument("--retrieval-profile", default="R5")
    http.add_argument("--prompt-version", default="rag-v1")
    http.add_argument("--code-revision", default="unknown")
    http.add_argument("--embedding-model-id", default="unconfigured")
    http.add_argument("--reranking-model-id", default="unconfigured")
    http.add_argument("--generation-model-id", default="unconfigured")
    http.add_argument("--configuration-hash", default="unconfigured")
    http.add_argument("--environment", default="test")
    http.add_argument("--request-namespace", default="eval")
    http.add_argument("--recorded-at")
    http.set_defaults(handler=_run_http)

    compare = subparsers.add_parser(
        "compare",
        help="compare an evaluation report against a baseline with thresholds",
    )
    compare.add_argument("--baseline", required=True)
    compare.add_argument("--current", required=True)
    compare.add_argument("--thresholds")
    compare.add_argument("--output")
    compare.add_argument("--recorded-at")
    compare.set_defaults(handler=_run_compare)

    inspect = subparsers.add_parser(
        "inspect",
        help="inspect retrieval candidates against gold evidence for a report",
    )
    inspect.add_argument("--dataset", required=True)
    inspect.add_argument("--report", required=True)
    inspect.add_argument("--query-id")
    inspect.add_argument("--output")
    inspect.set_defaults(handler=_run_inspect)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except (DatasetValidationError, EvaluationError) as error:
        sys.stderr.write(
            json.dumps({"status": "error", "error": str(error)}, ensure_ascii=False) + "\n"
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
