"""Extract temporal, dependency-structure, and propagation features for RCA."""
from __future__ import annotations

import math
from typing import Any, Iterable

import networkx as nx


def _require_directed(graph: nx.Graph, name: str) -> None:
    if not graph.is_directed():
        raise ValueError(f"{name} must be a directed graph")


def _validated_delta(value: Any, *, field: str = "time_delta_seconds") -> float | None:
    if value is None:
        return None
    error = f"{field} must be a finite non-negative number"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(error)
    try:
        normalized = float(value)
    except (OverflowError, TypeError, ValueError) as exc:
        raise ValueError(error) from exc
    if not math.isfinite(normalized) or normalized < 0:
        raise ValueError(error)
    return normalized


def _proximity(delta: float | None) -> float:
    return 1.0 / (1.0 + delta) if delta is not None else 0.0


def extract_temporal_features(graph: nx.DiGraph) -> list[dict[str, Any]]:
    _require_directed(graph, "temporal graph")
    features = []
    for source, target, data in graph.edges(data=True):
        delta = _validated_delta(data.get("time_delta_seconds"))
        features.append({
            "source_event": source, "target_event": target,
            "time_delta_seconds": delta, "temporal_proximity": _proximity(delta),
            "same_incident_window": data.get("same_incident_window"),
            "temporal_order": data.get("temporal_order", "before"),
            "relationship_type": data.get("relationship_type", data.get("relationship")),
            "candidate_predecessor": source, "candidate_successor": target,
        })
    return features


def extract_dependency_features(graph: nx.DiGraph) -> dict[str, dict[str, Any]]:
    """For consumer->provider edges, providers are dependencies; reverse edges are dependents."""
    _require_directed(graph, "dependency graph")
    features = {}
    for service in graph.nodes:
        providers = list(graph.successors(service))
        dependents = list(graph.predecessors(service))
        features[service] = {
            "upstream_count": graph.in_degree(service),
            "downstream_count": graph.out_degree(service),
            "provider_count": len(providers), "dependent_count": len(dependents),
            "providers": providers, "dependents": dependents,
            "dependency_direction": "consumer_to_provider",
            "downstream_service_count": len(dependents),
            "upstream_service_count": len(providers),
            "affected_service_count": len(nx.descendants(graph.reverse(copy=False), service)),
        }
    return features


def extract_propagation_features(propagation_paths: list[dict[str, Any]]) -> list[dict[str, Any]]:
    features = []
    for path in propagation_paths:
        delta = _validated_delta(path.get("time_delta_seconds"))
        features.append({
            "source_event": path.get("source_event"), "target_event": path.get("target_event"),
            "source_service": path["source_service"], "target_service": path["target_service"],
            "propagation_delay_seconds": delta,
            "temporal_proximity": _proximity(delta),
            "hop_count": path.get("hop_count", 0),
            "dependency_distance": path.get("dependency_distance", path.get("hop_count", 0)),
            "dependency_direction": path.get("dependency_direction", "dependency_to_dependent"),
            "dependency_path": path.get("dependency_path", []),
            "same_incident_window": path.get("same_incident_window"),
            "graph_source": path.get("graph_source", "temporal_graph+configured_dependency_graph"),
            "dependency_provenance": path.get("dependency_provenance", []),
        })
    return features


def extract_service_onset_features(
    temporal_graph: nx.DiGraph,
    dependency_graph: nx.DiGraph,
    error_severities: Iterable[str] = ("ERROR", "CRITICAL", "FATAL"),
) -> dict[str, dict[str, Any]]:
    """Per-service failure-onset features for candidate ranking.

    ``onset_rank`` is a dense, tie-aware rank of the first error instant (1 = earliest); services
    that first fail at the same instant share a rank, and services with no timestamped error
    have ``None``.

    These are *measured descriptors*, not causal claims. ``has_earlier_failing_provider``
    only says a provider of this service (consumer -> provider edge) showed an error
    strictly earlier; it does not say that provider caused this service's errors.
    Events without a timestamp count toward ``error_event_count`` but never toward
    onset ordering.
    """
    _require_directed(temporal_graph, "temporal graph")
    _require_directed(dependency_graph, "dependency graph")
    if isinstance(error_severities, str):
        raise ValueError("error_severities must be an iterable of severity names")
    levels = {str(x).strip().upper() for x in error_severities}

    stats: dict[str, dict[str, Any]] = {}
    for _, data in temporal_graph.nodes(data=True):
        service = data.get("service")
        level = data.get("severity") or data.get("level")
        if not isinstance(service, str) or not service.strip():
            continue
        if not isinstance(level, str) or level.strip().upper() not in levels:
            continue
        entry = stats.setdefault(service, {"count": 0, "first": None})
        entry["count"] += 1
        stamp = data.get("timestamp")
        if stamp is not None and (entry["first"] is None or stamp < entry["first"]):
            entry["first"] = stamp

    # Tie-aware (dense) ranking: services whose first error is at the *same instant* share a
    # rank. Service-name order is never used as evidence that one failed earlier.
    distinct_onsets = sorted({e["first"] for e in stats.values() if e["first"] is not None})
    onset_position = {stamp: i + 1 for i, stamp in enumerate(distinct_onsets)}
    rank = {s: onset_position[e["first"]] for s, e in stats.items() if e["first"] is not None}

    features: dict[str, dict[str, Any]] = {}
    for service, entry in stats.items():
        providers = list(dependency_graph.successors(service)) if service in dependency_graph else []
        earlier = [
            p for p in providers
            if p in stats and entry["first"] is not None and stats[p]["first"] is not None
            and stats[p]["first"] < entry["first"]
        ]
        features[service] = {
            "error_event_count": entry["count"],
            "first_error_timestamp": entry["first"],
            "onset_rank": rank.get(service),
            "failing_provider_count": sum(1 for p in providers if p in stats),
            "has_earlier_failing_provider": bool(earlier),
            "earlier_failing_providers": sorted(earlier),
        }
    return features
