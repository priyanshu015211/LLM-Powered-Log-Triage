"""Regression tests for the Member 2 PR review (bugs 1-10 and Part C/D items)."""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone

import pytest

from src.datasets.loghub_parsers import ingest_loghub
from src.evidence import dependency_links_from_graphs, temporal_links_from_graph
from src.graphs import (
    Member2Config, Member2InputError, PropagationAnalyzer, ServiceDependencyGraph,
    TemporalEventGraph, TemporalGraphLimitError, data_quality_report, run_member2,
)
from src.graphs.dependency_sources import (
    HEURISTIC_SOURCES, INFERRED_SOURCE, REQUEST_FLOW_SOURCE, infer_dependencies_from_messages,
    infer_dependencies_from_request_flow, is_heuristic_source, load_dependency_file,
)
from src.graphs.evidence_bridge import annotations_from_propagation
from src.graphs.features import extract_service_onset_features

ERRORS = ("ERROR", "CRITICAL", "FATAL")


def rec(eid, sec, service, severity="ERROR", message="m", **extra):
    r = {"event_id": eid, "severity": severity, "message": message, **extra}
    if service is not None:
        r["service"] = service
    if sec is not None:
        r["timestamp_iso"] = f"2026-10-08T10:00:{sec:02d}+00:00"
    return r


DEPS = [("checkout", "database"), ("payment", "checkout")]


# ===================== Bug 1: annotation direction =====================
def test_bridge_temporal_is_provider_to_consumer_and_dependency_is_consumer_to_provider():
    events = [rec("db", 0, "database"), rec("co", 1, "checkout")]
    t = TemporalEventGraph(10, edge_strategy="window").build(events)
    d = ServiceDependencyGraph().build([("checkout", "database")])
    paths = PropagationAnalyzer(t, d, source_severities=ERRORS, target_severities=ERRORS).find_propagation_paths()
    assert len(paths) == 1
    temporal_ann, dependency_ann = annotations_from_propagation(paths, window_seconds=10)

    (ta,), (da,) = temporal_ann, dependency_ann
    assert (ta["source_event_id"], ta["target_event_id"]) == ("db", "co")      # database -> checkout
    assert (da["source_event_id"], da["target_event_id"]) == ("co", "db")      # checkout -> database
    assert ta["candidate_event_id"] == da["candidate_event_id"] == "db"        # earlier provider event

    t_links = temporal_links_from_graph(t, temporal_ann)
    d_links = dependency_links_from_graphs(t, d, dependency_ann)
    assert len(t_links) == 1 and len(d_links) == 1
    assert (t_links[0].source_event_id, t_links[0].target_event_id) == ("db", "co")
    assert (d_links[0].source_event_id, d_links[0].target_event_id) == ("co", "db")
    assert d_links[0].candidate_event_id == t_links[0].candidate_event_id == "db"


# ===================== Bug 2 / 10: event ID validation =====================
def test_valid_unique_ids_run_cleanly():
    out = run_member2([rec("a", 0, "database"), rec("b", 1, "checkout")], DEPS)
    assert out["data_quality"]["duplicate_event_ids"] == 0
    assert len(out["propagation_paths"]) == 1


@pytest.mark.parametrize("bad, key", [
    ([rec("a", 0, "database"), rec("a", 1, "checkout")], "duplicate_event_ids"),
    ([rec("a", 0, "database"), {"service": "checkout", "severity": "ERROR"}], "missing_event_id"),
    ([rec("a", 0, "database"), {**rec("b", 1, "checkout"), "event_id": None}], "missing_event_id"),
    ([rec("a", 0, "database"), {**rec("b", 1, "checkout"), "event_id": "  "}], "missing_event_id"),
    ([rec("a", 0, "database"), {**rec("b", 1, "checkout"), "event_id": 7}], "invalid_event_id"),
    ([rec("a", 0, "database"), {**rec("b", 1, "checkout"), "event_id": ["x"]}], "invalid_event_id"),  # unhashable
    ([rec("a", 0, "database"), "not a record"], "invalid_records"),
    ([rec("a", 0, "database"), {**rec("b", 1, "checkout"), "timestamp_iso": "not-a-time"}], "invalid_timestamp"),
])
def test_run_member2_rejects_bad_input_before_building_any_graph(monkeypatch, bad, key):
    def boom(*a, **k):
        raise AssertionError("graph construction must not start on invalid input")
    monkeypatch.setattr("src.graphs.pipeline.TemporalEventGraph", boom)
    with pytest.raises(Member2InputError) as exc:
        run_member2(bad, DEPS)
    assert exc.value.data_quality[key] >= 1
    assert isinstance(exc.value, ValueError)


