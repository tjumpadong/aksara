"""Benchmark run configuration and execution presets."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from aksara.benchmark.dataset import default_dataset_path
from aksara.benchmark.support import BENCH_EMBEDDING_DIMENSIONS


@dataclass(frozen=True, slots=True)
class BenchmarkConfig:
    """Settings that control scenario iterations, durations, and output."""

    dataset_path: Path = field(default_factory=default_dataset_path)
    label: str = "run"
    output_path: Path | None = None
    health_requests: int = 300
    question_requests: int = 200
    question_concurrency: int = 8
    ingestion_concurrency: int = 4
    load_seconds: float = 5.0
    component_cycles: int = 8
    stage_cycles: int = 3
    embedding_dimensions: int = BENCH_EMBEDDING_DIMENSIONS

    @classmethod
    def quick(
        cls,
        *,
        dataset_path: Path,
        output_path: Path | None,
        label: str,
    ) -> BenchmarkConfig:
        return cls(
            dataset_path=dataset_path,
            label=label,
            output_path=output_path,
            health_requests=15,
            question_requests=10,
            question_concurrency=3,
            ingestion_concurrency=2,
            load_seconds=0.4,
            component_cycles=1,
            stage_cycles=1,
            embedding_dimensions=128,
        )

    def validate(self) -> None:
        if self.health_requests < 1:
            raise ValueError("health_requests must be at least 1")
        if self.question_requests < 1:
            raise ValueError("question_requests must be at least 1")
        if self.question_concurrency < 1:
            raise ValueError("question_concurrency must be at least 1")
        if self.ingestion_concurrency < 1:
            raise ValueError("ingestion_concurrency must be at least 1")
        if self.load_seconds <= 0:
            raise ValueError("load_seconds must be positive")
        if self.component_cycles < 1:
            raise ValueError("component_cycles must be at least 1")
        if self.stage_cycles < 1:
            raise ValueError("stage_cycles must be at least 1")
        if self.embedding_dimensions < 1:
            raise ValueError("embedding_dimensions must be positive")
