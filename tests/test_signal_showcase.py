"""Source-derived triage signals and real local workflows for the synthetic showcase."""
from __future__ import annotations

from collections import Counter
from datetime import datetime
import hashlib
import json

from fastapi.testclient import TestClient
import pytest

from app import investigation_api, web_api as web
from app.incident_detection import detect
from scripts.generate_signal_showcase import build_signal_showcase, serialize_showcase, write_signal_showcase


client = TestClient(web.app)
FIXTURE = web.ROOT / 'data/demo_incidents/signal_showcase.jsonl'


@pytest.fixture(scope='module')
def showcase():
    response = client.get('/api/datasets/signal-showcase')
    assert response.status_code == 200, response.text
    return response.json()


def test_reproduction_and_nonempty_output_guard(tmp_path):
    rows, _ = build_signal_showcase()
    raw = serialize_showcase(rows)
    assert FIXTURE.read_bytes() == raw
    assert len(raw.splitlines()) == len(rows) == 474 < web.MAX_LINES
    assert len(raw) < web.MAX_BYTES
    result = write_signal_showcase(tmp_path)
    assert (tmp_path / 'signal_showcase.jsonl').read_bytes() == raw
    key = json.loads((tmp_path / 'signal_showcase_ground_truth.json').read_text())
    assert key['telemetry_sha256'] == result['sha256'] == hashlib.sha256(raw).hexdigest()
    assert len(key['scenarios']) == 6
    with pytest.raises(FileExistsError):
        write_signal_showcase(tmp_path)
    another = tmp_path / 'nonempty'
    another.mkdir()
    (another / 'existing.txt').write_text('Preserve this unrelated file.')
    with pytest.raises(FileExistsError):
        write_signal_showcase(another)
    assert list(another.iterdir()) == [another / 'existing.txt']
    write_signal_showcase(another, overwrite=True)
    assert (another / 'existing.txt').read_text() == 'Preserve this unrelated file.'


def test_explicit_triage_counts_and_onsets_come_from_records(showcase):
    entry = next(row for row in client.get('/api/datasets').json() if row['id'] == 'signal-showcase')
    assert entry['state'] == 'synthetic' and 'synthetic' in entry['label']
    assert entry['lines'] == len(showcase['events']) == 474
    assert showcase['raw_available'] is True and showcase['is_synthetic'] is True
    assert showcase['source'] is None and showcase['workspace_token']
    report = showcase['report']
    assert report['ingest']['parser'] == 'jsonl' and report['ingest']['failures'] == 0
    assert report['ingest']['accounting_ok'] is True
    records = showcase['events']
    assert len({row['event_id'] for row in records}) == len(records)
    assert all(row['attributes']['environment'] == 'synthetic-showcase' for row in records)
    assert report['severity_counts'] == Counter(row['severity'] for row in records) == {
        'INFO': 414, 'WARN': 38, 'ERROR': 21, 'FATAL': 1,
    }
    signals = [row for row in records if row['severity'] in {'WARN', 'ERROR', 'CRITICAL', 'FATAL'}]
    assert len(signals) == 60
    onsets = report['service_onset_features']
    assert len(onsets) == len(report['data_quality']['services']) == 8
    for service, feature in onsets.items():
        actual = [row for row in signals if row['service'] == service]
        assert feature['error_event_count'] == len(actual)
        assert feature['first_error_timestamp'] == min(row['timestamp_iso'] for row in actual)


def test_six_detectable_bursts_exclude_warning_only_noise(showcase):
    response = client.post('/api/workspace/detect', json={'token': showcase['workspace_token']})
    assert response.status_code == 200
    found = response.json()['incidents']
    assert len(found) == 6
    assert Counter(case['severity'] for case in found) == {'High': 3, 'Medium': 2, 'Critical': 1}
    expected = build_signal_showcase()[1]['scenarios']
    events = {row['event_id']: row for row in showcase['events']}
    for case, scenario in zip(found, expected):
        assert case['signal_count'] == scenario['expected_signal_count'] == 8
        assert case['error_count'] == scenario['expected_error_count']
        # Python 3.10 requires an explicit UTC offset instead of a trailing Z.
        first_seen = datetime.fromisoformat(case['first_seen'].replace('Z', '+00:00'))
        first_signal = datetime.fromisoformat(scenario['first_signal'].replace('Z', '+00:00'))
        assert first_seen == first_signal
        assert set(case['candidate_ids']) <= set(case['signal_ids']) <= events.keys()
        assert not any('Optional request hint' in events[event_id]['message'] for event_id in case['signal_ids'])
    assert found == client.post('/api/workspace/detect', json={'token': showcase['workspace_token']}).json()['incidents']
    assert detect([row for row in showcase['events'] if row['severity'] == 'WARN']) == []
    assert detect(showcase['events'], min_signals=9) == []


