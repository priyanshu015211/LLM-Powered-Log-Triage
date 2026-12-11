"""Regression checks for data provenance, real parser integration, limits and integrity."""
import hashlib
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import web_api as web
from src.datasets import loghub_download

client = TestClient(web.app)
HEADERS = {'Content-Type': 'application/octet-stream'}


def test_archived_reports_are_not_raw(monkeypatch, tmp_path):
    monkeypatch.setattr(web, 'DATA_DIR', tmp_path)
    for kind, expected in [('openstack', 2000), ('linux', 1992)]:
        response = client.get(f'/api/datasets/{kind}')
        assert response.status_code == 200
        result = response.json()
        assert result['state'] == 'saved_report' and not result['raw_available']
        assert result['events'] == [] and result['report']['ingest']['events'] == expected
        assert result['report']['ingest']['total_lines'] == 2000


def test_real_excerpt_distinct_from_full_sample():
    result = client.get('/api/datasets/linux-excerpt').json()
    assert result['state'] == 'excerpt' and result['raw_available']
    assert result['pinned_sha256'] is None
    assert len(result['events']) == 2
    assert all(e['severity'] is None for e in result['events'])
    assert 'year_assumed' in result['events'][0]['parse_warnings']
    assert result['report']['ingest']['accounting_ok']


def test_upload_reuses_parser_and_does_not_persist():
    path = web.ROOT / 'data' / 'synthetic_review1_incident.log'
    response = client.post('/api/upload?filename=demo.log&parser=project', content=path.read_bytes(), headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert payload['state'] == 'uploaded' and payload['is_synthetic'] is None
    assert payload['report']['ingest']['events'] == 10
    assert payload['report']['counts']['temporal_nodes'] == 10
    assert len(payload['events']) == 10
    assert payload['report']['ingest']['accounting_ok']


def test_upload_invalid_inputs():
    assert client.post('/api/upload', content=b'', headers=HEADERS).status_code == 400
    assert client.post('/api/upload?parser=unknown', content=b'x', headers=HEADERS).status_code == 400
    assert client.post('/api/upload', content=b'x').status_code == 415
    assert client.post('/api/upload', content=b'x' * (web.MAX_BYTES + 1), headers=HEADERS).status_code == 413
    assert client.post('/api/upload', content=b'x\n' * (web.MAX_LINES + 1), headers=HEADERS).status_code == 422
    assert client.get('/api/datasets/invalid').status_code == 404


def test_download_checksum_gate_and_license(monkeypatch, tmp_path):
    target = tmp_path / 'Linux_2k.log'
    data = (web.EXCERPTS / 'Linux_excerpt.txt').read_bytes()
    monkeypatch.setattr(loghub_download.urllib.request, 'urlopen', lambda *a, **k: io.BytesIO(data))
    with pytest.raises(ValueError):
        loghub_download.install_sample('linux', target, '0'*64)
    assert not target.exists()
    pinned = hashlib.sha256(data).hexdigest()
    assert loghub_download.install_sample('linux', target, pinned)
    assert target.read_bytes() == data and (tmp_path / 'LICENSE').exists()
    assert not loghub_download.install_sample('linux', target, pinned)


def test_hash_mismatch_never_promoted(monkeypatch, tmp_path):
    monkeypatch.setattr(web, 'DATA_DIR', tmp_path)
    (tmp_path / web.DATASETS['linux']['file']).write_bytes(b'wrong data')
    payload = client.get('/api/datasets/linux').json()
    assert payload['state'] == 'hash_mismatch' and not payload['raw_available']
    assert payload['events'] == []


def test_verified_file_is_reparsed_not_archived(monkeypatch, tmp_path):
    # Test fixture substitutes a tiny exact byte sequence for a full sample;
    # production still uses the original repository's pinned SHA-256.
    data = (web.EXCERPTS / 'Linux_excerpt.txt').read_bytes()
    spec = dict(web.DATASETS['linux'], sha256=hashlib.sha256(data).hexdigest())
    monkeypatch.setitem(web.DATASETS, 'linux', spec)
    monkeypatch.setattr(web, 'DATA_DIR', tmp_path)
    (tmp_path / spec['file']).write_bytes(data)
    web._verified_full.cache_clear()
    try:
        payload = client.get('/api/datasets/linux').json()
        assert payload['state'] == 'verified_raw' and payload['raw_available']
        assert payload['report']['sha256_matches_pinned']
        assert payload['report']['ingest']['events'] == 2
    finally:
        web._verified_full.cache_clear()


def test_evaluation_does_not_expose_unverified_scores():
    response = client.get('/api/evaluation')
    assert response.status_code == 200
    payload = response.json()
    for row in payload['experiments']:
        if not row['verified']:
            assert row['metrics'] == {}


def test_html_static_assets():
    assert client.get('/').status_code == 200
    for file in ('app.js', 'styles.css'):
        assert client.get('/assets/' + file).status_code == 200
