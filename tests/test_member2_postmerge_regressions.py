"""Regression coverage for post-merge Member 2 compatibility fixes."""
from __future__ import annotations

import pytest

from src.graphs.pipeline import (
    Member2Config,
    Member2InputError,
    data_quality_report,
    run_member2,
)


def _record(event_id: str, *, service="api", severity="ERROR", second=0, level=None):
    record = {
        "event_id": event_id,
        "service": service,
        "severity": severity,
        "message": "request failed",
        "timestamp_iso": f"2026-10-08T10:00:{second:02d}+00:00" if second is not None else None,
    }
    if level is not None:
        record["level"] = level
    return record


def test_missing_severity_does_not_remove_event_from_temporal_ordering():
    report = data_quality_report([_record("e1", severity=None)])
    assert report["missing_severity"] == 1
    assert report["usable_for_temporal_ordering"] == 1
    # Historical metric remains timestamp + service; severity-aware eligibility is separate.
    assert report["usable_for_propagation"] == 1
    assert report["usable_for_severity_aware_propagation"] == 0


@pytest.mark.parametrize(
    "field,value",
    [
        ("service", ["api"]),
        ("service", {"name": "api"}),
        ("severity", ["ERROR"]),
        ("severity", {"level": "ERROR"}),
    ],
)
def test_invalid_service_and_severity_types_are_rejected(field, value):
    record = _record("e1")
    record[field] = value
    with pytest.raises(Member2InputError):
        run_member2([record], [], Member2Config())


def test_service_names_are_trimmed_in_temporal_graph_nodes_without_mutating_input():
    records = [
        _record("e1", service=" api ", second=0),
        _record("e2", service="worker ", second=1),
    ]
    original_services = [row["service"] for row in records]

    result = run_member2(records, [], Member2Config(edge_strategy="adjacent"))

    graph = result["temporal_graph"]
    assert graph.nodes["e1"]["service"] == "api"
    assert graph.nodes["e2"]["service"] == "worker"
    assert [row["service"] for row in records] == original_services


def test_level_field_counts_as_severity_when_severity_is_absent_or_blank():
    record = _record("e1", severity=" ", level="ERROR")
    report = data_quality_report([record])
    assert report["missing_severity"] == 0
    assert report["invalid_severity"] == 0
    assert report["usable_for_severity_aware_propagation"] == 1

    result = run_member2([record], [], Member2Config())
    assert result["temporal_graph"].nodes["e1"]["severity"] == "ERROR"
    assert result["temporal_graph"].nodes["e1"]["level"] == "ERROR"


def test_temporal_ablation_keeps_nodes_and_skips_edge_limit():
    records = [
        _record("e1", service="api", second=0),
        _record("e2", service="api", second=1),
    ]
    config = Member2Config(
        edge_strategy="window",
        max_gap_seconds=60.0,
        max_temporal_edges=0,
        enable_temporal=False,
    )
    result = run_member2(records, [], config)
    graph = result["temporal_graph"]
    assert graph.number_of_nodes() == 2
    assert graph.number_of_edges() == 0
    assert result["temporal_features"] == []


def test_temporal_ablation_does_not_call_window_pair_builder(monkeypatch):
    from src.graphs.temporal_graph import TemporalEventGraph

    def fail(*_args, **_kwargs):
        raise AssertionError("window pair generation should be skipped")

    monkeypatch.setattr(TemporalEventGraph, "_window_pairs", fail)
    records = [_record("e1", second=0), _record("e2", second=1)]
    result = run_member2(
        records,
        [],
        Member2Config(edge_strategy="window", enable_temporal=False),
    )
    assert result["temporal_graph"].number_of_nodes() == 2
    assert result["temporal_graph"].number_of_edges() == 0


def test_temporal_ordering_eligibility_is_independent_of_service_availability():
    report = data_quality_report([_record("e1", service=None, severity="ERROR")])
    assert report["usable_for_temporal_ordering"] == 1
    assert report["usable_for_propagation"] == 0
    assert report["usable_for_severity_aware_propagation"] == 0