def test_data_quality_report_does_not_crash_on_malformed_input_and_counts_each_problem():
    recs = [
        rec("ok", 0, "database"),
        rec("ok", 1, "checkout"),                                        # duplicate
        {**rec("l", 2, "checkout"), "event_id": ["l"]},                  # unhashable id
        {"service": "x"},                                                # missing id
        42,                                                              # not a mapping
        {**rec("t1", 3, "a"), "timestamp_iso": "garbage"},               # invalid timestamp
        {**rec("t2", 4, "a"), "timestamp_iso": "2026-10-08T10:00:00"},   # naive -> no instant
        {**rec("t3", 5, "a"), "timestamp_iso": ""},                      # blank string is malformed
        {**rec("s1", 6, 99)},                                            # non-string service
        {**rec("v1", 7, "a"), "severity": 5},                            # non-string severity
    ]
    q = data_quality_report(recs)
    assert q["events"] == 10 and q["invalid_records"] == 1
    assert q["duplicate_event_ids"] == 1 and q["invalid_event_id"] == 1 and q["missing_event_id"] == 1
    assert q["invalid_timestamp"] == 3 and q["missing_timestamp"] == 1   # only {"service": "x"} has none
    assert q["invalid_service"] == 1 and q["invalid_severity"] == 1
    # malformed timestamps are never counted as usable
    # usable = parseable timestamp AND string service: ok, ok(dup), l, v1
    assert q["usable_for_propagation"] == 4 and q["usable_fraction"] == 0.4


# ===================== Bug 3: request-flow timestamp ordering =====================
def flow(*items, rid="r1"):
    return [{"service": s, "timestamp_iso": ts, "request_id": rid} for s, ts in items]


def edges(events, **kw):
    return {(d["consumer"], d["provider"]): d["observation_count"]
            for d in infer_dependencies_from_request_flow(events, min_observations=1, **kw)}


def test_request_flow_equal_timestamps_across_services_invent_no_direction():
    t = "2026-01-01T10:00:00+00:00"
    assert edges(flow(("zeta", t), ("alpha", t))) == {}            # alphabetical order is not evidence
    assert edges(flow(("alpha", t), ("zeta", t))) == {}


def test_request_flow_equal_timestamps_within_one_service_are_fine():
    ev = flow(("api", "2026-01-01T10:00:00+00:00"), ("api", "2026-01-01T10:00:00+00:00"),
              ("db", "2026-01-01T10:00:01+00:00"))
    assert edges(ev) == {("api", "db"): 1}                          # counted once, not twice


def test_request_flow_same_instant_with_different_utc_offsets_is_a_tie():
    ev = flow(("zeta", "2026-01-01T10:00:00+00:00"), ("alpha", "2026-01-01T15:30:00+05:30"))
    assert edges(ev) == {}


def test_request_flow_orders_by_real_instant_not_by_string():
    # string order says B first ("...09:00:00-02:00" < "...10:30:00+00:00"); real instants say A first.
    ev = flow(("B", "2026-01-01T09:00:00-02:00"), ("A", "2026-01-01T10:30:00+00:00"))
    assert edges(ev) == {("A", "B"): 1}


def test_request_flow_across_a_date_boundary():
    ev = flow(("A", "2026-01-01T23:59:59+00:00"), ("B", "2026-01-02T00:00:01+00:00"))
    assert edges(ev) == {("A", "B"): 1}
    # string order puts B ("2026-01-01T23:00...") before A ("2026-01-02T00:30...+02:00"), instants say A first
    ev = flow(("B", "2026-01-01T23:00:00+00:00"), ("A", "2026-01-02T00:30:00+02:00"))
    assert edges(ev) == {("A", "B"): 1}


def test_request_flow_ignores_invalid_missing_and_offsetless_timestamps():
    ev = flow(("A", "2026-01-01T10:00:00+00:00"), ("X", "garbage"), ("Y", None), ("Z", "2026-01-01T10:00:02"),
              ("B", "2026-01-01T10:00:05+00:00"))
    assert edges(ev) == {("A", "B"): 1}


def test_request_flow_multi_service_tier_is_ambiguous_and_skipped():
    ev = flow(("A", "2026-01-01T10:00:00+00:00"), ("B", "2026-01-01T10:00:01+00:00"),
              ("C", "2026-01-01T10:00:01+00:00"), ("D", "2026-01-01T10:00:02+00:00"))
    assert edges(ev) == {}


