"""Review-1 checklist tests for Member 2: temporal windows, direction, multi-hop."""
from __future__ import annotations

import pytest

from src.graphs import PropagationAnalyzer, ServiceDependencyGraph, TemporalEventGraph
from src.graphs.features import extract_service_onset_features

ERR = {"ERROR", "CRITICAL", "FATAL"}


def ev(eid, ts, service, severity="ERROR", **kw):
    row = {"event_id": eid, "service": service, "severity": severity, "message": eid}
    if ts is not None:
        row["timestamp_iso"] = f"2026-10-08T10:00:{ts:02d}+00:00"
    row.update(kw)
    return row


DEPS = [("checkout", "database"), ("payment", "checkout")]  # consumer -> provider


# ---- missing timestamps -------------------------------------------------
def test_missing_timestamp_event_is_kept_but_never_linked():
    g = TemporalEventGraph(edge_strategy="window").build(
        [ev("a", 0, "database"), ev("x", None, "checkout"), ev("b", 2, "payment")]
    )
    assert g.nodes["x"]["temporal_unavailable"] is True
    assert g.degree("x") == 0
    assert g.has_edge("a", "b")  # missing event neither blocks nor bridges


def test_all_timestamps_missing_gives_nodes_without_edges():
    g = TemporalEventGraph().build([ev("a", None, "s1"), ev("b", None, "s2")])
    assert set(g.nodes) == {"a", "b"} and g.number_of_edges() == 0


# ---- equal timestamps ---------------------------------------------------
@pytest.mark.parametrize("strategy", ["adjacent", "window"])
def test_equal_timestamps_create_no_precedence_edge(strategy):
    g = TemporalEventGraph(edge_strategy=strategy).build(
        [ev("a", 5, "database"), ev("b", 5, "checkout")]
    )
    assert g.number_of_edges() == 0


def test_equal_timestamps_do_not_hide_later_event():
    g = TemporalEventGraph(edge_strategy="window").build(
        [ev("a", 5, "database"), ev("b", 5, "checkout"), ev("c", 6, "payment")]
    )
    assert g.has_edge("a", "c") and g.has_edge("b", "c")
    assert not g.has_edge("a", "b") and not g.has_edge("b", "a")


# ---- time window --------------------------------------------------------
def test_window_strategy_links_non_adjacent_events_within_window():
    events = [ev("a", 0, "database"), ev("noise", 1, "cache", "INFO"), ev("c", 2, "checkout")]
    adjacent = TemporalEventGraph(10).build(events)
    window = TemporalEventGraph(10, edge_strategy="window").build(events)
    assert not adjacent.has_edge("a", "c")
    assert window.has_edge("a", "c")


def test_window_strategy_respects_gap_limit():
    g = TemporalEventGraph(5, edge_strategy="window").build(
        [ev("a", 0, "database"), ev("b", 5, "checkout"), ev("c", 6, "payment"), ev("d", 30, "x")]
    )
    assert g.has_edge("a", "b")          # gap == window is inclusive
    assert not g.has_edge("a", "c")      # gap 6 > window
    assert g.has_edge("b", "c")
    assert g.degree("d") == 0            # 24s after c: outside window


def test_window_strategy_requires_finite_window_and_known_strategy():
    with pytest.raises(ValueError):
        TemporalEventGraph(None, edge_strategy="window")
    with pytest.raises(ValueError):
        TemporalEventGraph(edge_strategy="all_pairs")
    with pytest.raises(ValueError):
        TemporalEventGraph().build([ev("a", 0, "s")], max_gap_seconds=None, edge_strategy="window")


def test_default_strategy_is_unchanged_adjacent():
    assert TemporalEventGraph().edge_strategy == "adjacent"


# ---- unrelated services -------------------------------------------------
def test_unrelated_services_are_not_propagation_candidates():
    t = TemporalEventGraph(10, edge_strategy="window").build(
        [ev("a", 0, "database"), ev("b", 1, "billing")]  # billing not in dependency graph
    )
    d = ServiceDependencyGraph().build(DEPS)
    assert PropagationAnalyzer(t, d).find_propagation_paths() == []


def test_known_services_without_dependency_path_are_not_candidates():
    t = TemporalEventGraph(10, edge_strategy="window").build(
        [ev("a", 0, "database"), ev("b", 1, "search")]
    )
    d = ServiceDependencyGraph().build(DEPS + [("search", "index")])
    assert PropagationAnalyzer(t, d).find_propagation_paths() == []


# ---- dependency direction ----------------------------------------------
def test_dependency_edge_is_consumer_to_provider_with_provenance():
    d = ServiceDependencyGraph().build(DEPS)
    assert d.has_edge("checkout", "database") and not d.has_edge("database", "checkout")
    data = d["checkout"]["database"]
    assert data["dependency_direction"] == "consumer_to_provider"
    assert data["source"] == "configured_dependency_map"


