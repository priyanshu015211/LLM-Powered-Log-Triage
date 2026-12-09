from src.log_intelligence import LogEvent
from src.graphs.temporal_graph import TemporalEventGraph
from src.graphs.dependency_graph import ServiceDependencyGraph
from src.graphs.propagation import PropagationAnalyzer


def _event(event_id, timestamp, service, message):
    return LogEvent(
        event_id=event_id, timestamp_iso=timestamp, severity="ERROR",
        service=service, message=message, raw=message, parser="test",
        source_file=f"{service}.log", line_number=1,
    )


def test_member1_logevent_flows_through_member2_graphs():
    events = [
        _event("evt_0123456789abcdef", "2026-10-08T10:00:00+00:00", "database", "db timeout"),
        _event("evt_1123456789abcdef", "2026-10-08T10:00:03+00:00", "payment", "payment failed"),
    ]
    temporal = TemporalEventGraph(max_gap_seconds=10).build(events)
    dependencies = ServiceDependencyGraph().build([
        {"consumer": "payment", "provider": "database", "source": "test_config", "confidence": 1.0}
    ])
    paths = PropagationAnalyzer(temporal, dependencies).find_propagation_paths(max_hops=1)
    assert list(temporal.nodes) == [events[0].event_id, events[1].event_id]
    assert temporal.has_edge(events[0].event_id, events[1].event_id)
    assert len(paths) == 1
    assert paths[0]["dependency_path"] == ["database", "payment"]
    assert paths[0]["dependency_provenance"][0]["source"] == "test_config"


def test_missing_timestamp_event_is_retained_but_not_temporally_ordered():
    event = _event("evt_0123456789abcdef", None, "database", "timestamp unavailable")
    graph = TemporalEventGraph().build([event])
    assert event.event_id in graph
    assert graph.nodes[event.event_id]["temporal_unavailable"] is True
    assert graph.number_of_edges() == 0
def test_logevent_multi_hop_with_window_strategy_and_severity_filter():
    def ev(eid, sec, service, severity="ERROR"):
        return LogEvent(
            event_id=eid, timestamp_iso=f"2026-10-08T10:00:{sec:02d}+00:00", severity=severity,
            service=service, message=f"{service} msg", raw=f"{service} msg", parser="test",
            source_file=f"{service}.log", line_number=1,
        )

    events = [
        ev("evt_00000000000000a1", 0, "database"),
        ev("evt_00000000000000a2", 1, "database", "INFO"),   # benign probe
        ev("evt_00000000000000a3", 2, "checkout"),
        ev("evt_00000000000000a4", 3, "payment"),
    ]
    temporal = TemporalEventGraph(10, edge_strategy="window").build(events)
    deps = ServiceDependencyGraph().build([("checkout", "database"), ("payment", "checkout")])
    paths = PropagationAnalyzer(
        temporal, deps, source_severities={"ERROR", "CRITICAL", "FATAL"}
    ).find_propagation_paths()
    pairs = {(p["source_event"][-2:], p["target_event"][-2:], p["hop_count"]) for p in paths}
    assert ("a1", "a4", 2) in pairs            # database -> checkout -> payment
    assert all(p["source_event"] != "evt_00000000000000a2" for p in paths)
