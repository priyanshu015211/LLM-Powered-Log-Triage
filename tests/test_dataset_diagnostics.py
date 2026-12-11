"""Actionable dataset errors without weakening integrity or exposing host details."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import web_api as web


client = TestClient(web.app)


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    monkeypatch.setattr(web, 'ROOT', tmp_path)
    folder = tmp_path / 'data/rcaeval_prepared/incident_001'
    folder.mkdir(parents=True)
    raw = b'{"timestamp":"2026-01-01T00:00:00Z","service":"api","severity":"ERROR","message":"timeout"}\n'
    deps = {'edges': [{'consumer_service': 'api', 'dependency_service': 'db', 'call_count': 3}]}
    (folder / 'normalized_logs.jsonl').write_bytes(raw)
    (folder / 'service_dependencies.json').write_text(json.dumps(deps), encoding='utf-8')
    manifest = {
        'pipeline_source_name': 'RCAEval:incident_001:normalized_logs.jsonl',
        'ground_truth_loaded': False,
        'root_cause_label_exposed_to_pipeline': False,
        'artifacts': {},
    }
    _write_manifest(folder, manifest)
    return folder, manifest


def _write_manifest(folder: Path, manifest: dict):
    for name in ('normalized_logs.jsonl', 'service_dependencies.json'):
        manifest['artifacts'][name] = {'sha256': hashlib.sha256((folder / name).read_bytes()).hexdigest()}
    (folder / 'adapter_manifest.json').write_text(json.dumps(manifest), encoding='utf-8')


def _failure(dataset_id: str, code: str, *, root: Path | None = None):
    response = client.get('/api/datasets/' + dataset_id)
    assert response.status_code == 422, response.text
    detail = response.json()['detail']
    assert detail['code'] == code
    assert detail['dataset_id'] == dataset_id
    assert detail['message'] and detail['recovery']
    if root:
        assert str(root) not in response.text
    # Dataset rejection does not mean the local server or provider is disconnected.
    assert client.get('/api/health').json()['status'] == 'ok'
    return detail


def test_health_does_not_depend_on_provider_or_dataset_files(tmp_path, monkeypatch):
    monkeypatch.setattr(web, 'ROOT', tmp_path)
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    response = client.get('/api/health')
    assert response.status_code == 200
    assert response.json() == {'status': 'ok', 'service': 'tracework', 'scope': 'local_api'}
    assert response.headers['Cache-Control'] == 'no-store'


@pytest.mark.parametrize(('dataset_id', 'artifact'), [
    ('demo', 'data/synthetic_review1_incident.log'),
    ('presentation-demo', 'data/demo_incidents/presentation.log'),
])
def test_missing_demo_file_reports_which_file_to_restore(dataset_id, artifact, tmp_path, monkeypatch):
    monkeypatch.setattr(web, 'ROOT', tmp_path)
    detail = _failure(dataset_id, 'dataset_file_missing', root=tmp_path)
    assert detail['artifact'] == artifact
    assert artifact in detail['message'] and artifact in detail['recovery']


@pytest.mark.parametrize('name', ['adapter_manifest.json', 'normalized_logs.jsonl', 'service_dependencies.json'])
def test_missing_prepared_file_identifies_exact_artifact(prepared, name):
    folder, _ = prepared
    (folder / name).unlink()
    detail = _failure('rcaeval-pilot', 'dataset_file_missing', root=folder.parents[2])
    assert detail['artifact'].endswith('/' + name)


def test_valid_prepared_dataset_still_verifies_manifest_and_trace_dependencies(prepared):
    folder, manifest = prepared
    before = (folder / 'adapter_manifest.json').read_bytes()
    response = client.get('/api/datasets/rcaeval-pilot')
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload['report']['prepared_artifacts_match_manifest'] is True
    assert payload['report']['dependencies'][0]['source'] == 'trace_parent_child_call'
    assert payload['events'][0]['source_file'] == manifest['pipeline_source_name']
    assert payload['report']['ingest']['events'] == 1
    assert (folder / 'adapter_manifest.json').read_bytes() == before


@pytest.mark.parametrize('name', ['normalized_logs.jsonl', 'service_dependencies.json'])
def test_checksum_mismatch_is_specific_and_never_repaired_automatically(prepared, name):
    folder, _ = prepared
    before = (folder / 'adapter_manifest.json').read_bytes()
    with (folder / name).open('ab') as file:
        file.write(b' ')
    detail = _failure('rcaeval-pilot', 'dataset_checksum_mismatch')
    assert detail['artifact'].endswith('/' + name)
    assert (folder / 'adapter_manifest.json').read_bytes() == before


@pytest.mark.parametrize('data', [b'{invalid', b'\xff'])
def test_malformed_manifest_json_does_not_become_server_error(prepared, data):
    folder, _ = prepared
    (folder / 'adapter_manifest.json').write_bytes(data)
    detail = _failure('rcaeval-pilot', 'dataset_invalid_json')
    assert detail['artifact'].endswith('/adapter_manifest.json')


@pytest.mark.parametrize('mutation', ['array', 'source', 'artifacts', 'sha256'])
def test_manifest_structure_is_validated_before_use(prepared, mutation):
    folder, manifest = prepared
    if mutation == 'array':
        manifest = []
    elif mutation == 'source':
        manifest['pipeline_source_name'] = []
    elif mutation == 'artifacts':
        manifest['artifacts'] = None
    else:
        manifest['artifacts']['normalized_logs.jsonl']['sha256'] = 'not-a-digest'
    (folder / 'adapter_manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    _failure('rcaeval-pilot', 'dataset_invalid_manifest')


@pytest.mark.parametrize('field', ['ground_truth_loaded', 'root_cause_label_exposed_to_pipeline'])
def test_ground_truth_isolation_remains_required(prepared, field):
    folder, manifest = prepared
    manifest[field] = True
    _write_manifest(folder, manifest)
    _failure('rcaeval-pilot', 'dataset_ground_truth_isolation')


@pytest.mark.parametrize('deps', [[], {'edges': {}}, {'edges': [None]},
                                   {'edges': [{'consumer_service': 'api', 'dependency_service': [], 'call_count': 1}]},
                                   {'edges': [{'consumer_service': 'api', 'dependency_service': 'db', 'call_count': True}]}])
def test_invalid_dependency_shapes_are_actionable(prepared, deps):
    folder, manifest = prepared
    (folder / 'service_dependencies.json').write_text(json.dumps(deps), encoding='utf-8')
    _write_manifest(folder, manifest)
    _failure('rcaeval-pilot', 'dataset_invalid_dependencies')


def test_malformed_dependency_json_is_specific_after_integrity_check(prepared):
    folder, manifest = prepared
    (folder / 'service_dependencies.json').write_bytes(b'{invalid')
    _write_manifest(folder, manifest)
    detail = _failure('rcaeval-pilot', 'dataset_invalid_json')
    assert detail['artifact'].endswith('/service_dependencies.json')


@pytest.mark.parametrize(('data', 'code'), [
    # Keep large payloads out of node IDs / PYTEST_CURRENT_TEST on Windows.
    pytest.param(b'x' * (web.MAX_BYTES + 1), 'dataset_byte_limit', id='byte-limit'),
    pytest.param(b'x\n' * (web.MAX_LINES + 1), 'dataset_line_limit', id='line-limit'),
])
def test_prepared_workspace_limits_report_exact_limit(prepared, data, code):
    folder, manifest = prepared
    (folder / 'normalized_logs.jsonl').write_bytes(data)
    _write_manifest(folder, manifest)
    detail = _failure('rcaeval-pilot', code)
    assert 'smaller RCAEval time window' in detail['recovery']


def test_dependency_edge_limit_remains_enforced(prepared):
    folder, manifest = prepared
    edges = [{'consumer_service': 'a', 'dependency_service': 'b', 'call_count': 1}] * (web.MAX_DEPENDENCY_EDGES + 1)
    (folder / 'service_dependencies.json').write_text(json.dumps({'edges': edges}), encoding='utf-8')
    _write_manifest(folder, manifest)
    _failure('rcaeval-pilot', 'dataset_edge_limit')
