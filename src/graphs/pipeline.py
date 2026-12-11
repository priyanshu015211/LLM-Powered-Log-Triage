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
from .temporal_graph import TemporalEventGraph, event_timestamp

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
    # Resource guard for dense 'window' graphs: ~430 B/edge, so 1M edges is roughly 0.4-0.5 GB.
    # Exceeding it raises TemporalGraphLimitError instead of exhausting memory. None = no limit.
    max_temporal_edges: int | None = 1_000_000


class Member2InputError(ValueError):
    """Input records contain unsafe graph fields (bad/missing/duplicate IDs, invalid timestamps,
    or non-string service/severity values). ``data_quality`` holds the full report."""

    def __init__(self, message: str, data_quality: dict[str, Any]) -> None:
        super().__init__(message)
        self.data_quality = data_quality


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def data_quality_report(records: Sequence[Any]) -> dict[str, Any]:
    """Counts that decide how much of a log can take part in temporal/dependency reasoning.

    Safe on malformed input (non-mapping records, unhashable IDs, non-string fields): every
    problem is counted instead of raising. "Missing" means absent / ``None`` (or, for IDs,
    services and severities, a blank string); "invalid" means present but malformed (wrong type,
    or a blank / unparseable / offset-less / contradictory timestamp). When ``severity`` is
    absent or blank, ``level`` is used as its fallback. A non-empty timestamp string is only
    counted as usable when it actually parses.

    ``usable_for_temporal_ordering`` requires a valid timestamp. The historical
    ``usable_for_propagation`` metric retains its original timestamp-plus-service meaning;
    ``usable_for_severity_aware_propagation`` additionally requires a usable severity/level.
    """
    n = len(records)
    r = {
        "events": n, "invalid_records": 0,
        "missing_event_id": 0, "invalid_event_id": 0, "duplicate_event_ids": 0,
        "missing_timestamp": 0, "invalid_timestamp": 0,
        "missing_service": 0, "invalid_service": 0,
        "missing_severity": 0, "invalid_severity": 0,
    }
    services: set[str] = set()
    seen_ids: set[str] = set()
    usable_temporal = 0
    usable_propagation = 0
    usable_severity_aware = 0
    for record in records:
        if not isinstance(record, Mapping):
            r["invalid_records"] += 1
            continue
        event_id = record.get("event_id")
        if _is_blank(event_id):
            r["missing_event_id"] += 1
        elif not isinstance(event_id, str):
            r["invalid_event_id"] += 1
        elif event_id in seen_ids:
            r["duplicate_event_ids"] += 1
        else:
            seen_ids.add(event_id)

        timestamp_ok = False
        # Mirror the graph builder: only ``None`` means "no timestamp"; a blank string is malformed.
        if record.get("timestamp_iso") is None and record.get("timestamp") is None:
            r["missing_timestamp"] += 1
        else:
            try:
                timestamp_ok = event_timestamp(record, event_id) is not None
            except ValueError:
                r["invalid_timestamp"] += 1

        service = record.get("service")
        service_ok = False
        if _is_blank(service):
            r["missing_service"] += 1
        elif not isinstance(service, str):
            r["invalid_service"] += 1
        else:
            service_ok = True
            services.add(service.strip())

        # Member 1's canonical `level` is a supported fallback when `severity` is
        # absent or blank. A malformed, non-blank severity remains an error rather
        # than being silently hidden by a valid fallback field.
        severity = record.get("severity")
        if _is_blank(severity):
            severity = record.get("level")
        severity_ok = isinstance(severity, str) and bool(severity.strip())
        if _is_blank(severity):
            r["missing_severity"] += 1
        elif not isinstance(severity, str):
            r["invalid_severity"] += 1

        if timestamp_ok:
            usable_temporal += 1
        if timestamp_ok and service_ok:
            usable_propagation += 1
        if timestamp_ok and service_ok and severity_ok:
            usable_severity_aware += 1
    r["services"] = sorted(services)
    # Keep the historical metric stable: it has always meant timestamp + service.
    r["usable_for_temporal_ordering"] = usable_temporal
    r["usable_for_propagation"] = usable_propagation
    r["usable_for_severity_aware_propagation"] = usable_severity_aware
    r["usable_fraction"] = round(usable_propagation / n, 6) if n else 0.0
    return r


_FATAL_QUALITY_KEYS = (
    "invalid_records", "missing_event_id", "invalid_event_id", "duplicate_event_ids",
    "invalid_timestamp", "invalid_service", "invalid_severity",
)


def validate_records(records: Sequence[Any]) -> dict[str, Any]:
    """Return the data-quality report, raising ``Member2InputError`` if graph building is unsafe.

    Duplicate IDs would make graph nodes overwrite each other, and missing/malformed IDs or
    unparseable timestamps make node identity or chronology untrustworthy. Non-string service
    and severity values are rejected rather than implicitly stringified. Missing timestamps,
    services or severities are *not* fatal: those events stay in the graph but have reduced
    eligibility for temporal ordering or propagation.
    """
    report = data_quality_report(records)
    problems = [f"{k}={report[k]}" for k in _FATAL_QUALITY_KEYS if report[k]]
    if problems:
        raise Member2InputError(
            "invalid input for Member 2 graph construction (" + ", ".join(problems) + ")", report
        )
    return report


def run_member2(
    records: Sequence[Mapping[str, Any]],
    dependencies: Sequence[Any],
    config: Member2Config = Member2Config(),
) -> dict[str, Any]:
    """Build graphs, find propagation, compute features. Respects the ablation switches.

    Raises ``Member2InputError`` (a ``ValueError``; its ``data_quality`` attribute holds the
    report) *before* any graph is built if event IDs are missing, malformed or duplicated,
    records are not mappings, timestamps are invalid, or service/severity values have invalid
    types. Missing service/severity/timestamp values remain non-fatal and are counted in the
    report.
    """
    quality = validate_records(records)

    # Normalize on private shallow copies: graph-facing values are canonicalized
    # without changing dictionaries owned by the caller. Missing/blank severity
    # falls back to Member 1's `level` field.
    normalized_records: list[dict[str, Any]] = []
    for record in records:
        normalized = dict(record)
        service = normalized.get("service")
        if isinstance(service, str):
            normalized["service"] = service.strip()
        level = normalized.get("level")
        if isinstance(level, str):
            normalized["level"] = level.strip()
        severity = normalized.get("severity")
        if isinstance(severity, str):
            severity = severity.strip()
        if _is_blank(severity):
            fallback_level = normalized.get("level")
            if isinstance(fallback_level, str) and fallback_level.strip():
                severity = fallback_level.strip()
        if severity is not None or "severity" in normalized or "level" in normalized:
            normalized["severity"] = severity
        normalized_records.append(normalized)

    temporal = TemporalEventGraph(
        config.max_gap_seconds, edge_strategy=config.edge_strategy, max_edges=config.max_temporal_edges,
    ).build(normalized_records, include_edges=config.enable_temporal)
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
        "data_quality": quality,
    }