def test_provider_failure_then_consumer_failure_is_candidate():
    t = TemporalEventGraph(10).build([ev("db", 0, "database"), ev("co", 1, "checkout")])
    d = ServiceDependencyGraph().build(DEPS)
    paths = PropagationAnalyzer(t, d).find_propagation_paths()
    assert [(p["source_event"], p["target_event"]) for p in paths] == [("db", "co")]
    assert paths[0]["dependency_path"] == ["database", "checkout"]


def test_consumer_failing_first_is_not_attributed_to_provider():
    t = TemporalEventGraph(10).build([ev("co", 0, "checkout"), ev("db", 1, "database")])
    d = ServiceDependencyGraph().build(DEPS)
    assert PropagationAnalyzer(t, d).find_propagation_paths() == []


def test_timestamp_order_alone_does_not_override_dependency_direction():
    # Flip the declared dependency: the same event order is no longer a candidate.
    t = TemporalEventGraph(10).build([ev("db", 0, "database"), ev("co", 1, "checkout")])
    flipped = ServiceDependencyGraph().build([("database", "checkout")])
    assert PropagationAnalyzer(t, flipped).find_propagation_paths() == []


# ---- multi-hop ---------------------------------------------------------
def test_two_hop_propagation_detected_across_intervening_event():
    events = [ev("db", 0, "database"), ev("co", 1, "checkout"), ev("pay", 2, "payment")]
    d = ServiceDependencyGraph().build(DEPS)
    adjacent = PropagationAnalyzer(TemporalEventGraph(10).build(events), d).find_propagation_paths()
    windowed = PropagationAnalyzer(
        TemporalEventGraph(10, edge_strategy="window").build(events), d
    ).find_propagation_paths()
    assert {(p["source_event"], p["target_event"]) for p in adjacent} == {("db", "co"), ("co", "pay")}
    two_hop = [p for p in windowed if p["hop_count"] == 2]
    assert [(p["source_event"], p["target_event"]) for p in two_hop] == [("db", "pay")]
    assert two_hop[0]["dependency_path"] == ["database", "checkout", "payment"]
    assert len(two_hop[0]["dependency_provenance"]) == 2


def test_multi_hop_respects_max_hops():
    events = [ev("db", 0, "database"), ev("pay", 2, "payment")]
    t = TemporalEventGraph(10, edge_strategy="window").build(events)
    d = ServiceDependencyGraph().build(DEPS)
    assert PropagationAnalyzer(t, d).find_propagation_paths(max_hops=1) == []
    assert len(PropagationAnalyzer(t, d).find_propagation_paths(max_hops=2)) == 1


# ---- source severity filter -------------------------------------------
def test_info_event_cannot_originate_candidate_when_severity_filter_set():
    events = [ev("db", 0, "database"), ev("probe", 1, "database", "INFO"), ev("co", 2, "checkout")]
    t = TemporalEventGraph(10, edge_strategy="window").build(events)
    d = ServiceDependencyGraph().build(DEPS)
    everything = PropagationAnalyzer(t, d).find_propagation_paths()
    errors_only = PropagationAnalyzer(t, d, source_severities=ERR).find_propagation_paths()
    assert {p["source_event"] for p in everything} == {"db", "probe"}
    assert {p["source_event"] for p in errors_only} == {"db"}


def test_source_severities_rejects_bare_string():
    t = TemporalEventGraph().build([])
    with pytest.raises(ValueError):
        PropagationAnalyzer(t, ServiceDependencyGraph().build([]), source_severities="ERROR")


# ---- onset features ----------------------------------------------------
def test_service_onset_features_are_ordered_and_non_causal():
    events = [ev("db", 0, "database"), ev("co", 1, "checkout"), ev("pay", 2, "payment"),
              ev("ok", 3, "search", "INFO"), ev("nt", None, "checkout")]
    t = TemporalEventGraph(10, edge_strategy="window").build(events)
    f = extract_service_onset_features(t, ServiceDependencyGraph().build(DEPS))
    assert "search" not in f  # INFO only
    assert [f[s]["onset_rank"] for s in ("database", "checkout", "payment")] == [1, 2, 3]
    assert f["checkout"]["error_event_count"] == 2          # untimed event still counted
    assert f["database"]["has_earlier_failing_provider"] is False
    assert f["payment"]["has_earlier_failing_provider"] is True
    assert f["payment"]["earlier_failing_providers"] == ["checkout"]


def test_onset_features_untimed_service_has_no_rank():
    t = TemporalEventGraph().build([ev("x", None, "checkout")])
    f = extract_service_onset_features(t, ServiceDependencyGraph().build(DEPS))
    assert f["checkout"]["onset_rank"] is None and f["checkout"]["first_error_timestamp"] is None
