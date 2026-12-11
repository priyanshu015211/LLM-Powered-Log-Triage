"""Build fictional, explicit-severity logs for the Tracework triage-signal showcase.

The teaching answer key is written separately and is never loaded by the app.
Request order supplies heuristic links, not verified traces or causal proof.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path


START = datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)
REQUEST_PATHS = (
    ('gateway', 'api', 'database'),
    ('gateway', 'auth', 'cache'),
    ('gateway', 'api', 'dns'),
    ('gateway', 'api', 'queue', 'worker'),
)
SCENARIOS = (
    {
        'title': 'Database connection pool exhaustion', 'service': 'database', 'consumer': 'api',
        'context': 'Pool monitor sampled active=72 idle=28; oldest lease age=24s',
        'warning': 'Connection pool usage reached 96/100; oldest lease age=181s',
        'escalation': 'Connection pool wait queue grew to 31; acquisition latency=2450ms',
        'failure': 'Connection acquisition timed out after 3000ms; active=100 idle=0',
        'effect': 'Order lookup failed while waiting for a database connection',
        'recovery': 'Long-held leases released; pool active=22 idle=78; acquisition latency=14ms',
        'explanation': 'The designed cause is connection pool exhaustion associated with long-held leases.',
        'alternative': 'Slow database execution could also retain connections; inspect lease and query timing.',
    },
    {
        'title': 'Cache eviction pressure', 'service': 'cache', 'consumer': 'auth', 'medium': True,
        'context': 'Cache monitor sampled memory=71%; eviction rate=3/s; hit ratio=0.93',
        'warning': 'Cache memory reached 94%; eviction rate=420/s; hit ratio=0.61',
        'escalation': 'Cache lookup latency reached 780ms; hot session keys repeatedly evicted',
        'failure': 'Session cache lookup exceeded 1000ms deadline',
        'effect': 'Session validation could not complete within its cache lookup deadline',
        'recovery': 'Cache memory returned to 68%; eviction rate=2/s; lookup latency=8ms',
        'explanation': 'The designed cause is cache memory pressure and eviction of frequently accessed session keys.',
        'alternative': 'Network delay can also cause slow cache access; compare memory, eviction and client timing.',
    },
    {
        'title': 'Authentication signing-key mismatch', 'service': 'auth', 'consumer': 'api', 'medium': True,
        'context': 'Key refresh completed; verifier active key ids=key-blue,key-green',
        'warning': 'Token verifier received kid=key-amber; key id absent from active key set',
        'escalation': 'Signing-key refresh age=360s; unknown key-id requests continued',
        'failure': 'Token verification rejected: signing key key-amber is unavailable',
        'effect': 'Authenticated account lookup rejected because token signature could not be verified',
        'recovery': 'Key refresh loaded key-amber; verification probe succeeded',
        'explanation': 'The designed cause is a stale verifier key set during signing-key rotation.',
        'alternative': 'Invalid client tokens can produce similar rejections; logs alone do not establish an attack.',
    },
    {
        'title': 'DNS resolver timeouts', 'service': 'dns', 'consumer': 'api',
        'context': 'Resolver probe completed in 11ms; configured upstream=resolver.test',
        'warning': 'Resolver probe latency reached 880ms; upstream reply not received',
        'escalation': 'DNS query retry count=2; outstanding query queue=47',
        'failure': 'DNS query for dependency.test timed out after 1500ms',
        'effect': 'Outbound request failed before connection because dependency hostname could not be resolved',
        'recovery': 'Resolver probe completed in 9ms; outstanding query queue=0',
        'explanation': 'The designed cause is an unavailable or unresponsive DNS upstream.',
        'alternative': 'A network interruption could affect both DNS and application traffic; compare failure stages.',
    },
    {
        'title': 'Queue backlog and publisher rejection', 'service': 'queue', 'consumer': 'api',
        'context': 'Queue depth=20; oldest message age=2s; producer acknowledgement latency=16ms',
        'warning': 'Queue depth reached 4200; oldest message age=190s; consumer acknowledgements stalled',
        'escalation': 'Queue pending bytes reached soft limit; producer acknowledgement latency=2100ms',
        'failure': 'Publisher rejected because queue capacity limit was reached',
        'effect': 'Background job submission failed because the queue refused the publish operation',
        'recovery': 'Consumer acknowledgements resumed; queue depth=120; publish probe accepted',
        'explanation': 'The designed cause is stalled consumption followed by queue capacity exhaustion.',
        'alternative': 'A producer traffic spike could also fill the queue; inspect arrival and acknowledgement rates.',
    },
    {
        'title': 'Worker heap exhaustion', 'service': 'worker', 'consumer': 'queue', 'fatal': True,
        'context': 'Worker heap used=62%; collection pause=18ms; job handler active',
        'warning': 'Worker heap used=94%; allocation rate=380MB/s; collection pause=760ms',
        'escalation': 'Worker full collection reclaimed 1%; heartbeat delayed by 2800ms',
        'failure': 'Job handler allocation failed; heap limit reached',
        'effect': 'Delivery lease expired before worker acknowledgement; job remains pending',
        'recovery': 'Worker restarted; heap used=29%; heartbeat and job acknowledgement succeeded',
        'explanation': 'The designed cause is worker heap exhaustion followed by process termination.',
        'alternative': 'A single oversized job and a gradual memory leak require different fixes; inspect allocation history.',
    },
)


def build_signal_showcase() -> tuple[list[dict], dict]:
    rows: list[dict] = []

    def stamp(seconds: int) -> str:
        return (START + timedelta(seconds=seconds)).isoformat().replace('+00:00', 'Z')

    def record(seconds: int, service: str, severity: str, message: str, request_id: str | None = None) -> None:
        row = {'timestamp': stamp(seconds), 'service': service, 'severity': severity,
               'message': message, 'environment': 'synthetic-showcase'}
        if request_id:
            row['request_id'] = request_id
        rows.append(row)

    # 120 distinct successful request flows, 390 routine stage records. Repeated
    # shared IDs allow the existing pipeline to infer its request-order links.
    for number in range(120):
        flow = REQUEST_PATHS[number % len(REQUEST_PATHS)]
        for stage, service in enumerate(flow):
            record(number * 9 + stage, service, 'INFO',
                   f'Request stage completed; duration_ms={8 + (number + stage) % 17}; status=ok',
                   f'showcase-request-{number:04d}')

    answers = []
    for index, scenario in enumerate(SCENARIOS):
        start = 60 + index * 180
        service, consumer = scenario['service'], scenario['consumer']
        record(start - 12, service, 'INFO', scenario['context'])
        observations = (
            (0, service, 'WARN', scenario['warning']),
            (4, service, 'WARN', scenario['escalation']),
            (8, service, 'ERROR', scenario['failure']),
            (13, consumer, 'WARN', f'Dependency {service} did not provide a usable response; bounded retry scheduled'),
            (18, consumer, 'ERROR', scenario['effect']),
            (25, service, 'WARN', 'Retry budget nearly exhausted; ' + scenario['failure']),
            (32, 'gateway', 'WARN' if scenario.get('medium') else 'ERROR',
             f'Request through {consumer} could not complete; dependency response unavailable'),
            (40, service, 'FATAL' if scenario.get('fatal') else 'ERROR',
             scenario['failure'] + ('; worker process terminated' if scenario.get('fatal') else '; operation aborted')),
            (65, service, 'INFO', scenario['recovery']),
            (72, consumer, 'INFO', f'Dependency {service} returned a usable verification response; processing resumed'),
            (80, 'gateway', 'INFO', f'Probe through {consumer} completed; status=200'),
        )
        for offset, observed_service, level, message in observations:
            record(start + offset, observed_service, level, message)
        # These records are intentionally outside the failure windows. A group
        # with warnings but no errors must not become a detected incident.
        noise_offsets = (120, 123, 126) if index % 2 == 0 else (124,)
        for offset in noise_offsets:
            record(start + offset, 'gateway', 'WARN',
                   'Optional request hint omitted; default applied; request completed successfully')
        answers.append({
            'scenario_id': f'SHOWCASE-{index + 1:02d}', 'title': scenario['title'],
            'first_signal': stamp(start), 'last_signal': stamp(start + 40),
            'recovery_complete': stamp(start + 80), 'designed_fault_service': service,
            'affected_consumer': consumer, 'expected_signal_count': 8,
            'expected_error_count': 3 if scenario.get('medium') else 4,
            'expected_detection_severity': 'Critical' if scenario.get('fatal') else 'Medium' if scenario.get('medium') else 'High',
            'designed_explanation': scenario['explanation'], 'alternative_to_consider': scenario['alternative'],
        })
    rows.sort(key=lambda row: row['timestamp'])
    key = {
        'dataset_id': 'signal-showcase', 'synthetic': True,
        'purpose': 'Offline teaching comparison after an evidence-based investigation; not a real incident or benchmark.',
        'ground_truth_loaded_by_application': False,
        'generator': 'python -m scripts.generate_signal_showcase',
        'record_count': len(rows), 'time_range_utc': {'start': rows[0]['timestamp'], 'end': rows[-1]['timestamp']},
        'expected_default_detector': {'gap_seconds': 45, 'min_signals': 3, 'candidate_count': 6},
        'scenarios': answers,
    }
    return rows, key


def serialize_showcase(rows: list[dict]) -> bytes:
    return ''.join(json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n' for row in rows).encode('utf-8')


def write_signal_showcase(output: Path, *, overwrite: bool = False) -> dict:
    if output.exists() and (not output.is_dir() or any(output.iterdir())) and not overwrite:
        raise FileExistsError('Choose a fresh or empty --out directory, or explicitly pass --overwrite.')
    rows, key = build_signal_showcase()
    raw = serialize_showcase(rows)
    key['telemetry_sha256'] = hashlib.sha256(raw).hexdigest()
    output.mkdir(parents=True, exist_ok=True)
    telemetry = output / 'signal_showcase.jsonl'
    answer_key = output / 'signal_showcase_ground_truth.json'
    telemetry.write_bytes(raw)
    answer_key.write_text(json.dumps(key, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    return {'synthetic': True, 'events': len(rows), 'scenarios': len(SCENARIOS), 'bytes': len(raw),
            'sha256': key['telemetry_sha256'], 'telemetry': str(telemetry), 'offline_answer_key': str(answer_key)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=Path('outputs/signal-showcase-reproduction'))
    parser.add_argument('--overwrite', action='store_true', help='Overwrite only the two generated showcase files.')
    args = parser.parse_args()
    try:
        result = write_signal_showcase(args.out, overwrite=args.overwrite)
    except (OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
