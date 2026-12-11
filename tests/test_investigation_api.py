"""Tests for browser-facing evidence and live-provider adapter contracts.
Provider results in this file are injected test doubles, not live measurements.
"""
import json
import httpx
import pytest
from fastapi.testclient import TestClient
from app.web_api import app
from app import investigation_api as investigation
from src.llm import LLMCompletion, LLMUsage

client = TestClient(app)


@pytest.fixture(autouse=True)
def offline_provider_environment(monkeypatch):
    """Isolate provider tests from developer credentials and live HTTP traffic."""
    for name in ('OPENAI_API_KEY', 'GEMINI_API_KEY', 'GOOGLE_API_KEY'):
        monkeypatch.delenv(name, raising=False)

    def reject_live_request(*args, **kwargs):
        pytest.fail('Investigation tests must inject a fake provider; live HTTP is forbidden.')

    # TestClient uses its own in-process transport, so local API calls still work.
    monkeypatch.setattr(httpx.HTTPTransport, 'handle_request', reject_live_request)


def practice():
    data = client.get('/api/datasets/demo').json()
    assert data['is_synthetic'] is True
    return data


def payload(data):
    a, b = data['events'][:2]
    return {'token': data['workspace_token'], 'incident_id': 'test-case',
            'candidate_ids': [a['event_id']], 'annotations': [
                {'candidate_id': a['event_id'], 'event_id': b['event_id'], 'polarity': 'supporting'}]}


def test_search_and_server_owned_evidence():
    d = practice()
    response = client.post('/api/workspace/search', json={'token': d['workspace_token'], 'query': 'database connection'})
    assert response.status_code == 200
    hits = response.json()['hits']
    assert hits and {h['event']['event_id'] for h in hits} <= {e['event_id'] for e in d['events']}
    body = payload(d)
    res = client.post('/api/workspace/investigate', json=body)
    assert res.status_code == 200
    c = res.json()['package']['candidates'][0]
    assert c['candidate']['service'] == 'database'
    assert c['supporting_events'] == [d['events'][1]['event_id']]
    assert c['evidence_items'][0]['metadata']['time_delta_seconds'] == 1
    assert 'ranking' not in res.json()
    assert client.post('/api/workspace/search', json={'token': 'missing', 'query': 'x'}).status_code == 409
    body['annotations'][0]['event_id'] = 'invented'
    assert client.post('/api/workspace/investigate', json=body).status_code == 422


def test_no_secret_no_call_and_no_candidates(monkeypatch):
    d = practice()
    body = {**payload(d), 'mode': 'openai'}
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    assert client.post('/api/workspace/investigate', json=body).status_code == 400
    body['consent'] = True
    assert client.post('/api/workspace/investigate', json=body, headers={'Origin': 'https://untrusted.example'}).status_code == 403
    assert client.post('/api/workspace/investigate', json=body).status_code == 503
    body['candidate_ids'] = []
    body['annotations'] = []
    res = client.post('/api/workspace/investigate', json=body).json()
    assert res['ranking']['status'] == 'insufficient_evidence'
    assert res['metadata']['attempts'] == 0
    settings = client.get('/api/workspace/settings').json()
    assert settings['key_configured'] is False


def test_injected_provider_generation_verification_and_ranking(monkeypatch):
    d = practice()
    body = {**payload(d), 'mode': 'openai', 'consent': True}
    a = body['candidate_ids'][0]; b = body['annotations'][0]['event_id']
    class FakeClient:
        def complete(self, **kwargs):
            result = {'incident_id': 'test-case', 'status': 'generated', 'hypotheses': [{
                'hypothesis_id': 'test-hypothesis', 'candidate_event_id': a,
                'root_cause': 'Test candidate explanation', 'explanation': 'Injected test output, not real model reasoning.',
                'cited_event_ids': [a,b], 'supporting_event_ids': [b], 'contradicting_event_ids': [], 'uncertainty': 'high'}]}
            return LLMCompletion(json.dumps(result), 'injected-test-model', LLMUsage(100, 30))
    monkeypatch.setattr(investigation, 'get_client', lambda: FakeClient())
    response = client.post('/api/workspace/investigate', json=body)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['hypotheses']['status'] == 'generated'
    assert data['ranking']['ranked_hypotheses'][0]['candidate_event_id'] == a
    assert data['metadata']['model'] == 'injected-test-model'
    assert data['ranking']['ranked_hypotheses'][0]['causal_truth_verified'] is False


def test_assistant_citations_validated(monkeypatch):
    d = practice()
    class FakeAnswer:
        def __init__(self, invalid): self.invalid = invalid
        def complete(self, **kwargs):
            data = json.loads(kwargs['messages'][-1]['content'])
            ids = [data['events'][0]['event_id']] if not self.invalid else ['invented-id']
            return LLMCompletion(json.dumps({'answer': 'Test answer', 'citations': ids}), 'test-model')
    body = {'token': d['workspace_token'], 'query': 'connection database', 'consent': True}
    monkeypatch.setattr(investigation, 'get_client', lambda: FakeAnswer(False))
    response = client.post('/api/workspace/ask', json=body)
    assert response.status_code == 200 and response.json()['citations']
    monkeypatch.setattr(investigation, 'get_client', lambda: FakeAnswer(True))
    assert client.post('/api/workspace/ask', json=body).status_code == 502
    monkeypatch.setattr(investigation, 'get_client', lambda: (_ for _ in ()).throw(AssertionError('not needed')))
    body['query'] = 'zzzznotmatchingzzzz'
    assert client.post('/api/workspace/ask', json=body).json()['model'] == 'not_invoked'


def test_archived_report_has_no_investigation_session():
    data = client.get('/api/datasets/openstack').json()
    if data['state'] == 'saved_report':
        assert data['workspace_token'] is None


def test_prepared_trace_topology_and_manifest_integrity(tmp_path, monkeypatch):
    import hashlib
    from app import web_api
    monkeypatch.setattr(web_api, 'ROOT', tmp_path)
    folder = tmp_path / 'data/rcaeval_prepared/incident_001'
    folder.mkdir(parents=True)
    raw = (b'{"timestamp":"2026-01-01T00:00:00Z","service":"api","message":"timeout"}\n'
           b'{"timestamp":"2026-01-01T00:00:01Z","service":"db","message":"unavailable"}\n')
    edges = json.dumps({'edges': [{'consumer_service':'api','dependency_service':'db','call_count':3}]}).encode()
    (folder / 'normalized_logs.jsonl').write_bytes(raw)
    (folder / 'service_dependencies.json').write_bytes(edges)
    manifest = {'pipeline_source_name': 'RCAEval:incident_001:normalized_logs.jsonl',
                'ground_truth_loaded': False, 'root_cause_label_exposed_to_pipeline': False,
                'artifacts': {name:{'sha256':hashlib.sha256(content).hexdigest()} for name,content in
                [('normalized_logs.jsonl',raw),('service_dependencies.json',edges)]}}
    (folder / 'adapter_manifest.json').write_text(json.dumps(manifest))
    response = client.get('/api/datasets/rcaeval-pilot')
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['report']['prepared_artifacts_match_manifest']
    assert data['report']['dependencies'][0]['source'] == 'trace_parent_child_call'
    assert data['events'][0]['source_file'] == manifest['pipeline_source_name']
    assert data['report']['severity_counts'] == {'null':2}
    (folder / 'service_dependencies.json').write_bytes(b'{}')
    assert client.get('/api/datasets/rcaeval-pilot').status_code == 422