def test_request_flow_is_deterministic_for_distinct_timestamps():
    ev = flow(("A", "2026-01-01T10:00:00+00:00"), ("B", "2026-01-01T10:00:01+00:00"), ("C", "2026-01-01T10:00:02+00:00"))
    assert edges(ev) == edges(list(reversed(ev))) == {("A", "B"): 1, ("B", "C"): 1}


# ===================== Bug 4: tie-aware onset ranks =====================
def onset(events):
    t = TemporalEventGraph(60, edge_strategy="window").build(events)
    return extract_service_onset_features(t, ServiceDependencyGraph().build(DEPS))


def test_onset_distinct_timestamps_get_ranks_1_2_3():
    f = onset([rec("a", 1, "database"), rec("b", 2, "checkout"), rec("c", 3, "payment")])
    assert [f[s]["onset_rank"] for s in ("database", "checkout", "payment")] == [1, 2, 3]


def test_onset_ties_share_a_rank_and_next_rank_is_dense():
    f = onset([rec("a", 1, "database"), rec("b", 1, "checkout"), rec("c", 3, "payment")])
    assert (f["database"]["onset_rank"], f["checkout"]["onset_rank"], f["payment"]["onset_rank"]) == (1, 1, 2)
    # a tie is not "earlier": no earlier-failing-provider claim between database and checkout
    assert f["checkout"]["has_earlier_failing_provider"] is False


def test_onset_all_identical_timestamps_all_rank_one():
    f = onset([rec("a", 1, "database"), rec("b", 1, "checkout"), rec("c", 1, "payment")])
    assert {f[s]["onset_rank"] for s in f} == {1}


def test_onset_service_with_errors_but_no_valid_timestamp_has_no_rank():
    f = onset([rec("a", 1, "database"), rec("b", None, "checkout")])
    assert f["checkout"]["onset_rank"] is None and f["checkout"]["error_event_count"] == 1
    assert f["database"]["onset_rank"] == 1


# ===================== Bugs 5-7: dependency file validation =====================
def write_json(tmp_path, payload, name="d.json"):
    p = tmp_path / name
    p.write_text(payload if isinstance(payload, str) else json.dumps(payload))
    return p


@pytest.mark.parametrize("row", [
    {"consumer": "   ", "provider": "db"}, {"consumer": "api", "provider": ""},
    {"consumer": "api", "provider": " \t "}, {"consumer": 5, "provider": "db"},
    {"consumer": "api", "provider": ["db"]}, {"consumer": None, "provider": "db"},
    {"consumer": "api"}, "not-an-object",
])
def test_json_rejects_blank_or_malformed_service_names(tmp_path, row):
    with pytest.raises(ValueError, match="dependency row 0"):
        load_dependency_file(write_json(tmp_path, [row]))


def test_csv_rejects_whitespace_names_and_missing_columns(tmp_path):
    (tmp_path / "a.csv").write_text("consumer,provider\n   ,db\n")
    with pytest.raises(ValueError, match="whitespace-only"):
        load_dependency_file(tmp_path / "a.csv")
    (tmp_path / "b.csv").write_text("consumer,other\napi,db\n")
    with pytest.raises(ValueError, match="'consumer' and 'provider' columns"):
        load_dependency_file(tmp_path / "b.csv")


def test_valid_names_are_stripped(tmp_path):
    out = load_dependency_file(write_json(tmp_path, [{"consumer": " api ", "provider": "\tdb\n"}]))
    assert (out[0]["consumer"], out[0]["provider"]) == ("api", "db")


@pytest.mark.parametrize("value, expected", [(0, 0.0), (1, 1.0), (0.37, 0.37), ("0.5", 0.5), (" 1 ", 1.0)])
def test_confidence_accepts_valid_values_in_json_and_csv(tmp_path, value, expected):
    j = load_dependency_file(write_json(tmp_path, [{"consumer": "a", "provider": "b", "confidence": value}]))
    assert j[0]["confidence"] == expected
    (tmp_path / "c.csv").write_text(f"consumer,provider,confidence\na,b,{str(value).strip()}\n")
    assert load_dependency_file(tmp_path / "c.csv")[0]["confidence"] == expected


