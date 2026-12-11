"""Local single-user research dashboard with bounded in-memory log uploads.

Run: python -m uvicorn app.web_api:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, replace
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from examples.run_real_loghub import DATASETS, CONFIG, DATA_DIR, OUT_DIR
from src.datasets.loghub_parsers import LinuxSyslogParser, OpenStackParser
from src.datasets.loghub_download import URLS, install_sample
from src.log_intelligence import IngestConfig, build_parsers, ingest_lines
from src.graphs.dependency_sources import infer_dependencies_from_request_flow
from src.graphs.pipeline import data_quality_report, run_member2
from src.graphs.temporal_graph import TemporalGraphLimitError

from app.investigation_api import register, router as workspace_router
from app.incident_detection import router as detection_router

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'app' / 'web'
EXCERPTS = ROOT / 'data' / 'loghub_excerpts'
MAX_BYTES = 2 * 1024 * 1024
MAX_LINES = 2000
GRAPH_CONFIG = replace(CONFIG, max_temporal_edges=100_000)
NAMES = {'openstack': 'OpenStack', 'linux': 'Linux syslog'}
app = FastAPI(title='Log Triage | Research Console', version='2.0')
app.include_router(workspace_router)
app.include_router(detection_router)
app.mount('/assets', StaticFiles(directory=WEB), name='assets')


@app.middleware('http')
async def local_security(request: Request, call_next):
    # No remote content, credentials, or arbitrary file paths are exposed by the API.
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
    return response


@app.get('/', include_in_schema=False)
def home():
    return FileResponse(WEB / 'index.html')


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_bounded(path: Path) -> bytes:
    with path.open('rb') as file:
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('File exceeds the 2 MiB limit.')
    return data


def parse_bytes(data: bytes, filename: str, parser: str, year: int, *, source_name: str | None = None, dependencies: list[dict] | None = None) -> dict[str, Any]:
    if len(data) > MAX_BYTES:
        raise ValueError('File exceeds the 2 MiB limit.')
    text = data.decode('utf-8-sig', errors='replace')
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        raise ValueError(f'Maximum {MAX_LINES:,} physical lines per analysis. Split larger files first.')
    registry = build_parsers(default_year=year)
    registry.update(openstack=OpenStackParser(), linux_syslog=LinuxSyslogParser(year))
    result = ingest_lines(lines, source_name or filename, IngestConfig(parser=parser, default_year=year,
                          max_input_bytes=MAX_BYTES), parsers=registry)
    records = [event.to_record() for event in result.events]
    deps = infer_dependencies_from_request_flow(records) if dependencies is None else dependencies
    graph_error = None
    counts = {'temporal_nodes': None, 'temporal_edges': None, 'propagation_paths': None,
              'candidate_source_events': None}
    onset = {}
    paths = []
    try:
        graph = run_member2(records, deps, GRAPH_CONFIG)
        paths = graph['propagation_paths']
        counts = {'temporal_nodes': graph['temporal_graph'].number_of_nodes(),
                  'temporal_edges': graph['temporal_graph'].number_of_edges(),
                  'propagation_paths': len(paths),
                  'candidate_source_events': len({p['source_event'] for p in paths})}
        onset = {service: {**row, 'first_error_timestamp': row['first_error_timestamp'].isoformat()
                          if row['first_error_timestamp'] is not None else None}
                 for service, row in graph['service_onset_features'].items()}
    except TemporalGraphLimitError:
        graph_error = 'Graph edge limit reached (100,000). Parsed logs remain available; graph metrics are unavailable.'
    report = {
        'file': filename, 'sha256': sha(data), 'ingest': {
            'parser': result.parser, 'total_lines': result.total_lines, 'events': len(records),
            'failures': len(result.failures), 'blank_lines': result.blank_lines,
            'continuation_lines': result.continuation_lines, 'accounting_ok': result.accounting_ok(),
            'failure_reasons': dict(Counter(f.reason for f in result.failures)),
            'parse_warnings': dict(Counter(w for r in records for w in r['parse_warnings'])),
            'redaction_counts': result.redaction_counts,
        },
        'data_quality': data_quality_report(records),
        'severity_counts': dict(Counter(r['severity'] or 'null' for r in records)),
        'dependencies': deps, 'dependency_note': ('Locally prepared trace parent-child relationships; not causal proof.' if dependencies is not None else 'Heuristic request-flow relationships; not confirmed service-call topology.'),
        'counts': counts, 'service_onset_features': onset, 'config': asdict(GRAPH_CONFIG),
        'graph_error': graph_error,
    }
    return {'report': report, 'events': records, 'failures': [f.model_dump(mode='json') for f in result.failures],
            'paths': paths, 'raw_available': True}


def full_state(kind: str) -> str:
    target = DATA_DIR / DATASETS[kind]['file']
    if not target.is_file():
        return 'saved_report'
    try:
        return 'verified_raw' if sha(read_bounded(target)) == DATASETS[kind]['sha256'] else 'hash_mismatch'
    except (OSError, ValueError):
        return 'hash_mismatch'


@app.get('/api/datasets')
def datasets():
    return [{'id': 'presentation-demo', 'label': 'Presentation incidents (synthetic)', 'state': 'synthetic', 'source': None, 'lines': 122}, {'id': 'demo', 'label': 'Synthetic incident practice', 'state': 'synthetic', 'source': None, 'lines': 10}] + ([{'id': 'rcaeval-pilot', 'label': 'RCAEval prepared pilot', 'state': 'prepared', 'source': 'https://huggingface.co/datasets/phamquiluan/RCAEval', 'lines': None}] if (ROOT / 'data/rcaeval_prepared/incident_001/normalized_logs.jsonl').is_file() else []) + [{'id': kind, 'label': name, 'state': full_state(kind), 'source': URLS[kind], 'lines': 2000}
            for kind, name in NAMES.items()] + [
            {'id': f'{kind}-excerpt', 'label': f'{name} excerpt', 'state': 'excerpt', 'source': URLS[kind],
             'lines': 1 if kind == 'openstack' else 2} for kind, name in NAMES.items()]


@lru_cache(maxsize=2)
def _verified_full(kind: str, data: bytes) -> dict[str, Any]:
    spec = DATASETS[kind]
    if sha(data) != spec['sha256']:
        raise ValueError('Sample checksum mismatch.')
    payload = parse_bytes(data, spec['file'], spec['parser'], 2005)
    payload['report']['sha256_matches_pinned'] = True
    return payload


@app.get('/api/datasets/{dataset_id}')
def dataset(dataset_id: str):
    if dataset_id == 'presentation-demo':
        path = ROOT / 'data/demo_incidents/presentation.log'
        payload = parse_bytes(read_bounded(path), path.name, 'project', 2026)
        return register({**payload, 'dataset_id': dataset_id, 'name': 'Presentation incidents (synthetic)',
                         'state': 'synthetic', 'source': None, 'is_synthetic': True,
                         'data_type': 'synthetic demonstration logs; not actual company incidents'})
    if dataset_id in ('demo', 'rcaeval-pilot'):
        demo = dataset_id == 'demo'
        path = ROOT / ('data/synthetic_review1_incident.log' if demo else 'data/rcaeval_prepared/incident_001/normalized_logs.jsonl')
        try:
            if demo:
                payload = parse_bytes(read_bounded(path), path.name, 'project', 2026)
            else:
                manifest = json.loads(read_bounded(path.parent / 'adapter_manifest.json'))
                raw = read_bounded(path)
                deps_raw = read_bounded(path.parent / 'service_dependencies.json')
                for name, contents in ((path.name, raw), ('service_dependencies.json', deps_raw)):
                    if manifest['artifacts'][name]['sha256'] != sha(contents):
                        raise ValueError('Prepared artifact checksum mismatch.')
                if manifest.get('ground_truth_loaded') is not False or manifest.get('root_cause_label_exposed_to_pipeline') is not False:
                    raise ValueError('Prepared manifest does not attest to ground-truth isolation.')
                edges = json.loads(deps_raw)['edges']
                if len(edges) > 2000:
                    raise ValueError('Too many prepared dependency edges.')
                deps = [{'consumer': e['consumer_service'], 'provider': e['dependency_service'],
                         'source': 'trace_parent_child_call', 'confidence': 1.0,
                         'observation_count': e['call_count']} for e in edges]
                payload = parse_bytes(raw, path.name, 'jsonl', 2026,
                                      source_name=manifest['pipeline_source_name'], dependencies=deps)
                payload['report']['prepared_artifacts_match_manifest'] = True
                payload['report']['prepared_window'] = manifest.get('window')
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(422, 'Dataset missing, invalid, or exceeds workspace limits. Verify the prepared manifest and use a smaller window.') from exc
        return register({**payload, 'dataset_id': dataset_id, 'name': 'Synthetic practice incident' if demo else 'RCAEval prepared pilot', 'state': 'synthetic' if demo else 'prepared', 'source': None if demo else 'https://huggingface.co/datasets/phamquiluan/RCAEval', 'is_synthetic': demo if demo else None, 'data_type': 'synthetic fixture' if demo else 'locally prepared benchmark telemetry; provenance not independently verified'})
    kind = dataset_id.removesuffix('-excerpt')
    if kind not in DATASETS or dataset_id not in (kind, f'{kind}-excerpt'):
        raise HTTPException(404, 'Unknown dataset.')
    spec = DATASETS[kind]
    if dataset_id.endswith('-excerpt'):
        path = EXCERPTS / ('OpenStack_excerpt.txt' if kind == 'openstack' else 'Linux_excerpt.txt')
        payload = parse_bytes(read_bounded(path), path.name, spec['parser'], 2005)
        state = 'excerpt'
    else:
        state = full_state(kind)
        if state == 'verified_raw':
            try:
                payload = _verified_full(kind, read_bounded(DATA_DIR / spec['file']))
            except (OSError, ValueError) as error:
                raise HTTPException(409, str(error)) from error
        else:
            # Preserve the distinction between archived report metrics and current raw verification.
            try:
                report = json.loads((OUT_DIR / f'{kind}_report.json').read_text(encoding='utf-8'))
            except (OSError, ValueError) as error:
                raise HTTPException(503, 'Saved report is unavailable. Download the full sample first.') from error
            payload = {'report': report, 'events': [], 'failures': [], 'paths': [], 'raw_available': False}
    return register({**payload, 'dataset_id': dataset_id, 'name': NAMES[kind] + (' excerpt' if state == 'excerpt' else ''),
            'state': state, 'source': URLS[kind], 'pinned_sha256': spec['sha256'] if state != 'excerpt' else None,
            'data_type': 'historical public logs', 'is_synthetic': False})


@app.post('/api/datasets/{kind}/download')
def download(kind: str):
    if kind not in DATASETS:
        raise HTTPException(404, 'Unknown public dataset.')
    spec = DATASETS[kind]
    target = DATA_DIR / spec['file']
    try:
        downloaded = install_sample(kind, target, spec['sha256'])
    except (OSError, ValueError) as error:
        raise HTTPException(502, 'Download failed or could not be verified. Check internet access and retry, or use the CLI downloader.') from error
    message = ('Downloaded and verified against the pinned SHA-256.' if downloaded else
               'The local sample already matches the pinned SHA-256.')
    return {'state': 'verified_raw', 'message': message}



@app.post('/api/upload')
async def upload(request: Request, filename: str = Query('uploaded.log', max_length=200),
                 parser: str = Query('auto', max_length=30), year: int = Query(2005, ge=1970, le=2100)):
    allowed = set(build_parsers()) | {'auto', 'openstack', 'linux_syslog'}
    if parser not in allowed:
        raise HTTPException(400, 'Unsupported parser.')
    name = filename.replace('\\', '/').split('/')[-1] or 'uploaded.log'
    if request.headers.get('content-type', '').split(';')[0] != 'application/octet-stream':
        raise HTTPException(415, 'Send the raw file as application/octet-stream.')
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, 'File exceeds the 2 MiB limit.')
        data.extend(chunk)
    if not data:
        raise HTTPException(400, 'The file is empty.')
    try:
        payload = await run_in_threadpool(parse_bytes, bytes(data), name, parser, year)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return register({**payload, 'dataset_id': 'upload', 'name': name, 'state': 'uploaded',
            'source': None, 'data_type': 'user-provided; provenance not independently verified',
            'is_synthetic': None, 'pinned_sha256': None})


@app.get('/api/evaluation')
def evaluation():
    # Keep research evaluation separate from the historical log exploration view.
    from evaluation.dashboard_data import load_dashboard_snapshot, compute_overview_counts
    snapshot = load_dashboard_snapshot(ROOT / 'artifacts')
    return {'overview': compute_overview_counts(snapshot), 'warnings': snapshot.warnings,
            'experiments': [{'id': e.experiment_id, 'name': e.target_name, 'status': e.status,
                             'dataset': e.dataset_name, 'dataset_type': e.dataset_type,
                             'verified': bool(e.verification and e.verification.get('ok') is True),
                             'metrics': e.metrics.get('rca_metrics', {}) if e.verification and e.verification.get('ok') is True else {}}
                            for e in snapshot.experiments],
            'baselines': snapshot.registered_rca_baselines, 'ablations': snapshot.registered_ablations,
            'performance': [{'id': p.bundle_id, 'verified': bool(p.verification and p.verification.get('ok') is True), 'synthetic': p.is_synthetic, 'benchmark': p.repeated_benchmark if p.verification and p.verification.get('ok') is True else None} for p in snapshot.performance_bundles],
            'llm': asdict(snapshot.llm_status) if snapshot.llm_status else None,
            'robustness': [{'id': r.bundle_id, 'passed': r.n_passed, 'total': r.n_scenarios,
                            'verified': bool(r.verification and r.verification.get('ok') is True),
                            'synthetic': r.is_synthetic} for r in snapshot.robustness_bundles]}
