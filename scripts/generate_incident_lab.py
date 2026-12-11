"""Reproduce the bundled fictional incident lab and its separate offline answer key.

This generates observations for workflow practice, not real company incidents or
benchmark evidence. The application reads only incident_lab.jsonl. It never reads
the answer key produced here. Run from the project root:

    python -m scripts.generate_incident_lab
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path


START = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / 'data/demo_incidents'

# Request ordering supports the existing heuristic dependency inference. These
# are simulated request records, not captured traces or a verified topology.
REQUEST_PATHS = (
    ('gateway', 'checkout', 'inventory', 'database'),
    ('gateway', 'catalog', 'cache', 'database'),
    ('gateway', 'checkout', 'payments', 'dns'),
    ('gateway', 'auth', 'cache', 'database'),
    ('gateway', 'checkout', 'queue', 'worker'),
    ('gateway', 'catalog', 'storage', 'database'),
    ('gateway', 'checkout', 'inventory', 'cache'),
    ('gateway', 'checkout', 'payments', 'queue'),
    ('gateway', 'catalog', 'dns', 'cache'),
    ('gateway', 'checkout', 'worker', 'storage'),
)

SCENARIOS = (
    {
        'title': 'Database connection pool exhaustion', 'service': 'database', 'consumer': 'inventory',
        'warning': 'Connection pool usage 96/100; oldest lease age 182s',
        'failure': 'Connection acquisition timed out after 3000ms; pool active=100 idle=0',
        'effect': 'Stock reservation could not acquire a database connection',
        'recovery': 'Pool leases drained after worker restart; active=23 idle=77',
        'root_cause': 'Leaked database connection leases exhausted the configured connection pool.',
        'alternative': 'Increased traffic alone can also exhaust a pool; inspect lease duration and release behavior.',
    },
    {
        'title': 'Cache memory pressure and eviction storm', 'service': 'cache', 'consumer': 'catalog',
        'warning': 'Resident memory 95% of configured limit; eviction rate 420/s',
        'failure': 'Cache write rejected: OOM command not allowed; used_memory=512MiB maxmemory=512MiB',
        'effect': 'Product lookup fell back to slow storage after cache write rejection',
        'recovery': 'Expired entries reclaimed; cache writes accepted and eviction rate 2/s',
        'root_cause': 'The cache reached its memory ceiling while high-cardinality entries accumulated.',
        'alternative': 'A storage slowdown may explain latency but does not explain the explicit cache memory rejection.',
    },
    {
        'title': 'Signing-key rotation mismatch', 'service': 'auth', 'consumer': 'gateway', 'medium': True,
        'warning': 'Token verifier key-set revision remains 16 while signing service reports revision 17',
        'failure': 'Token signature verification failed: key id key-17 absent from active verifier key set',
        'effect': 'Authenticated request returned HTTP 401 after token verifier rejected current signing key',
        'recovery': 'Verifier key set refreshed to revision 17; signature validation succeeded',
        'root_cause': 'Verifiers retained an old public-key set after the signing key rotated.',
        'alternative': 'Expired or malformed user tokens are another explanation for 401 responses; key-set evidence narrows this scenario.',
    },
    {
        'title': 'Resolver timeout cascade', 'service': 'dns', 'consumer': 'payments',
        'warning': 'Resolver outstanding queries=128; upstream response latency above 2000ms',
        'failure': 'Name resolution timed out for settlement.internal after three resolver attempts',
        'effect': 'Settlement connection was not attempted because the target name could not be resolved',
        'recovery': 'Resolver failover completed; settlement.internal resolved in 8ms',
        'root_cause': 'The configured upstream resolver stopped responding within the query deadline.',
        'alternative': 'An unreachable settlement server is a separate fault; these records fail before its connection is attempted.',
    },
    {
        'title': 'Message broker partition unavailable', 'service': 'queue', 'consumer': 'checkout',
        'warning': 'Order-events partition 2 has no current leader; producer retries increasing',
        'failure': 'Publish failed: NOT_LEADER_OR_FOLLOWER for order-events partition 2',
        'effect': 'Order confirmation could not publish its event before the request deadline',
        'recovery': 'Partition 2 elected a leader; publish acknowledgements resumed',
        'root_cause': 'The order-event partition lacked an available leader during broker failover.',
        'alternative': 'Consumer backlog may delay processing but does not directly cause the observed producer leader error.',
    },
    {
        'title': 'Inventory optimistic-lock conflict burst', 'service': 'inventory', 'consumer': 'checkout', 'medium': True,
        'warning': 'Reservation retry ratio exceeded 30%; concurrent writes target the same stock version',
        'failure': 'Reservation rejected: optimistic lock expected version=41 observed version=46',
        'effect': 'Order could not reserve stock after exhausting bounded version-conflict retries',
        'recovery': 'Reservations reloaded current stock versions; bounded retries completed successfully',
        'root_cause': 'Competing reservations used stale stock versions and repeatedly collided.',
        'alternative': 'Low stock also rejects reservations, but the observed failure is a version conflict rather than an availability check.',
    },
    {
        'title': 'Storage volume capacity reached', 'service': 'storage', 'consumer': 'worker', 'fatal': True,
        'warning': 'Artifact volume available_bytes below 1MiB; retention cleanup behind schedule',
        'failure': 'Artifact append failed with ENOSPC; filesystem has no free blocks',
        'effect': 'Export task could not persist its output artifact',
        'recovery': 'Retention cleanup released 3GiB; artifact append and sync completed',
        'root_cause': 'The artifact volume filled because old output files accumulated faster than cleanup.',
        'alternative': 'Filesystem permissions can prevent writes; ENOSPC and the capacity observations support a different explanation.',
    },
    {
        'title': 'Payment circuit breaker opened', 'service': 'payments', 'consumer': 'checkout',
        'warning': 'Settlement request timeout ratio=0.75 over 20 requests; circuit state half-open',
        'failure': 'Settlement request exceeded 2500ms deadline; circuit breaker changed to open',
        'effect': 'Checkout payment authorization rejected while settlement circuit is open',
        'recovery': 'Settlement probe completed in 118ms; circuit breaker returned to closed',
        'root_cause': 'Repeated settlement deadline failures caused the payment circuit breaker to open.',
        'alternative': 'These logs identify the local breaker behavior; the upstream settlement service requires further evidence for its own root cause.',
    },
    {
        'title': 'Worker CPU saturation and missed leases', 'service': 'worker', 'consumer': 'queue',
        'warning': 'CPU utilization 99%; runnable tasks=72; event loop delay 1800ms',
        'failure': 'Task lease renewal missed its 2000ms deadline; scheduler delay 2250ms',
        'effect': 'Task delivery returned to pending after the worker missed lease renewal',
        'recovery': 'Worker concurrency reduced; event loop delay 19ms and lease renewal succeeded',
        'root_cause': 'Excess worker concurrency saturated CPU and delayed lease-renewal scheduling.',
        'alternative': 'Broker connectivity can also cause lost leases; scheduler-delay measurements distinguish this simulated scenario.',
    },
    {
        'title': 'Database lock contention', 'service': 'database', 'consumer': 'storage',
        'warning': 'Metadata transaction has held the catalog lock for 42s; blocked waiters=18',
        'failure': 'Metadata update aborted: lock wait timeout exceeded after 5000ms',
        'effect': 'Artifact metadata commit failed while waiting for the database lock',
        'recovery': 'Long transaction rolled back; lock waiters drained and metadata commit succeeded',
        'root_cause': 'A long-lived metadata transaction blocked other commits until their lock deadlines expired.',
        'alternative': 'Connection-pool exhaustion is a separate scenario in this file; this burst has explicit lock-wait evidence.',
    },
    {
        'title': 'Stale session-cache generation', 'service': 'cache', 'consumer': 'auth', 'medium': True,
        'warning': 'Session cache generation=8 differs from authoritative generation=9 after invalidation',
        'failure': 'Session read rejected: cached generation does not match current revocation generation',
        'effect': 'Session validation failed after cache invalidation left a stale generation',
        'recovery': 'Session namespace rebuilt at generation 9; validation reads accepted',
        'root_cause': 'A missed cache invalidation left session entries on a stale revocation generation.',
        'alternative': 'The event does not establish an attack or compromised account; it records inconsistent session state.',
    },
    {
        'title': 'Worker heap exhaustion and restart', 'service': 'worker', 'consumer': 'checkout', 'fatal': True,
        'warning': 'Heap used 975MiB of 1024MiB limit; allocation rate 86MiB/s',
        'failure': 'Allocation failed after repeated full collections; heap usage did not fall below limit',
        'effect': 'Order enrichment job lost its worker before the result was returned',
        'recovery': 'Worker restarted with bounded batch size; heap usage stabilized at 214MiB',
        'root_cause': 'An unbounded enrichment batch exhausted the worker heap and forced a process restart.',
        'alternative': 'A CPU-only bottleneck does not explain the recorded allocation failures and process exit.',
    },
)


def timestamp(seconds: int) -> str:
    return (START + timedelta(seconds=seconds)).isoformat().replace('+00:00', 'Z')


def build_incident_lab() -> tuple[list[dict], dict]:
    """Return stable observations and a separately serializable teaching key."""
    observations = []

    def record(seconds: int, service: str, severity: str, message: str, request_id: str | None = None):
        row = {'timestamp': timestamp(seconds), 'service': service,
               'severity': severity, 'message': message, 'environment': 'synthetic-lab'}
        if request_id:
            row['request_id'] = request_id
        observations.append(row)

    # Two hundred distinct successful request flows, four records each. The
    # chronologically later service is an observed next stage, not causal proof.
    for sequence in range(200):
        flow = REQUEST_PATHS[sequence % len(REQUEST_PATHS)]
        request_id = f'lab-request-{sequence:04d}'
        for stage, service in enumerate(flow):
            message = (f'Request accepted; dispatching next stage to {flow[stage + 1]}'
                       if stage < len(flow) - 1 else 'Request stage completed successfully; status=ok')
            record(sequence * 12 + stage, service, 'INFO', message, request_id)

    answer_scenarios = []
    for index, scenario in enumerate(SCENARIOS):
        start = 60 + index * 180
        root, consumer = scenario['service'], scenario['consumer']
        # Distinct request IDs avoid encoding error propagation as dependency
        # direction. Healthy request flows above supply the candidate topology.
        incident_events = (
            (0, root, 'WARN', scenario['warning']),
            (3, root, 'ERROR', scenario['failure']),
            (7, root, 'WARN' if scenario.get('medium') else 'ERROR', scenario['failure'] + '; retry budget nearly exhausted'),
            (10, consumer, 'WARN', f'Dependency {root} returned an unsuccessful result; bounded retry scheduled'),
            (14, consumer, 'ERROR', scenario['effect']),
            (20, 'gateway', 'WARN' if scenario.get('medium') else 'ERROR', f'Request through {consumer} did not complete; dependency response unavailable'),
            (26, consumer, 'WARN', f'Retry budget exhausted while waiting on {root}; pausing new work'),
            (34, root, 'FATAL' if scenario.get('fatal') else 'ERROR', scenario['failure'] + ('; process stopped' if scenario.get('fatal') else '; operation aborted')),
            (45, root, 'INFO', scenario['recovery']),
            (54, consumer, 'INFO', f'Dependency {root} accepted the verification request; normal processing resumed'),
            (66, 'gateway', 'INFO', f'Probe through {consumer} completed; status=200'),
        )
        for offset, service, severity, message in incident_events:
            record(start + offset, service, severity, message)

        # Warning-only clusters and isolated warnings must not become incidents.
        noise_offsets = (90, 93, 96) if index % 2 == 0 else (96,)
        for offset in noise_offsets:
            record(start + offset, 'gateway', 'WARN',
                   'Optional client hint was absent; default applied and request completed')
        answer_scenarios.append({
            'scenario_id': f'LAB-{index + 1:02d}', 'title': scenario['title'],
            'first_signal': timestamp(start), 'last_signal': timestamp(start + 34),
            'recovery_complete': timestamp(start + 66),
            'expected_signal_count': 8,
            'expected_error_count': 3 if scenario.get('medium') else 5,
            'expected_detection_severity': 'Critical' if scenario.get('fatal') else 'Medium' if scenario.get('medium') else 'High',
            'designed_fault_service': root, 'affected_consumer': consumer,
            'designed_explanation': scenario['root_cause'],
            'alternative_to_consider': scenario['alternative'],
        })

    observations.sort(key=lambda row: row['timestamp'])
    key = {
        'dataset_id': 'incident-lab', 'synthetic': True,
        'purpose': 'Offline teaching comparison after investigation; not benchmark or company incident evidence.',
        'ground_truth_loaded_by_application': False,
        'generator': 'python -m scripts.generate_incident_lab',
        'expected_default_detector': {'gap_seconds': 45, 'min_signals': 3, 'candidate_count': 12},
        'time_range_utc': {'start': observations[0]['timestamp'], 'end': observations[-1]['timestamp']},
        'record_count': len(observations), 'scenarios': answer_scenarios,
    }
    return observations, key


def serialize_observations(rows: list[dict]) -> bytes:
    return ''.join(json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n' for row in rows).encode('utf-8')


def write_incident_lab(output: Path, *, overwrite: bool = False) -> dict:
    rows, key = build_incident_lab()
    raw = serialize_observations(rows)
    key['telemetry_sha256'] = hashlib.sha256(raw).hexdigest()
    log_path = output / 'incident_lab.jsonl'
    key_path = output / 'incident_lab_ground_truth.json'
    if not overwrite and (log_path.exists() or key_path.exists()):
        raise FileExistsError('Output already exists; choose a fresh --out directory or pass --overwrite to regenerate the bundled fixtures.')
    output.mkdir(parents=True, exist_ok=True)
    log_path.write_bytes(raw)
    key_path.write_text(json.dumps(key, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
    return {'synthetic': True, 'events': len(rows), 'bytes': len(raw), 'scenarios': len(SCENARIOS),
            'telemetry': str(log_path), 'offline_answer_key': str(key_path), 'sha256': key['telemetry_sha256']}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--overwrite', action='store_true', help='Replace generated fixtures in the chosen output folder')
    args = parser.parse_args()
    print(json.dumps(write_incident_lab(args.out, overwrite=args.overwrite), indent=2))


if __name__ == '__main__':
    main()
