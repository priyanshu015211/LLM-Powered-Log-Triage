"""Benchmark TemporalEventGraph edge strategies on synthetic logs of varying density.

    python -m scripts.benchmark_temporal_window
    python -m scripts.benchmark_temporal_window --events 2000 5000 --rates 1 10 100 --output out.json

``rate`` is events per second, so the number of events inside one 60 s window is about
``60 * rate``. Reported per case: nodes, edges, build seconds and peak Python memory
(``tracemalloc``, measured in a separate pass and only for graphs up to 150k edges). The 'window' strategy grows roughly as ``n * rate * window``; ``adjacent``
stays at n - 1. Use the numbers to pick ``Member2Config.max_temporal_edges``.
"""
from __future__ import annotations

import argparse
import json
import time
import tracemalloc
from datetime import datetime, timedelta, timezone

from src.graphs.temporal_graph import TemporalEventGraph, TemporalGraphLimitError

SERVICES = ("database", "checkout", "payment", "api")


def synthetic_events(n: int, rate: float) -> list[dict]:
    base = datetime(2026, 10, 8, tzinfo=timezone.utc)
    return [
        {"event_id": f"e{i}", "service": SERVICES[i % len(SERVICES)], "severity": "ERROR",
         "message": "m", "timestamp_iso": (base + timedelta(seconds=i / rate)).isoformat()}
        for i in range(n)
    ]


def _build(events: list[dict], strategy: str, window: float, max_edges: int | None):
    try:
        g = TemporalEventGraph(window, edge_strategy=strategy, max_edges=max_edges).build(events)
        return "ok", g.number_of_nodes(), g.number_of_edges()
    except TemporalGraphLimitError:
        return "edge_limit_exceeded", len(events), 0


def bench(n: int, rate: float, strategy: str, window: float, max_edges: int | None,
          memory_edge_cap: int = 150_000) -> dict:
    """Time the build without instrumentation, then (for modest graphs) measure peak memory.

    tracemalloc slows allocation-heavy code several-fold, so it is never combined with the
    timing pass, and it is skipped when the graph has more than ``memory_edge_cap`` edges.
    """
    events = synthetic_events(n, rate)
    t0 = time.perf_counter()
    status, nodes, edges = _build(events, strategy, window, max_edges)
    seconds = time.perf_counter() - t0
    peak_mb = None
    if status == "ok" and edges <= memory_edge_cap:
        tracemalloc.start()
        _build(events, strategy, window, max_edges)
        peak_mb = round(tracemalloc.get_traced_memory()[1] / 1e6, 1)
        tracemalloc.stop()
    return {"events": n, "events_per_second": rate, "strategy": strategy, "window_seconds": window,
            "status": status, "nodes": nodes, "edges": edges,
            "build_seconds": round(seconds, 3), "peak_memory_mb": peak_mb}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--events", type=int, nargs="+", default=[1000, 5000])
    ap.add_argument("--rates", type=float, nargs="+", default=[1, 10, 50])
    ap.add_argument("--window", type=float, default=60.0)
    ap.add_argument("--max-edges", type=int, default=None)
    ap.add_argument("--output", default=None)
    a = ap.parse_args()
    rows = [bench(n, r, s, a.window, a.max_edges)
            for n in a.events for r in a.rates for s in ("adjacent", "window")]
    print(f"{'events':>7} {'ev/s':>6} {'strategy':>9} {'edges':>10} {'seconds':>8} {'peakMB':>8}  status")
    for r in rows:
        print(f"{r['events']:>7} {r['events_per_second']:>6g} {r['strategy']:>9} {r['edges']:>10} "
              f"{r['build_seconds']:>8} {str(r['peak_memory_mb']):>8}  {r['status']}")
    if a.output:
        with open(a.output, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
