"""Real parser/graph/detection coverage for the explicitly synthetic incident lab."""
from __future__ import annotations

from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app import web_api as web
from app import investigation_api
from app.incident_detection import detect
from scripts.generate_incident_lab import build_incident_lab, serialize_observations, write_incident_lab


client = TestClient(web.app)
FIXTURE = web.ROOT / 'data/demo_incidents/incident_lab.jsonl'


@pytest.fixture(scope='module')
def lab():
    response = client.get('/api/datasets/incident-lab')
    assert response.status_code == 200, response.text
    return response.json()


def test_bundled_dataset_reproduces_generator_and_fits_existing_limits(tmp_path):
    rows, key = build_incident_lab()
    raw = serialize_observations(rows)
    assert FIXTURE.read_bytes() == raw
    assert len(raw) <= web.MAX_BYTES
    assert 700 <= len(rows) == len(raw.splitlines()) <= 1200 < web.MAX_LINES
    assert len(key['scenarios']) == 12
    result = write_incident_lab(tmp_path)
    assert (tmp_path / 'incident_lab.jsonl').read_bytes() == raw
    answer_key = json.loads((tmp_path / 'incident_lab_ground_truth.json').read_text())
    assert answer_key['telemetry_sha256'] == result['sha256'] == hashlib.sha256(raw).hexdigest()
    with pytest.raises(FileExistsError):
        write_incident_lab(tmp_path)
    assert serialize_observations(build_incident_lab()[0]) == raw


def test_catalog_and_loaded_records_remain_explicitly_synthetic(lab):
    entry = next(row for row in client.get('/api/datasets').json() if row['id'] == 'incident-lab')
    assert entry['state'] == 'synthetic' and 'synthetic' in entry['label']
    assert entry['lines'] == len(lab['events']) == 956
    assert lab['raw_available'] is True and lab['is_synthetic'] is True
    assert lab['source'] is None and lab['state'] == 'synthetic'
    assert lab['workspace_token']
    assert lab['report']['ingest']['failures'] == 0
    assert lab['report']['ingest']['accounting_ok'] is True
    assert lab['report']['ingest']['parser'] == 'jsonl'
    assert len({event['event_id'] for event in lab['events']}) == len(lab['events'])
    assert lab['report']['severity_counts'] == Counter(event['severity'] for event in lab['events'])
    assert all(event['attributes']['environment'] == 'synthetic-lab' for event in lab['events'])
    assert lab['events'][0]['timestamp_iso'] == '2026-12-02T09:00:00+00:00'
    assert lab['events'][-1]['timestamp_iso'] == '2026-12-02T09:39:51+00:00'


def test_default_detection_finds_twelve_separated_bursts_without_noise(lab):
    body = {'token': lab['workspace_token'], 'gap_seconds': 45, 'min_signals': 3}
    response = client.post('/api/workspace/detect', json=body)
    assert response.status_code == 200
    found = response.json()['incidents']
    key = build_incident_lab()[1]
    assert len(found) == 12
    assert Counter(row['severity'] for row in found) == {'High': 7, 'Medium': 3, 'Critical': 2}
    records = {event['event_id']: event for event in lab['events']}
    for incident, scenario in zip(found, key['scenarios']):
        assert incident['signal_count'] == scenario['expected_signal_count'] == 8
        assert incident['error_count'] == scenario['expected_error_count']
        assert incident['severity'] == scenario['expected_detection_severity']
        # Python 3.10 requires an explicit UTC offset instead of a trailing Z.
        first_seen = datetime.fromisoformat(incident['first_seen'].replace('Z', '+00:00'))
        first_signal = datetime.fromisoformat(scenario['first_signal'].replace('Z', '+00:00'))
        assert first_seen == first_signal
        assert set(incident['candidate_ids']) <= set(incident['signal_ids']) <= records.keys()
        assert all(records[event_id]['severity'] in {'ERROR', 'CRITICAL', 'FATAL'}
                   for event_id in incident['candidate_ids'])
        assert not any('Optional client hint' in records[event_id]['message'] for event_id in incident['signal_ids'])
    assert found == client.post('/api/workspace/detect', json=body).json()['incidents']
    assert client.post('/api/workspace/detect', json={**body, 'min_signals': 9}).json()['incidents'] == []
    assert detect([event for event in lab['events'] if event['severity'] == 'WARN']) == []