@pytest.mark.parametrize("raw", ["-0.5", "1.5", "NaN", "nan", "Infinity", "-Infinity", "inf", "abc", "0,5"])
def test_confidence_rejects_bad_values_in_csv(tmp_path, raw):
    (tmp_path / "c.csv").write_text(f'consumer,provider,confidence\na,b,"{raw}"\n')
    with pytest.raises(ValueError, match="confidence"):
        load_dependency_file(tmp_path / "c.csv")


@pytest.mark.parametrize("literal", ["-0.5", "1.5", "NaN", "Infinity", "-Infinity", '"abc"', "true", "[0.5]"])
def test_confidence_rejects_bad_values_in_json(tmp_path, literal):
    p = write_json(tmp_path, '[{"consumer": "a", "provider": "b", "confidence": ' + literal + "}]")
    with pytest.raises(ValueError, match="confidence"):
        load_dependency_file(p)


@pytest.mark.parametrize("payload", ["{}", "null", '"deps"', "42", '{"dependencies": "x"}',
                                     '{"dependencies": null}', '{"dependency": []}', "[1, 2]", "not json"])
def test_json_structure_errors_are_descriptive_value_errors(tmp_path, payload):
    with pytest.raises(ValueError) as exc:
        load_dependency_file(write_json(tmp_path, payload))
    assert not isinstance(exc.value, KeyError)
    assert str(exc.value)                                           # a message, not a bare exception


def test_json_missing_dependencies_key_message(tmp_path):
    with pytest.raises(ValueError, match="'dependencies' list"):
        load_dependency_file(write_json(tmp_path, {"convention": "consumer_to_provider"}))


def test_shipped_synthetic_dependency_file_still_loads():
    from pathlib import Path
    out = load_dependency_file(Path(__file__).resolve().parents[1] / "data" / "synthetic_service_dependencies.json")
    assert [(d["consumer"], d["provider"]) for d in out] == [("checkout", "database"), ("payment", "checkout")]


# ===================== Bug 8: failure-only target filtering in the demo =====================
def test_demo_excludes_info_events_as_propagation_targets():
    from pathlib import Path
    from examples.demo_end_to_end import ERROR_LEVELS, run
    root = Path(__file__).resolve().parents[1]
    result, _, paths, _ = run(root / "data" / "synthetic_review1_incident.log",
                              root / "data" / "synthetic_service_dependencies.json")
    sev = {e.event_id: e.severity for e in result.events}
    assert paths
    assert all(sev[p["target_event"]] in ERROR_LEVELS for p in paths)
    assert all(sev[p["source_event"]] in ERROR_LEVELS for p in paths)


def test_without_target_filter_info_targets_appear_and_with_it_they_do_not():
    events = [rec("db", 0, "database"), rec("co_info", 1, "checkout", "INFO"), rec("co_err", 2, "checkout")]
    t = TemporalEventGraph(10, edge_strategy="window").build(events)
    d = ServiceDependencyGraph().build(DEPS)
    loose = PropagationAnalyzer(t, d, source_severities=ERRORS).find_propagation_paths()
    strict = PropagationAnalyzer(t, d, source_severities=ERRORS, target_severities=ERRORS).find_propagation_paths()
    assert {p["target_event"] for p in loose} == {"co_info", "co_err"}
    assert {p["target_event"] for p in strict} == {"co_err"}


# ===================== Bug 9: timestamp vs timestamp_iso =====================
def test_inconsistent_timestamp_fields_are_rejected_not_silently_resolved():
    bad = {"event_id": "a", "service": "s", "severity": "ERROR",
           "timestamp": datetime(2026, 10, 8, 10, 0, 1, tzinfo=timezone.utc),
           "timestamp_iso": "2026-10-08T10:00:02+00:00"}
    with pytest.raises(ValueError, match="inconsistent timestamps"):
        TemporalEventGraph().build([bad])
    q = data_quality_report([bad])
    assert q["invalid_timestamp"] == 1 and q["usable_for_propagation"] == 0
    with pytest.raises(Member2InputError):
        run_member2([bad], DEPS)


def test_same_instant_in_different_representations_is_consistent():
    ok = {"event_id": "a", "service": "s", "severity": "ERROR",
          "timestamp": "2026-10-08T15:30:00+05:30", "timestamp_iso": "2026-10-08T10:00:00+00:00"}
    g = TemporalEventGraph().build([ok])
    assert g.nodes["a"]["timestamp"] == datetime(2026, 10, 8, 10, 0, tzinfo=timezone.utc)
    assert data_quality_report([ok])["invalid_timestamp"] == 0


