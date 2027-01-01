"""Process resource sampling for Linux benchmark runs."""

from __future__ import annotations

import os
import resource
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class ProcessResourceSnapshot:
    """Point-in-time CPU, resident memory, and peak resident memory readings."""

    cpu_seconds: float | None
    rss_kb: int | None
    peak_rss_kb: int | None


def _read_text(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return None


def _read_proc_stat_cpu_seconds(pid: int) -> float | None:
    raw = _read_text(f"/proc/{pid}/stat")
    if raw is None:
        return None
    try:
        tail = raw.rsplit(")", 1)[1].split()
        user_ticks = int(tail[11])
        system_ticks = int(tail[12])
    except (IndexError, ValueError):
        return None
    ticks_per_second = os.sysconf("SC_CLK_TCK")
    if ticks_per_second <= 0:
        return None
    return (user_ticks + system_ticks) / ticks_per_second


def _read_proc_status(pid: int) -> tuple[int | None, int | None]:
    raw = _read_text(f"/proc/{pid}/status")
    if raw is None:
        return None, None
    rss_kb: int | None = None
    peak_rss_kb: int | None = None
    for line in raw.splitlines():
        if line.startswith("VmRSS:"):
            rss_kb = _first_kb(line)
        elif line.startswith("VmHWM:"):
            peak_rss_kb = _first_kb(line)
    return rss_kb, peak_rss_kb


def _first_kb(line: str) -> int | None:
    parts = line.split()
    try:
        return int(parts[1])
    except (IndexError, ValueError):
        return None


def sample_process_resources(pid: int | None = None) -> ProcessResourceSnapshot:
    """Read CPU and memory counters for a process through /proc when available."""

    resolved_pid = os.getpid() if pid is None else pid
    cpu_seconds = _read_proc_stat_cpu_seconds(resolved_pid)
    rss_kb, peak_rss_kb = _read_proc_status(resolved_pid)
    if cpu_seconds is None:
        try:
            usage = resource.getrusage(resource.RUSAGE_SELF)
        except (ValueError, OSError):
            usage = None
        if usage is not None and resolved_pid == os.getpid():
            cpu_seconds = usage.ru_utime + usage.ru_stime
    return ProcessResourceSnapshot(
        cpu_seconds=cpu_seconds,
        rss_kb=rss_kb,
        peak_rss_kb=peak_rss_kb,
    )


def process_resource_delta(
    before: ProcessResourceSnapshot,
    after: ProcessResourceSnapshot,
    *,
    elapsed_seconds: float,
) -> dict[str, float | int | None]:
    """Summarize CPU, CPU utilization, RSS, and peak RSS for an interval."""

    cpu_delta: float | None = None
    cpu_percent: float | None = None
    if before.cpu_seconds is not None and after.cpu_seconds is not None:
        cpu_delta = round(max(0.0, after.cpu_seconds - before.cpu_seconds), 6)
        if elapsed_seconds > 0:
            cpu_percent = round((cpu_delta / elapsed_seconds) * 100.0, 2)
    return {
        "cpu_seconds": cpu_delta,
        "cpu_percent": cpu_percent,
        "rss_kb": after.rss_kb,
        "peak_rss_kb": after.peak_rss_kb,
        "elapsed_seconds": round(elapsed_seconds, 6),
    }


def self_resource_delta(
    before: ProcessResourceSnapshot,
    after: ProcessResourceSnapshot,
) -> dict[str, float | int | None]:
    """Summarize in-process resource usage without a wall-clock denominator."""

    cpu_delta: float | None = None
    if before.cpu_seconds is not None and after.cpu_seconds is not None:
        cpu_delta = round(max(0.0, after.cpu_seconds - before.cpu_seconds), 6)
    return {
        "process_cpu_seconds": cpu_delta,
        "peak_rss_kb": after.peak_rss_kb,
        "rss_kb": after.rss_kb,
    }


def monotonic_seconds() -> float:
    return time.perf_counter()


def cpu_model() -> str:
    raw = _read_text("/proc/cpuinfo")
    if raw is None:
        return "unknown"
    for line in raw.splitlines():
        if line.lower().startswith("model name"):
            return line.split(":", 1)[1].strip()
    return "unknown"


def total_memory_kb() -> int | None:
    raw = _read_text("/proc/meminfo")
    if raw is None:
        return None
    for line in raw.splitlines():
        if line.startswith("MemTotal:"):
            return _first_kb(line)
    return None


def resource_snapshot_dict(snapshot: ProcessResourceSnapshot) -> dict[str, Any]:
    return {
        "cpu_seconds": snapshot.cpu_seconds,
        "rss_kb": snapshot.rss_kb,
        "peak_rss_kb": snapshot.peak_rss_kb,
    }
