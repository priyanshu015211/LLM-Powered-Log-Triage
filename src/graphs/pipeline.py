"""One-call Member 2 pipeline with a config object, ablation switches and a data-quality report."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .dependency_graph import ServiceDependencyGraph
from .features import (
    extract_dependency_features, extract_propagation_features,
    extract_service_onset_features, extract_temporal_features,
)
from .propagation import PropagationAnalyzer
from .temporal_graph import TemporalEventGraph

ERROR_LEVELS = ("ERROR", "CRITICAL", "FATAL")


@dataclass(frozen=True)
class Member2Config:
    """Reproducible settings. ``enable_*`` flags are the ablation switches for Member 4."""
    max_gap_seconds: float = 60.0
    edge_strategy: str = "window"
    source_severities: tuple[str, ...] = ERROR_LEVELS
    target_severities: tuple[str, ...] | None = None   # None = any affected event (original behaviour)
    max_hops: int = 3
    enable_temporal: bool = True
    enable_dependency: bool = True


def data_quality_report(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts that decide how much of a log can take part in temporal/dependency reasoning."""
    n = len(records)
    ids = [r.get("event_id") for r in records]
    def missing(key: str) -> int:
        return sum(1 for r in records if not (isinstance(r.get(key), str) and r.get(key).strip()))
    report = {
        "events": n,
        "missing_timestamp": missing("timestamp_iso"),
        "missing_service": missing("service"),
        "missing_severity": missing("severity"),
        "duplicate_event_ids": n - len(set(ids)),
        "services": sorted({r["service"] for r in records if isinstance(r.get("service"), str) and r["service"].strip()}),
    }
    usable = sum(1 for r in records
                 if isinstance(r.get("timestamp_iso"), str) and r["timestamp_iso"].strip()
                 and isinstance(r.get("service"), str) and r["service"].strip())
    report["usable_for_propagation"] = usable
    report["usable_fraction"] = round(usable / n, 6) if n else 0.0
    return report


def run_member2(
    records: Sequence[Mapping[str, Any]],
    dependencies: Sequence[Any],
    config: Member2Config = Member2Config(),
) -> dict[str, Any]:
    """Build graphs, find propagation, compute features. Respects the ablation switches."""
    temporal = TemporalEventGraph(config.max_gap_seconds, edge_strategy=config.edge_strategy).build(list(records))
    if not config.enable_temporal:
        temporal.remove_edges_from(list(temporal.edges))      # keep nodes, drop all ordering
    dependency = ServiceDependencyGraph().build(list(dependencies) if config.enable_dependency else [])
    paths = PropagationAnalyzer(
        temporal, dependency,
        source_severities=config.source_severities, target_severities=config.target_severities,
    ).find_propagation_paths(max_hops=config.max_hops)
    return {
        "config": config,
        "temporal_graph": temporal,
        "dependency_graph": dependency,
        "propagation_paths": paths,
        "temporal_features": extract_temporal_features(temporal),
        "dependency_features": extract_dependency_features(dependency),
        "propagation_features": extract_propagation_features(paths),
        "service_onset_features": extract_service_onset_features(temporal, dependency, config.source_severities),
        "data_quality": data_quality_report(records),
    }