def test_timestamp_iso_is_authoritative_and_legacy_timestamp_alone_still_works():
    only_legacy = {"event_id": "a", "service": "s", "timestamp": "2026-10-08T10:00:00+00:00"}
    assert TemporalEventGraph().build([only_legacy]).nodes["a"]["timestamp"] is not None
    naive_legacy = {"event_id": "b", "service": "s", "timestamp": datetime(2030, 1, 1),
                    "timestamp_iso": "2026-10-08T10:00:00+00:00"}
    node = TemporalEventGraph().build([naive_legacy]).nodes["b"]
    assert node["timestamp"] == datetime(2026, 10, 8, 10, 0, tzinfo=timezone.utc)   # iso wins


# ===================== Part C: window guard, heuristics, parsers =====================
def dense(n, step=0.1):
    base = datetime(2026, 10, 8, tzinfo=timezone.utc).timestamp()
    return [{"event_id": f"e{i}", "service": "s", "severity": "ERROR",
             "timestamp_iso": datetime.fromtimestamp(base + i * step, tz=timezone.utc).isoformat()}
            for i in range(n)]


def test_dense_window_edge_count_and_adjacent_comparison():
    ev = dense(200)                                    # 20 s span, one 60 s window: every pair connects
    assert TemporalEventGraph(60, edge_strategy="window").build(ev).number_of_edges() == 200 * 199 // 2
    assert TemporalEventGraph(60, edge_strategy="adjacent").build(ev).number_of_edges() == 199


