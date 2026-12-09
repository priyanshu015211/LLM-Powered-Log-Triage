"""End-to-end: raw log file -> Member 1 ingest -> Member 2 graphs -> Member 3 evidence package.

    python -m examples.demo_end_to_end
    python -m examples.demo_end_to_end --log path/to/app.log --deps path/to/deps.json

Annotations are produced by documented heuristics (see src/graphs/evidence_bridge.py).
The result is candidate evidence, not a measured RCA result.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.evidence import EvidenceBuilder, EventStore, dependency_links_from_graphs, temporal_links_from_graph
from src.graphs import PropagationAnalyzer, ServiceDependencyGraph, TemporalEventGraph
from src.graphs.evidence_bridge import annotations_from_propagation, candidate_ids_from_propagation
from src.log_intelligence import ingest_file

ROOT = Path(__file__).resolve().parents[1]
WINDOW_SECONDS = 60.0
ERROR_LEVELS = {"ERROR", "CRITICAL", "FATAL"}


def run(log_path: Path, deps_path: Path, incident_id: str = "REVIEW1-INCIDENT"):
    result = ingest_file(log_path)
    if not result.accounting_ok():
        raise RuntimeError("Ingest line accounting failed; refusing to continue")
    records = [e.to_record() for e in result.events]          # Member 1 canonical records

    temporal = TemporalEventGraph(WINDOW_SECONDS, edge_strategy="window").build(records)
    dep_cfg = json.loads(deps_path.read_text())
    dependency = ServiceDependencyGraph().build(dep_cfg["dependencies"])
    # Failure propagation: BOTH ends must be failure-level events. Without target_severities a
    # provider error would also be linked to later routine INFO/WARN lines of dependent services.
    paths = PropagationAnalyzer(
        temporal, dependency, source_severities=ERROR_LEVELS, target_severities=ERROR_LEVELS,
    ).find_propagation_paths()

    temporal_ann, dependency_ann = annotations_from_propagation(paths, window_seconds=WINDOW_SECONDS)
    links = [
        *temporal_links_from_graph(temporal, temporal_ann),               # Member 3 adapters
        *dependency_links_from_graphs(temporal, dependency, dependency_ann),
    ]
    store = EventStore(result.events)
    package = EvidenceBuilder(store).build_package(
        incident_id=incident_id,
        candidate_event_ids=candidate_ids_from_propagation(paths, temporal),
        evidence_links=links,
    )
    return result, temporal, paths, package


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--log", type=Path, default=ROOT / "data" / "synthetic_review1_incident.log")
    ap.add_argument("--deps", type=Path, default=ROOT / "data" / "synthetic_service_dependencies.json")
    ap.add_argument("--output", type=Path, default=ROOT / "outputs" / "demo" / "end_to_end_evidence_package.json")
    a = ap.parse_args()
    result, temporal, paths, package = run(a.log, a.deps)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(package.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(f"parsed={len(result.events)} failures={len(result.failures)} temporal_edges={temporal.number_of_edges()}")
    print(f"propagation_paths={len(paths)} candidates={len(package.candidates)}")
    print(f"wrote {a.output}")
    print("DEMO ONLY: heuristic candidate evidence, not a measured RCA result.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
