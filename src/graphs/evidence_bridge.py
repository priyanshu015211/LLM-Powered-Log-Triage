"""Bridge Member 2 propagation paths to Member 3's explicit evidence annotations.

Member 3's adapters never infer polarity or score; they require explicit annotations.
This module is where Member 2 supplies them, using documented, deterministic rules:

* Candidate = the *earlier* event of the path (the provider-side event).
* ``polarity="supporting"``: a provider-side error preceding a dependent consumer error,
  inside the window, is consistent with that event being an upstream root-cause candidate.
  This is a heuristic signal, NOT causal proof.
* ``score = max(0, 1 - time_delta / window)`` (closer in time -> higher), in [0, 1].
* Direct dependency annotations (hop_count == 1) are emitted for the dependency adapter,
  which requires a direct service edge. Multi-hop paths get a temporal annotation only,
  with the full ``dependency_path`` in metadata.

Edge directions (they are deliberately opposite):

* temporal annotation: ``source_event_id`` = earlier provider event, ``target_event_id`` = later
  consumer event (chronological order, provider -> consumer).
* dependency annotation: ``source_event_id`` = consumer event, ``target_event_id`` = provider
  event (service-graph convention ``consumer -> provider``, e.g. checkout -> database).
* in both, ``candidate_event_id`` is the earlier provider event.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence


def _score(delta: float, window: float) -> float:
    if window <= 0:
        raise ValueError("window must be positive")
    return round(max(0.0, min(1.0, 1.0 - float(delta) / float(window))), 6)


def annotations_from_propagation(
    paths: Sequence[Mapping[str, Any]], *, window_seconds: float
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return ``(temporal_annotations, dependency_annotations)`` in stable order."""
    temporal: list[dict[str, Any]] = []
    dependency: list[dict[str, Any]] = []
    ordered = sorted(paths, key=lambda p: (p["source_event"], p["target_event"]))
    for p in ordered:
        score = _score(p["time_delta_seconds"], window_seconds)
        reason = (
            f"Heuristic: {p['source_service']} event preceded dependent "
            f"{p['target_service']} event by {p['time_delta_seconds']:.1f}s "
            f"via {' -> '.join(p['dependency_path'])} (candidate relationship, not proof)."
        )
        candidate = p["source_event"]          # earlier provider-side event, in both annotations
        common = {
            "candidate_event_id": candidate,
            "polarity": "supporting",
            "score": score,
            "reason": reason,
        }
        temporal.append({
            "source_event_id": p["source_event"],    # provider (earlier) -> consumer (later)
            "target_event_id": p["target_event"],
            **common,
            "metadata": {"dependency_path": list(p["dependency_path"]), "hop_count": p["hop_count"]},
        })
        if p["hop_count"] == 1:
            dependency.append({
                "source_event_id": p["target_event"],   # consumer -> provider (dependency edge)
                "target_event_id": p["source_event"],
                **common,
            })
    return temporal, dependency


def candidate_ids_from_propagation(
    paths: Sequence[Mapping[str, Any]], temporal_graph: Any
) -> list[str]:
    """Distinct path-source events, ordered by timestamp then id (stable)."""
    ids = {p["source_event"] for p in paths}
    def key(eid: str):
        stamp = temporal_graph.nodes[eid].get("timestamp")
        return (stamp is None, stamp.timestamp() if stamp is not None else 0.0, eid)
    return sorted(ids, key=key)