def test_edge_limit_guard_stops_dense_graphs_and_leaves_no_partial_graph():
    tg = TemporalEventGraph(60, edge_strategy="window", max_edges=1000)
    with pytest.raises(TemporalGraphLimitError, match="max_edges=1000"):
        tg.build(dense(200))
    assert tg.graph.number_of_nodes() == 0
    assert TemporalEventGraph(60, edge_strategy="window", max_edges=200 * 199 // 2).build(dense(200)).number_of_edges() == 19900
    for bad in (-1, 1.5, True, "5"):
        with pytest.raises(ValueError):
            TemporalEventGraph(60, edge_strategy="window", max_edges=bad)


def test_pipeline_applies_configured_edge_limit_and_has_a_sane_default():
    assert Member2Config().max_temporal_edges == 1_000_000
    with pytest.raises(TemporalGraphLimitError):
        run_member2(dense(200), [], Member2Config(max_temporal_edges=500))


def test_benchmark_helper_reports_nodes_edges_time_and_memory():
    from scripts.benchmark_temporal_window import bench
    row = bench(300, 5, "window", 60.0, None)
    assert row["status"] == "ok" and row["nodes"] == 300 and row["edges"] > 299
    assert row["build_seconds"] >= 0 and row["peak_memory_mb"] is not None
    assert bench(300, 5, "window", 60.0, 10)["status"] == "edge_limit_exceeded"


def msgs(*pairs):
    return [{"service": s, "message": m} for s, m in pairs]


def test_message_inference_negative_cases_for_incidental_mentions():
    ev = msgs(("checkout", "Slow response while talking to database"),
              ("checkout", "Cleaning up databases and database-backup jobs"),   # substring / hyphenated: no match
              ("api", "Elevated checkout latency detected"),
              ("database", "database restarted"))                                # self mention: ignored
    names = ["checkout", "database", "api", "payment"]
    once = infer_dependencies_from_messages(ev, names)
    assert {(d["consumer"], d["provider"]) for d in once} == {("checkout", "database"), ("api", "checkout")}
    # a single incidental mention does not survive a minimum-observation threshold
    assert infer_dependencies_from_messages(ev, names, min_observations=2) == []
    assert not any(d["consumer"] == d["provider"] for d in once)


def test_heuristic_sources_are_distinguishable_from_configured_and_trace():
    from src.graphs.dependency_sources import TRACE_SOURCE
    assert HEURISTIC_SOURCES == {INFERRED_SOURCE, REQUEST_FLOW_SOURCE}
    assert is_heuristic_source(INFERRED_SOURCE) and is_heuristic_source(REQUEST_FLOW_SOURCE)
    assert not is_heuristic_source(TRACE_SOURCE) and not is_heuristic_source("configured_dependency_map")
    out = infer_dependencies_from_messages(msgs(("a", "calls b"), ("a", "calls b again")), ["a", "b"])
    assert out[0]["source"] == INFERRED_SOURCE and out[0]["observation_count"] == 2
    assert out[0]["confidence"] == round(2 / 3, 6)             # saturating heuristic, capped at 0.9
    assert all(math.isfinite(d["confidence"]) and d["confidence"] <= 0.9 for d in out)


def ingest(tmp_path, kind, lines, **kw):
    f = tmp_path / "x.log"
    f.write_text("\n".join(lines) + "\n")
    return ingest_loghub(f, kind, **kw)


OS = "nova-api.log.1.2017-05-16_13:53:08 {ts} 25746 {lvl} {comp} {msg}"


def test_openstack_variants_punctuated_logger_no_request_id_and_other_services(tmp_path):
    lines = [
        OS.format(ts="2017-05-16 00:00:00.008", lvl="INFO", comp="oslo_service.periodic_task", msg="no request here"),
        OS.format(ts="2017-05-16 00:00:01", lvl="INFO", comp="nova.api.openstack-compute:v2", msg="[req-38101a0b-2096-447d-96ea-a692162415ae x] ok"),
        "nova-scheduler.log.2017-05-16_13:53:08 2017-05-16 00:00:02.5 9 ERROR nova.scheduler.manager boom",
    ]
    r = ingest(tmp_path, "openstack", lines)
    assert len(r.events) == 3 and not r.failures and r.accounting_ok()
    a, b, c = (e.to_record() for e in r.events)
    assert "request_id" not in a["attributes"] and a["attributes"]["component"] == "oslo_service.periodic_task"
    assert b["attributes"]["request_id"].startswith("req-38101a0b")
    assert (c["service"], c["severity"]) == ("nova-scheduler", "ERROR")


def test_openstack_failures_are_preserved_not_forced_into_events(tmp_path):
    lines = [
        OS.format(ts="2017-02-30 00:00:00.008", lvl="INFO", comp="nova.x", msg="impossible date"),
        OS.format(ts="2017-05-16 00:00:00.1234567", lvl="INFO", comp="nova.x", msg="7 fractional digits"),
        "this is not an openstack line",
    ]
    r = ingest(tmp_path, "openstack", lines)
    assert len(r.events) == 0 and r.accounting_ok()
    assert sorted(f.reason for f in r.failures) == ["invalid_timestamp", "invalid_timestamp", "no_match"]


def test_openstack_unknown_severity_is_kept_visibly_not_invented(tmp_path):
    r = ingest(tmp_path, "openstack", [OS.format(ts="2017-05-16 00:00:00.008", lvl="WEIRD", comp="nova.x", msg="m")])
    e = r.events[0].to_record()
    assert e["severity"] is None and "unknown_severity" in e["parse_warnings"]


def test_linux_invalid_dates_are_failures_and_year_assumption_is_visible(tmp_path):
    good = "Jun 14 15:16:01 combo sshd(pam_unix)[19939]: authentication failure"
    r = ingest(tmp_path, "linux_syslog", [good, "Feb 30 10:00:00 combo sshd[1]: x", "Foo 14 10:00:00 combo sshd[1]: x"])
    assert len(r.events) == 1 and len(r.failures) == 2 and r.accounting_ok()
    assert [f.reason for f in r.failures] == ["invalid_timestamp", "invalid_timestamp"]
    e = r.events[0].to_record()
    assert e["severity"] is None and "missing_severity" in e["parse_warnings"] and "year_assumed" in e["parse_warnings"]
    assert e["attributes"]["assumed_year"] == "2005" and e["timestamp_iso"].startswith("2005-")
    # configurable: a different year is reflected in both the timestamp and the metadata
    e2 = ingest(tmp_path, "linux_syslog", [good], default_year=2011).events[0].to_record()
    assert e2["timestamp_iso"].startswith("2011-") and e2["attributes"]["assumed_year"] == "2011"


def test_linux_feb_29_requires_a_leap_default_year(tmp_path):
    line = "Feb 29 10:00:00 combo sshd[1]: x"
    assert len(ingest(tmp_path, "linux_syslog", [line], default_year=2005).failures) == 1
    assert len(ingest(tmp_path, "linux_syslog", [line], default_year=2004).events) == 1


@pytest.mark.parametrize("year", [True, 1969, 2101, "2005", 2005.0, None])
def test_default_year_is_validated(tmp_path, year):
    with pytest.raises(ValueError, match="default_year"):
        ingest(tmp_path, "linux_syslog", ["Jun 14 15:16:01 combo sshd[1]: x"], default_year=year)
