import json
from pathlib import Path

import pytest

from src.graphs.dependency_sources import (
    INFERRED_SOURCE, infer_dependencies_from_messages, load_dependency_file,
)
from src.graphs.pipeline import Member2Config, data_quality_report, run_member2

ROOT = Path(__file__).resolve().parents[1]


def rec(eid, sec, service, severity="ERROR", message="m"):
    r = {"event_id": eid, "severity": severity, "message": message}
    if service is not None:
        r["service"] = service
    if sec is not None:
        r["timestamp_iso"] = f"2026-10-08T10:00:{sec:02d}+00:00"
    return r


RECORDS = [rec("db", 0, "database"), rec("co", 1, "checkout"), rec("pay", 2, "payment")]
DEPS = [("checkout", "database"), ("payment", "checkout")]


# ---- dependency sources
def test_load_json_list_and_wrapped_and_csv(tmp_path):
    rows = [{"consumer": "a", "provider": "b"}]
    (tmp_path / "l.json").write_text(json.dumps(rows))
    (tmp_path / "w.json").write_text(json.dumps({"dependencies": rows}))
    (tmp_path / "d.csv").write_text("consumer,provider,confidence\na,b,0.7\n")
    assert load_dependency_file(tmp_path / "l.json") == load_dependency_file(tmp_path / "w.json")
    csv_row = load_dependency_file(tmp_path / "d.csv")[0]
    assert csv_row["consumer"] == "a" and csv_row["confidence"] == 0.7


def test_load_rejects_bad_type_and_incomplete_rows(tmp_path):
    (tmp_path / "x.yaml").write_text("a: b")
    with pytest.raises(ValueError):
        load_dependency_file(tmp_path / "x.yaml")
    (tmp_path / "bad.json").write_text(json.dumps([{"consumer": "a"}]))
    with pytest.raises(ValueError):
        load_dependency_file(tmp_path / "bad.json")


def test_infer_from_messages_direction_counts_and_cap():
    ev = [rec("1", 0, "checkout", message="Request to database timed out"),
          rec("2", 1, "checkout", message="database unreachable"),
          rec("3", 2, "database", message="database pool exhausted"),   # self-mention ignored
          rec("4", 3, "api", message="uses databases heavily")]          # whole-word only
    out = infer_dependencies_from_messages(ev)
    assert out == [{"consumer": "checkout", "provider": "database", "source": INFERRED_SOURCE,
                    "confidence": round(2 / 3, 6), "observation_count": 2}]
    many = [rec(str(i), 0, "a", message="calls b") for i in range(100)] + [rec("z", 0, "b")]
    assert infer_dependencies_from_messages(many)[0]["confidence"] == 0.9   # never fully trusted


def test_infer_min_observations_and_validation():
    ev = [rec("1", 0, "a", message="calls b"), rec("2", 0, "b")]
    assert infer_dependencies_from_messages(ev, min_observations=2) == []
    with pytest.raises(ValueError):
        infer_dependencies_from_messages(ev, min_observations=0)


def test_inferred_edge_keeps_source_in_graph():
    from src.graphs import ServiceDependencyGraph
    g = ServiceDependencyGraph().build(infer_dependencies_from_messages(
        [rec("1", 0, "checkout", message="database timed out"), rec("2", 0, "database")]))
    assert g["checkout"]["database"]["source"] == INFERRED_SOURCE


# ---- pipeline + ablation switches
def test_pipeline_full_run_has_multi_hop_and_features():
    r = run_member2(RECORDS, DEPS)
    assert {tuple(p["dependency_path"]) for p in r["propagation_paths"]} >= {("database", "checkout", "payment")}
    assert r["service_onset_features"]["database"]["onset_rank"] == 1


def test_ablation_without_dependency_gives_no_paths():
    r = run_member2(RECORDS, DEPS, Member2Config(enable_dependency=False))
    assert r["propagation_paths"] == [] and r["dependency_graph"].number_of_edges() == 0


def test_ablation_without_temporal_gives_no_paths_but_keeps_nodes():
    r = run_member2(RECORDS, DEPS, Member2Config(enable_temporal=False))
    assert r["propagation_paths"] == [] and r["temporal_graph"].number_of_nodes() == 3
    assert r["temporal_graph"].number_of_edges() == 0


def test_smaller_window_never_adds_edges():
    edges = [run_member2(RECORDS, DEPS, Member2Config(max_gap_seconds=w))["temporal_graph"].number_of_edges()
             for w in (0.5, 1, 2, 10)]
    assert edges == sorted(edges)


def test_config_is_frozen_and_reproducible():
    c = Member2Config()
    with pytest.raises(Exception):
        c.max_gap_seconds = 5
    a = run_member2(RECORDS, DEPS, c)["propagation_paths"]
    assert a == run_member2(RECORDS, DEPS, c)["propagation_paths"]