def test_relationships_and_paths_reference_actual_records(showcase):
    report = showcase['report']
    assert report['graph_error'] is None
    assert len(report['dependencies']) == 7
    assert all(edge['source'] == 'inferred_from_request_flow' and edge['observation_count'] >= 30
               for edge in report['dependencies'])
    assert report['counts']['temporal_nodes'] == len(showcase['events'])
    assert report['counts']['propagation_paths'] == len(showcase['paths']) == 66
    ids = {row['event_id'] for row in showcase['events']}
    assert all(path['source_event'] in ids and path['target_event'] in ids for path in showcase['paths'])
    assert 'not captured traces' in report['dependency_note']


def test_answer_key_is_not_required_or_exposed(tmp_path, monkeypatch):
    target = tmp_path / 'data/demo_incidents/signal_showcase.jsonl'
    target.parent.mkdir(parents=True)
    target.write_bytes(FIXTURE.read_bytes())
    monkeypatch.setattr(web, 'ROOT', tmp_path)
    response = client.get('/api/datasets/signal-showcase')
    assert response.status_code == 200
    data = response.json()
    content = json.dumps(data)
    for forbidden in ('designed_fault_service', 'designed_explanation', 'alternative_to_consider', 'SHOWCASE-01'):
        assert forbidden not in content
    assert len(client.post('/api/workspace/detect', json={'token': data['workspace_token']}).json()['incidents']) == 6


def test_local_evidence_packages_and_distinct_supporting_event(showcase, monkeypatch):
    monkeypatch.setattr(investigation_api, 'get_client', lambda: (_ for _ in ()).throw(AssertionError('No provider call allowed')))
    token = showcase['workspace_token']
    incidents = client.post('/api/workspace/detect', json={'token': token}).json()['incidents']
    for case in incidents:
        response = client.post('/api/workspace/investigate', json={
            'token': token, 'incident_id': case['detection_id'], 'candidate_ids': case['candidate_ids'], 'mode': 'preview',
        })
        assert response.status_code == 200, response.text
        assert response.json()['mode'] == 'preview' and 'ranking' not in response.json()
    warning = next(row for row in showcase['events'] if row['service'] == 'database' and 'oldest lease age=181s' in row['message'])
    search = client.post('/api/workspace/search', json={'token': token, 'query': 'connection pool', 'top_k': 15})
    assert search.status_code == 200
    assert warning['event_id'] in {hit['event']['event_id'] for hit in search.json()['hits']}
    candidate = incidents[0]['candidate_ids'][0]
    assert candidate != warning['event_id']
    response = client.post('/api/workspace/investigate', json={
        'token': token, 'incident_id': 'showcase-database-review', 'candidate_ids': [candidate], 'mode': 'preview',
        'annotations': [{'candidate_id': candidate, 'event_id': warning['event_id'], 'polarity': 'supporting'}],
    })
    assert response.status_code == 200, response.text
    assert response.json()['package']['candidates'][0]['supporting_events'] == [warning['event_id']]


def test_missing_file_recovery_is_specific_and_server_stays_online(tmp_path, monkeypatch):
    monkeypatch.setattr(web, 'ROOT', tmp_path)
    response = client.get('/api/datasets/signal-showcase')
    assert response.status_code == 422
    detail = response.json()['detail']
    assert detail['code'] == 'dataset_file_missing'
    assert detail['artifact'] == 'data/demo_incidents/signal_showcase.jsonl'
    assert 'signal_showcase.jsonl' in detail['recovery']
    assert client.get('/api/health').status_code == 200


def test_historical_linux_excerpt_keeps_unknown_severity():
    response = client.get('/api/datasets/linux-excerpt')
    assert response.status_code == 200
    data = response.json()
    assert data['is_synthetic'] is False
    assert data['events'] and all(row['severity'] is None for row in data['events'])
    assert data['report']['service_onset_features'] == {}
    assert detect(data['events']) == []
