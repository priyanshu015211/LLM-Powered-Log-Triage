from fastapi.testclient import TestClient
from app.web_api import app
from app.incident_detection import detect

client = TestClient(app)


def test_demo_detection_and_candidate_integrity():
    data = client.get('/api/datasets/presentation-demo').json()
    assert data['is_synthetic'] is True
    assert data['report']['ingest']['events'] == 122
    assert data['report']['ingest']['failures'] == 0
    assert 'ground_truth' not in data
    body = {'token': data['workspace_token']}
    response = client.post('/api/workspace/detect', json=body)
    assert response.status_code == 200
    found = response.json()['incidents']
    assert len(found) == 3
    assert [x['severity'] for x in found] == ['High','Medium','Critical']
    assert [x['signal_count'] for x in found] == [7,7,6]
    ids = {e['event_id'] for e in data['events']}
    for i in found:
        assert set(i['candidate_ids']) <= set(i['signal_ids']) <= ids
        assert client.post('/api/workspace/investigate', json={**body,'incident_id':i['detection_id'],'candidate_ids':i['candidate_ids']}).status_code == 200
    assert found == client.post('/api/workspace/detect', json=body).json()['incidents']
    assert client.post('/api/workspace/detect', json={**body,'min_signals':8}).json()['incidents'] == []
    assert client.post('/api/workspace/detect', json={**body,'gap_seconds':0}).status_code == 422
    assert client.post('/api/workspace/detect', json={'token':'not-a-session'}).status_code == 409


def test_no_signal_or_missing_timestamp():
    assert detect([{'event_id':'1','severity':'ERROR','timestamp_iso':None}]) == []
    assert detect([{'event_id':str(i),'severity':'WARN','timestamp_iso':f'2026-01-01T00:00:0{i}+00:00'} for i in range(4)]) == []
    assert detect([{'event_id':'1','severity':'ERROR','timestamp_iso':'2026-01-01T00:00:00+00:00'}]) == []