# ---- data quality
def test_data_quality_counts_missing_and_duplicates():
    recs = [rec("a", 0, "s"), rec("a", None, "s"), rec("b", 1, None), {"event_id": "c", "message": "x"}]
    q = data_quality_report(recs)
    assert (q["events"], q["missing_timestamp"], q["missing_service"], q["missing_severity"]) == (4, 2, 2, 1)
    assert q["duplicate_event_ids"] == 1 and q["usable_for_propagation"] == 1 and q["usable_fraction"] == 0.25
    assert data_quality_report([])["usable_fraction"] == 0.0


# ---- real trace-derived dependencies (RCAEval adapter output)
def _trace_file(tmp_path, **over):
    data = {"direction_convention": "consumer_service -> dependency_service",
            "edges": [{"consumer_service": "frontend", "dependency_service": "checkout", "call_count": 9},
                      {"consumer_service": "checkout", "dependency_service": "checkout", "call_count": 3},
                      {"consumer_service": "checkout", "dependency_service": "cart", "call_count": 1}]}
    data.update(over)
    p = tmp_path / "service_dependencies.json"
    p.write_text(json.dumps(data))
    return p


def test_load_trace_dependencies_direction_counts_and_self_edges(tmp_path):
    from src.graphs.dependency_sources import TRACE_SOURCE, load_trace_dependencies
    out = load_trace_dependencies(_trace_file(tmp_path))
    assert out == [
        {"consumer": "frontend", "provider": "checkout", "source": TRACE_SOURCE, "confidence": 0.9, "observation_count": 9},
        {"consumer": "checkout", "provider": "cart", "source": TRACE_SOURCE, "confidence": 0.5, "observation_count": 1},
    ]


@pytest.mark.parametrize("over", [
    {"direction_convention": "callee -> caller"},
    {"edges": "nope"},
    {"edges": [{"consumer_service": "a", "dependency_service": "b", "call_count": 0}]},
    {"edges": [{"consumer_service": "a", "call_count": 2}]},
])
def test_load_trace_dependencies_rejects_bad_files(tmp_path, over):
    from src.graphs.dependency_sources import load_trace_dependencies
    with pytest.raises(ValueError):
        load_trace_dependencies(_trace_file(tmp_path, **over))


# ---- request-flow dependency inference + target severity filter (found via real data)
def test_request_flow_inference_direction_counts_and_cap():
    from src.graphs.dependency_sources import REQUEST_FLOW_SOURCE, infer_dependencies_from_request_flow
    ev = []
    for i in range(30):
        ev += [{"service": "api", "timestamp_iso": f"2026-01-01T00:{i:02d}:00+00:00", "attributes": {"request_id": f"r{i}"}},
               {"service": "compute", "timestamp_iso": f"2026-01-01T00:{i:02d}:05+00:00", "request_id": f"r{i}"}]
    ev += [{"service": "api", "timestamp_iso": "2026-01-02T00:00:00+00:00", "attributes": {"request_id": "solo"}},
           {"service": "api", "timestamp_iso": None, "attributes": {"request_id": "x"}}]
    out = infer_dependencies_from_request_flow(ev)
    assert out == [{"consumer": "api", "provider": "compute", "source": REQUEST_FLOW_SOURCE,
                    "confidence": 0.8, "observation_count": 30}]
    assert infer_dependencies_from_request_flow(ev[:2], min_observations=2) == []
    with pytest.raises(ValueError):
        infer_dependencies_from_request_flow(ev, min_observations=0)


def test_target_severities_filters_affected_event_only():
    from src.graphs import PropagationAnalyzer, ServiceDependencyGraph, TemporalEventGraph
    events = [rec("db", 0, "database"), rec("co_info", 1, "checkout", "INFO"), rec("co_err", 2, "checkout", "ERROR")]
    t = TemporalEventGraph(10, edge_strategy="window").build(events)
    d = ServiceDependencyGraph().build(DEPS)
    allp = PropagationAnalyzer(t, d).find_propagation_paths()
    errp = PropagationAnalyzer(t, d, target_severities={"error"}).find_propagation_paths()
    assert {p["target_event"] for p in allp} == {"co_info", "co_err"}
    assert {p["target_event"] for p in errp} == {"co_err"}
    with pytest.raises(ValueError):
        PropagationAnalyzer(t, d, target_severities="ERROR")


def test_config_target_severities_default_keeps_original_behaviour():
    assert Member2Config().target_severities is None
    r = run_member2([rec("db", 0, "database"), rec("co", 1, "checkout", "INFO")], DEPS)
    assert len(r["propagation_paths"]) == 1
    r2 = run_member2([rec("db", 0, "database"), rec("co", 1, "checkout", "INFO")], DEPS,
                     Member2Config(target_severities=("ERROR",)))
    assert r2["propagation_paths"] == []
