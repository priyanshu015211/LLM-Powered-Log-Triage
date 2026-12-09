from pathlib import Path

import pytest

from examples.demo_end_to_end import run
from src.graphs.evidence_bridge import annotations_from_propagation

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "data" / "synthetic_review1_incident.log"
DEPS = ROOT / "data" / "synthetic_service_dependencies.json"


@pytest.fixture(scope="module")
def out():
    return run(LOG, DEPS)


def test_real_ingest_has_no_failures_and_stable_ids(out):
    result, temporal, _, package = out
    assert result.failures == [] and result.accounting_ok()
    assert set(temporal.nodes) == {e.event_id for e in result.events}
    assert len(run(LOG, DEPS)[0].events) == len(result.events)
    assert [e.event_id for e in run(LOG, DEPS)[0].events] == [e.event_id for e in result.events]


def test_multi_hop_and_unrelated_service_from_real_log(out):
    result, _, paths, _ = out
    svc = {e.event_id: e.service for e in result.events}
    chains = {tuple(p["dependency_path"]) for p in paths}
    assert ("database", "checkout", "payment") in chains
    assert all("api" not in c for c in chains)             # api has no declared dependency
    sev = {e.event_id: e.severity for e in result.events}
    assert all(sev[p["source_event"]] == "ERROR" for p in paths)   # WARN/INFO never originate


def test_package_candidates_are_provider_side_errors(out):
    result, _, _, package = out
    svc = {e.event_id: e.service for e in result.events}
    cands = [c.candidate_event_id for c in package.candidates]
    assert svc[cands[0]] == "database"                     # earliest-first ordering
    assert all(len(c.evidence_items) > 0 for c in package.candidates)


def test_deterministic_package(out):
    again = run(LOG, DEPS)[3]
    assert again.model_dump_json() == out[3].model_dump_json()


def test_bridge_scores_in_range_and_multi_hop_has_no_dependency_annotation():
    paths = [
        {"source_event": "a", "target_event": "b", "source_service": "db", "target_service": "co",
         "dependency_path": ["db", "co"], "hop_count": 1, "time_delta_seconds": 15.0},
        {"source_event": "a", "target_event": "c", "source_service": "db", "target_service": "pay",
         "dependency_path": ["db", "co", "pay"], "hop_count": 2, "time_delta_seconds": 90.0},
    ]
    t, d = annotations_from_propagation(paths, window_seconds=60)
    assert [x["score"] for x in t] == [0.75, 0.0]
    # temporal: provider(earlier) -> consumer(later); dependency: consumer -> provider
    assert (t[0]["source_event_id"], t[0]["target_event_id"]) == ("a", "b")
    assert len(d) == 1
    assert (d[0]["source_event_id"], d[0]["target_event_id"]) == ("b", "a")
    assert d[0]["candidate_event_id"] == t[0]["candidate_event_id"] == "a"
    with pytest.raises(ValueError):
        annotations_from_propagation(paths, window_seconds=0)
