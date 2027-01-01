"""Benchmark HTTP server built from the production application factory."""

from __future__ import annotations

import asyncio

import uvicorn
from fastapi import FastAPI

from aksara.api.auth import AuthenticationError
from aksara.benchmark.dataset import BenchmarkDataset, load_benchmark_dataset
from aksara.benchmark.errors import BenchmarkError
from aksara.benchmark.support import (
    BENCH_EMBEDDING_DIMENSIONS,
    BENCH_USER_CONTEXT,
    BENCH_USER_TOKEN,
    create_stack,
)
from aksara.config import Settings
from aksara.domain.models import UserContext
from aksara.main import create_app


async def resolve_benchmark_user(token: str) -> UserContext:
    """Resolve the synthetic benchmark bearer token."""

    if token != BENCH_USER_TOKEN:
        raise AuthenticationError("invalid benchmark token")
    return BENCH_USER_CONTEXT


async def build_benchmark_app(
    dataset: BenchmarkDataset,
    *,
    embedding_dimensions: int = BENCH_EMBEDDING_DIMENSIONS,
) -> FastAPI:
    """Seed the deterministic stack and mount the production application."""

    stack = await create_stack(
        dataset,
        embedding_dimensions=embedding_dimensions,
        retain_index_documents=True,
        seed=True,
    )
    if stack.seed_chunks < 1 or stack.seed_documents != len(dataset.documents):
        raise BenchmarkError("benchmark server seeding did not index the dataset")
    settings = Settings(_env_file=None, app_env="test")
    return create_app(
        settings,
        rag_service=stack.rag_service,
        user_context_resolver=resolve_benchmark_user,
    )


def run_server_cli(
    *,
    dataset_dir: str,
    host: str,
    port: int,
    embedding_dimensions: int,
) -> int:
    """Build and serve the benchmark application with uvicorn."""

    dataset = load_benchmark_dataset(dataset_dir)
    app = asyncio.run(build_benchmark_app(dataset, embedding_dimensions=embedding_dimensions))
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
    )
    return 0
