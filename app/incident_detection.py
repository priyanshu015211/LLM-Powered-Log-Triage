"""Local heuristic incident discovery, not a confirmed outage or attack classifier."""
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Iterable

from fastapi import APIRouter
from pydantic import Field
from app.investigation_api import Input, snapshot

router = APIRouter(prefix='/api/workspace')
ERROR = {'ERROR', 'CRITICAL', 'FATAL'}
SIGNAL = ERROR | {'WARN', 'WARNING'}


class DetectionInput(Input):
    gap_seconds: int = Field(default=45, ge=5, le=300)
    min_signals: int = Field(default=3, ge=2, le=30)


def detect(records: Iterable[dict], gap_seconds=45, min_signals=3):
    timed = []
    for row in records:
        try:
            t = datetime.fromisoformat(row['timestamp_iso'])
            if t.utcoffset() is None:
                continue
        except (KeyError, ValueError, TypeError):
            continue
        timed.append((t, row))
    timed.sort(key=lambda pair: (pair[0], pair[1]['event_id']))
    groups = []
    for t, row in timed:
        if row.get('severity') not in SIGNAL:
            continue
        if not groups or (t - groups[-1][-1][0]).total_seconds() > gap_seconds:
            groups.append([])
        groups[-1].append((t, row))
    incidents = []
    for group in groups:
        errors = sum(r.get('severity') in ERROR for _, r in group)
        if len(group) < min_signals or not errors:
            continue
        first, last = group[0][0], group[-1][0]
        signal_ids = [r['event_id'] for _, r in group]
        services = sorted({r.get('service') or 'Unknown' for _, r in group})
        candidates = {}
        for _, r in group:
            if r.get('severity') in ERROR:
                candidates.setdefault(r.get('service') or 'Unknown', r['event_id'])
        context_start, context_end = first - timedelta(seconds=15), last + timedelta(seconds=30)
        severity = 'Critical' if any(r.get('severity') in {'CRITICAL','FATAL'} for _, r in group) else 'High' if errors >= 4 else 'Medium'
        incidents.append({'detection_id': sha256('|'.join(signal_ids).encode()).hexdigest()[:24],
                          'title': f"{group[0][1].get('service') or 'Unknown'} / correlated error burst",
                          'severity': severity, 'first_seen': first.isoformat(), 'last_seen': last.isoformat(),
                          'context_start': context_start.isoformat(), 'context_end': context_end.isoformat(),
                          'services': services, 'signal_count': len(group), 'error_count': errors,
                          'event_count': sum(context_start <= t <= context_end for t, _ in timed),
                          'signal_ids': signal_ids, 'candidate_ids': list(candidates.values())[:10]})
    return incidents


@router.post('/detect')
def detect_endpoint(body: DetectionInput):
    store = snapshot(body.token)
    records = [store.require(i).model_dump(mode='json') for i in store.ids()]
    return {'incidents': detect(records, body.gap_seconds, body.min_signals),
            'method': 'Temporal clustering of warning/error events; minimum one error per cluster.',
            'note': 'Candidates only. Severity is heuristic, not measured impact. Timing is not causal proof.'}