def test_topology_and_paths_are_computed_from_request_observations(lab):
    report = lab['report']
    assert report['graph_error'] is None
    assert report['counts']['temporal_nodes'] == len(lab['events'])
    assert 0 < report['counts']['temporal_edges'] < web.GRAPH_CONFIG.max_temporal_edges
    assert len(report['data_quality']['services']) == 12
    dependencies = report['dependencies']
    assert len(dependencies) == 20
    assert all(row['source'] == 'inferred_from_request_flow' and row['observation_count'] >= 2 for row in dependencies)
    assert any(row['consumer'] == 'inventory' and row['provider'] == 'database' for row in dependencies)
    assert 'synthetic logs' in report['dependency_note'] and 'not captured traces' in report['dependency_note']
    assert 0 < report['counts']['propagation_paths'] == len(lab['paths'])
    ids = {event['event_id'] for event in lab['events']}
    assert all(path['source_event'] in ids and path['target_event'] in ids for path in lab['paths'])
    assert any(path['source_service'] == 'database' and path['target_service'] == 'inventory' for path in lab['paths'])


def test_dataset_load_and_detection_do_not_need_answer_key(tmp_path, monkeypatch):
    target = tmp_path / 'data/demo_incidents/incident_lab.jsonl'
    target.parent.mkdir(parents=True)
    target.write_bytes(FIXTURE.read_bytes())
    # Only telemetry is installed. No sidecar or generated answer metadata exists.
    monkeypatch.setattr(web, 'ROOT', tmp_path)
    response = client.get('/api/datasets/incident-lab')
    assert response.status_code == 200
    data = response.json()
    content = json.dumps(data)
    for forbidden in ('designed_explanation', 'designed_fault_service', 'alternative_to_consider', 'LAB-01'):
        assert forbidden not in content
    assert len(client.post('/api/workspace/detect', json={'token': data['workspace_token']}).json()['incidents']) == 12


def test_each_detected_case_builds_a_local_package_and_supports_evidence_search(lab, monkeypatch):
    monkeypatch.setattr(investigation_api, 'get_client', lambda: (_ for _ in ()).throw(AssertionError('No provider call expected')))
    token = lab['workspace_token']
    incidents = client.post('/api/workspace/detect', json={'token': token}).json()['incidents']
    for incident in incidents:
        response = client.post('/api/workspace/investigate', json={
            'token': token, 'incident_id': incident['detection_id'],
            'candidate_ids': incident['candidate_ids'], 'mode': 'preview',
        })
        assert response.status_code == 200, response.text
        assert response.json()['mode'] == 'preview' and 'ranking' not in response.json()
        assert {row['candidate_event_id'] for row in response.json()['package']['candidates']} == set(incident['candidate_ids'])
    search = client.post('/api/workspace/search', json={'token': token, 'query': 'connection pool', 'top_k': 12})
    assert search.status_code == 200
    hits = search.json()['hits']
    candidate = incidents[0]['candidate_ids'][0]
    earlier_warning = next(event for event in lab['events'] if event['service'] == 'database' and 'oldest lease' in event['message'])
    assert any(hit['event']['event_id'] == earlier_warning['event_id'] for hit in hits)
    response = client.post('/api/workspace/investigate', json={
        'token': token, 'incident_id': 'teaching-investigation', 'mode': 'preview',
        'candidate_ids': [candidate], 'annotations': [{'candidate_id': candidate,
            'event_id': earlier_warning['event_id'], 'polarity': 'supporting'}],
    })
    assert response.status_code == 200
    assert response.json()['package']['candidates'][0]['supporting_events'] == [earlier_warning['event_id']]


def test_missing_lab_file_has_specific_recovery(tmp_path, monkeypatch):
    monkeypatch.setattr(web, 'ROOT', tmp_path)
    response = client.get('/api/datasets/incident-lab')
    assert response.status_code == 422
    error = response.json()['detail']
    assert error['code'] == 'dataset_file_missing'
    assert error['artifact'] == 'data/demo_incidents/incident_lab.jsonl'
    assert 'incident_lab.jsonl' in error['recovery']
    assert client.get('/api/health').status_code == 200
