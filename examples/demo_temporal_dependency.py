"""Member 2 demo: canonical events -> temporal graph -> dependency graph -> propagation -> features.

Run from the repo root:  python -m examples.demo_temporal_dependency
Temporal precedence + configured dependency = CANDIDATE propagation, not proof of causation.
"""
from __future__ import annotations

import json
from pathlib import Path

from src.graphs import PropagationAnalyzer, ServiceDependencyGraph, TemporalEventGraph
from src.graphs.features import (
    extract_dependency_features, extract_propagation_features,
    extract_service_onset_features, extract_temporal_features,
)

ROOT = Path(__file__).resolve().parents[1]
EVENTS = ROOT / "data" / "synthetic_evidence_events.jsonl"
DEPS = ROOT / "data" / "synthetic_service_dependencies.json"
OUT = ROOT / "artifacts" / "review1_member2" / "temporal_dependency_report.json"
WINDOW_SECONDS = 60.0
ERROR_LEVELS = {"ERROR", "CRITICAL", "FATAL"}


def run() -> dict:
    events = [json.loads(line) for line in EVENTS.read_text().splitlines() if line.strip()]
    dep_cfg = json.loads(DEPS.read_text())

    temporal = TemporalEventGraph(WINDOW_SECONDS, edge_strategy="window").build(events)
    dependency = ServiceDependencyGraph().build(dep_cfg["dependencies"])
    # Failure propagation: both the originating and the affected event must be failure-level.
    paths = PropagationAnalyzer(
        temporal, dependency, source_severities=ERROR_LEVELS, target_severities=ERROR_LEVELS,
    ).find_propagation_paths()

    return {
        "caveat": "Candidate relationships only; temporal order and configured dependencies are not causal proof.",
        "config": {"max_gap_seconds": WINDOW_SECONDS, "edge_strategy": "window",
                   "dependency_convention": dep_cfg["convention"],
                   "dependency_provenance": dep_cfg["provenance"]},
        "counts": {"events": temporal.number_of_nodes(), "temporal_edges": temporal.number_of_edges(),
                   "services": dependency.number_of_nodes(), "propagation_candidates": len(paths)},
        "propagation_paths": [
            {k: p[k] for k in ("source_event", "target_event", "dependency_path", "hop_count", "time_delta_seconds")}
            for p in paths
        ],
        "temporal_features": extract_temporal_features(temporal),
        "dependency_features": extract_dependency_features(dependency),
        "propagation_features": extract_propagation_features(paths),
        "service_onset_features": extract_service_onset_features(temporal, dependency, ERROR_LEVELS),
    }


def main() -> None:
    report = run()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2, default=str))
    print(f"events={report['counts']['events']} temporal_edges={report['counts']['temporal_edges']}")
    for p in report["propagation_paths"]:
        print(f"  {' -> '.join(p['dependency_path'])}  ({p['hop_count']} hop, {p['time_delta_seconds']:.0f}s)  "
              f"{p['source_event'][-4:]} => {p['target_event'][-4:]}")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
