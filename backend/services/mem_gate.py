# -*- coding: utf-8 -*-
"""内存红线探针 · 纯标准库实现。

连续采样冷却窗内再解拦截过程的常驻内存（RSS），并给出红线判定。
- Linux 读 /proc/self/status 的 VmRSS；其它平台退化为 resource.ru_maxrss。
- tracemalloc 仅在显式开启时使用，避免常态开销。
红线由环境变量 MALFRAME_MEM_RED_MB 配置，默认 256MB。
"""
from __future__ import annotations

import os
import resource
import tracemalloc
from datetime import datetime, timezone
from typing import Any

DEFAULT_RED_MB = 256.0


def red_line_mb() -> float:
    try:
        return float(os.environ.get("MALFRAME_MEM_RED_MB") or DEFAULT_RED_MB)
    except (TypeError, ValueError):
        return DEFAULT_RED_MB


def _rss_mb() -> float:
    """当前常驻内存（MB）。"""
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    # VmRSS: <kb> kB
                    return round(int(parts[1]) / 1024.0, 3)
    except (OSError, ValueError, IndexError):
        pass
    # 退化路径：ru_maxrss 在 Linux 单位为 KB，macOS 为字节
    ru = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(ru / 1024.0, 3)


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class MemSampler:
    """连续内存采样器：记录峰值并对红线做判定。"""

    def __init__(self, label: str = "冷却窗再解拦截", red_mb: float | None = None) -> None:
        self.label = label
        self.red_mb = red_line_mb() if red_mb is None else float(red_mb)
        self.samples: list[dict[str, Any]] = []
        self.peak_mb = 0.0
        self.trace_started_here = False

    def sample(self, note: str = "") -> dict[str, Any]:
        rss = _rss_mb()
        if rss > self.peak_mb:
            self.peak_mb = rss
        point = {"at": _now(), "rss_mb": rss, "red_mb": self.red_mb, "note": note}
        self.samples.append(point)
        return point

    def __enter__(self) -> "MemSampler":
        if not tracemalloc.is_tracing():
            tracemalloc.start()
            self.trace_started_here = True
        self.sample("enter")
        return self

    def __exit__(self, *exc: object) -> None:
        self.sample("exit")
        if self.trace_started_here:
            try:
                tracemalloc.stop()
            except Exception:
                pass

    @property
    def over_red(self) -> bool:
        return self.peak_mb > self.red_mb

    def report(self) -> dict[str, Any]:
        current, peak_tm = (0.0, 0.0)
        if tracemalloc.is_tracing():
            cur, pk = tracemalloc.get_traced_memory()
            current, peak_tm = round(cur / (1024 * 1024), 4), round(pk / (1024 * 1024), 4)
        return {
            "label": self.label,
            "sample_count": len(self.samples),
            "rss_peak_mb": round(self.peak_mb, 3),
            "rss_current_mb": _rss_mb(),
            "red_mb": self.red_mb,
            "over_red_line": self.peak_mb > self.red_mb,
            "tracemalloc_current_mb": current,
            "tracemalloc_peak_mb": peak_tm,
            "samples": list(self.samples),
        }


def probe_snapshot() -> dict[str, Any]:
    """单次探针读数，供页面内存红线指示轮询。"""
    rss = _rss_mb()
    red = red_line_mb()
    return {
        "at": _now(),
        "rss_mb": rss,
        "red_mb": red,
        "over_red_line": rss > red,
    }
