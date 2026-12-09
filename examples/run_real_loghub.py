"""Run Members 1+2 end to end on the real LogHub 2k samples and report reproducible metrics.

    python -m scripts.download_loghub_samples      # once
    python -m examples.run_real_loghub              # writes artifacts/real_loghub/*.json

Nothing here is a measured RCA result: LogHub samples carry no ground-truth root cause. The
report records ingest accounting, data quality, inferred (heuristic) dependencies and how many
candidate propagation paths the graph logic finds -- including honest negative results.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from src.datasets.loghub_parsers import ingest_loghub
from src.graphs.dependency_sources import infer_dependencies_from_request_flow
from src.graphs.pipeline import Member2Config, run_member2

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "real_loghub"
OUT_DIR = ROOT / "artifacts" / "real_loghub"

DATASETS: dict[str, dict[str, Any]] = {
    "openstack": {
        "file": "OpenStack_2k.log", "parser": "openstack", "lines": 2000,
        "sha256": "025a1bc64ff5b2ef4a4bda6c4ad5c5c5f18478b71cd1ad2b0676e01625629f2f",
    },
    "linux": {
        "file": "Linux_2k.log", "parser": "linux_syslog", "lines": 2000,
        "sha256": "b3e20bc1afe732ab1bf3ed1de4bf9c809e4194e02f7dea911d918e5342e8e173",
    },
}
# LogHub OpenStack/Linux have WARN-level (not ERROR) problems, so WARN counts as a failure signal here.
FAILURE_LEVELS = ("WARN", "ERROR", "CRITICAL", "FATAL")
CONFIG = Member2Config(
    max_gap_seconds=60.0, edge_strategy="window",
    source_severities=FAILURE_LEVELS, target_severities=FAILURE_LEVELS, max_hops=3,
)


def run(kind: str) -> dict[str, Any]:
    if kind not in DATASETS:
        raise ValueError(f"unknown dataset {kind!r}; choose from {sorted(DATASETS)}")
    spec = DATASETS[kind]
    path = DATA_DIR / spec["file"]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    result = ingest_loghub(path, spec["parser"])
    records = [e.to_record() for e in result.events]

    dependencies = infer_dependencies_from_request_flow(records)
    out = run_member2(records, dependencies, CONFIG)
    onset = {
        svc: {**f, "first_error_timestamp": f["first_error_timestamp"].isoformat()
              if f["first_error_timestamp"] is not None else None}
        for svc, f in out["service_onset_features"].items()
    }
    graph = out["temporal_graph"]
    return {
        "dataset": kind, "file": spec["file"], "sha256": digest,
        "sha256_pinned": spec["sha256"], "sha256_matches_pinned": digest == spec["sha256"],
        "ingest": {
            "parser": result.parser, "total_lines": result.total_lines,
            "events": len(result.events), "failures": len(result.failures),
            "blank_lines": result.blank_lines, "continuation_lines": result.continuation_lines,
            "accounting_ok": result.accounting_ok(),
            "failure_reasons": dict(Counter(f.reason for f in result.failures)),
            "parse_warnings": dict(Counter(w for r in records for w in r["parse_warnings"])),
        },
        "data_quality": out["data_quality"],
        "severity_counts": dict(Counter(r["severity"] for r in records)),
        "dependencies": dependencies,
        "dependency_note": "heuristic inferred_from_request_flow; not confirmed service-call topology",
        "config": {"max_gap_seconds": CONFIG.max_gap_seconds, "edge_strategy": CONFIG.edge_strategy,
                   "source_severities": list(CONFIG.source_severities),
                   "target_severities": list(CONFIG.target_severities), "max_hops": CONFIG.max_hops},
        "counts": {
            "temporal_nodes": graph.number_of_nodes(), "temporal_edges": graph.number_of_edges(),
            "propagation_paths": len(out["propagation_paths"]),
            "candidate_source_events": len({p["source_event"] for p in out["propagation_paths"]}),
        },
        "service_onset_features": onset,
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for kind in DATASETS:
        report = run(kind)
        (OUT_DIR / f"{kind}_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        c, i = report["counts"], report["ingest"]
        print(f"{kind}: events={i['events']} failures={i['failures']} accounting_ok={i['accounting_ok']} "
              f"sha_ok={report['sha256_matches_pinned']} deps={len(report['dependencies'])} "
              f"temporal_edges={c['temporal_edges']} propagation_paths={c['propagation_paths']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
