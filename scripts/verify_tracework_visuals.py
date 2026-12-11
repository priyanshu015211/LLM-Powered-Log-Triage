"""Optional browser checks for Tracework charts and the incident-lab workflow.

Run from the project root after installing Playwright and Chromium:
  python -m scripts.verify_tracework_visuals --serve

Uses real FastAPI routes over localhost HTTP. No model-provider request is
permitted. Screenshots are optional and remain in the requested output folder.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from threading import Thread
import time
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright


def wait_js(page, expression: str, timeout: float = 20) -> None:
    """Poll through browser automation without requiring page-side eval permission."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if page.evaluate('() => (' + expression + ')'):
            return
        page.wait_for_timeout(50)
    raise AssertionError('Timed out: ' + expression)


def result_count(page) -> int:
    return int(page.locator('#result-count').inner_text().split('/')[0].strip().replace(',', ''))


def verify_compact_evidence(page) -> None:
    """Check bounded summaries against source records and their event links."""
    paths = page.evaluate('state.data.paths')
    dependencies = page.evaluate('state.data.report.dependencies')
    assert len(paths) > 12 and len(dependencies) > 6
    cards = page.locator('.chart-path-card')
    assert cards.count() == 6
    first = cards.first
    assert first.get_attribute('data-source-event') == paths[0]['source_event']
    assert first.get_attribute('data-target-event') == paths[0]['target_event']
    details = first.locator('.chart-record-details')
    assert details.locator('pre').count() == 0
    details.locator('summary').click()
    expect(details.locator('pre')).to_be_visible()
    assert json.loads(details.locator('pre').inner_text()) == paths[0]
    details.locator('summary').click()
    for index, key in enumerate(('source_event', 'target_event')):
        event = page.evaluate('(id) => eventById(id)', paths[0][key])
        assert event
        first.locator('.chart-event-link').nth(index).click()
        expect(page.locator('#event-dialog')).to_be_visible()
        expect(page.locator('#event-detail')).to_contain_text(event['event_id'])
        expect(page.locator('#event-detail')).to_contain_text(event['message'])
        page.locator('#event-dialog').get_by_role('button', name='Done', exact=True).click()
    page.locator('#chart-paths-more').click()
    assert cards.count() == 12
    expect(page.locator('#paths .chart-evidence-heading')).to_contain_text(f'12 of {len(paths)}')
    page.locator('#chart-paths-more').click()
    assert cards.count() == 6
    rows = page.locator('.chart-relationship-row')
    assert rows.count() == 6
    page.locator('#chart-relationships-more').click()
    assert rows.count() == len(dependencies)
    record = rows.first.locator('.chart-record-details')
    record.locator('summary').click()
    expect(record.locator('pre')).to_be_visible()
    assert json.loads(record.locator('pre').inner_text()) == dependencies[0]
    page.locator('#chart-relationships-more').click()
    assert rows.count() == 6


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path.cwd())
    parser.add_argument('--base-url', default='http://127.0.0.1:8012')
    parser.add_argument('--serve', action='store_true')
    parser.add_argument('--browser', help='Optional Chromium executable path')
    parser.add_argument('--browser-args-json', type=Path)
    parser.add_argument('--output', type=Path, default=Path('outputs/visuals-verification'))
    parser.add_argument('--screenshots', action='store_true')
    args = parser.parse_args()
    args.project = args.project.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.project))
    server = None
    checks, errors, calls, forbidden_calls, asset_failures = [], [], [], [], []

    def capture(page, name: str, *, full_page: bool = True) -> None:
        if args.screenshots:
            page.screenshot(path=args.output / name, full_page=full_page)

    if args.serve:
        import uvicorn
        from app.web_api import app
        address = urlparse(args.base_url)
        assert address.hostname in ('127.0.0.1', 'localhost')
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=address.port or 80, log_level='error'))
        Thread(target=server.run, daemon=True).start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        assert server.started, 'Local API did not start'

    try:
        with sync_playwright() as playwright:
            browser_args = json.loads(args.browser_args_json.read_text()) if args.browser_args_json else []
            browser_args = [item for item in browser_args if item not in ('--disable-web-security', '--allow-running-insecure-content')]
            launch = {'headless': True, 'args': browser_args}
            if args.browser:
                launch['executable_path'] = args.browser
            browser = playwright.chromium.launch(**launch)
            context = browser.new_context(viewport={'width': 1440, 'height': 1000}, device_scale_factor=1)
            page = context.new_page()
            page.set_default_timeout(20000)
            page.on('pageerror', lambda error: errors.append(str(error)))

            def guard(route):
                request = route.request
                path = urlparse(request.url).path
                if path.startswith('/api/'):
                    body = None
                    if request.post_data and request.headers.get('content-type', '').startswith('application/json'):
                        body = request.post_data_json
                    calls.append({'method': request.method, 'path': path, 'mode': body.get('mode') if isinstance(body, dict) else None})
                    if path == '/api/workspace/ask' or (path == '/api/workspace/investigate' and (body or {}).get('mode', 'preview') != 'preview'):
                        forbidden_calls.append(path)
                        route.abort()
                        return
                route.continue_()

            page.route('**/*', guard)
            page.on('response', lambda response: asset_failures.append((urlparse(response.url).path, response.status)) if '/assets/' in response.url and response.status >= 400 else None)
            initial = page.goto(args.base_url, wait_until='domcontentloaded')
            assert "script-src 'self'" in initial.headers.get('content-security-policy', '')
            wait_js(page, "typeof state !== 'undefined' && state.data && !state.loading && window.TraceworkCharts")
            assert page.locator('script[src^="/assets/visuals.js"]').count() == 1
            assert page.locator('link[href^="/assets/visuals.css"]').count() == 1
            checks.append('Real HTTP application loads chart assets with the application CSP enabled')

            page.select_option('#dataset', 'incident-lab')
            wait_js(page, "state.data.dataset_id === 'incident-lab' && !state.loading")
            total = page.evaluate('state.data.events.length')
            assert 122 < total <= 2000
            assert page.evaluate('state.data.report.ingest.failures') == 0
            assert page.evaluate('state.data.is_synthetic') is True
            expect(page.locator('#notice')).to_contain_text('Synthetic')
            assert page.locator('#error').is_hidden()
            assert page.evaluate('state.data.report.dependencies.length') > 0
            checks.append(f'Incident lab loads {total} parsed events, zero failures, visible synthetic provenance and data-derived dependencies')
            capture(page, 'overview-desktop.png')

            # Severity actions must clear old filters and display the exact selected records.
            expected_errors = page.evaluate("state.data.events.filter(event => event.severity === 'ERROR').length")
            page.locator('.chart-level-button[data-level="ERROR"]').focus()
            page.keyboard.press('Enter')
            expect(page.locator('#logs')).to_be_visible()
            assert page.locator('#severity-filter').input_value() == 'ERROR'
            assert result_count(page) == expected_errors
            page.fill('#search', 'a query that should be cleared by chart drilldown')
            page.locator('[data-view="overview"]').click()
            service_button = page.locator('.chart-service-button').first
            service_name = service_button.get_attribute('data-service')
            expected_service = page.evaluate('(service) => state.data.events.filter(event => (event.service || "Unknown") === service).length', service_name)
            service_button.click()
            assert page.locator('#service-filter').input_value() == service_name
            assert page.locator('#severity-filter').input_value() == ''
            assert page.locator('#search').input_value() == ''
            assert result_count(page) == expected_service
            checks.append('Keyboard severity and service drilldowns show exact source-derived counts and clear stale filters')

            # Every timestamped record belongs to exactly one displayed bin.
            page.locator('[data-view="overview"]').click()
            bins = page.locator('.chart-bin').evaluate_all('nodes => nodes.map(node => ({start:Number(node.dataset.binStart),end:Number(node.dataset.binEndExclusive),count:Number(node.dataset.binCount),signals:Number(node.dataset.binSignals)}))')
            assert bins and all(item['end'] > item['start'] for item in bins)
            timed_count = page.evaluate('state.data.events.filter(event => Number.isFinite(Date.parse(event.timestamp_iso))).length')
            assert sum(item['count'] for item in bins) == timed_count
            for index, item in enumerate(bins):
                expected = page.evaluate('bounds => state.data.events.filter(event => { const time = Date.parse(event.timestamp_iso); return time >= bounds.start && time < bounds.end; }).length', item)
                assert expected == item['count'], (index, item, expected)
            page.locator('.chart-bin').first.focus()
            expect(page.locator('#chart-tooltip')).to_be_visible()
            expect(page.locator('#chart-tooltip')).to_contain_text(f"{bins[0]['count']} events")
            page.keyboard.press('ArrowRight')
            expect(page.locator('.chart-bin').nth(1)).to_be_focused()
            page.keyboard.press('End')
            expect(page.locator('.chart-bin').last).to_be_focused()
            page.locator('.chart-bin').first.hover()
            expect(page.locator('#chart-tooltip')).to_contain_text(f"{bins[0]['count']} events")
            page.locator('#chart-mode-signals').click()
            expect(page.locator('#chart-mode-signals')).to_have_attribute('aria-pressed', 'true')
            signal_bins = page.locator('.chart-bin').evaluate_all('nodes => nodes.map(node => ({start:Number(node.dataset.binStart),end:Number(node.dataset.binEndExclusive),count:Number(node.dataset.binCount),signals:Number(node.dataset.binSignals)}))')
            signal_count = page.evaluate("state.data.events.filter(event => ['WARN','WARNING','ERROR','CRITICAL','FATAL'].includes(event.severity)).length")
            assert sum(item['signals'] for item in signal_bins) == signal_count
            index = max(range(len(signal_bins)), key=lambda number: signal_bins[number]['signals'])
            selected = signal_bins[index]
            page.locator('.chart-bin').nth(index).focus()
            page.keyboard.press('Enter')
            expect(page.locator('#logs')).to_be_visible()
            assert result_count(page) == selected['signals']
            expected_ids = page.evaluate("bounds => state.data.events.filter(event => { const time=Date.parse(event.timestamp_iso); return time >= bounds.start && time < bounds.end && ['WARN','WARNING','ERROR','CRITICAL','FATAL'].includes(event.severity); }).map(event => event.event_id)", selected)
            visible_ids = page.locator('#log-table tr[data-event]').evaluate_all('nodes => nodes.map(node => node.dataset.event)')
            assert set(visible_ids) <= set(expected_ids)
            checks.append('Time bins account for every timestamped event exactly once; keyboard Signals drilldown matches exact inclusive/exclusive bounds')

            page.locator('[data-view="evidence"]').click()
            expect(page.locator('#topology-canvas svg')).to_be_visible()
            edge_titles = page.locator('.chart-topology-edge title').all_text_contents()
            expected_edges = page.evaluate("state.data.report.dependencies.map(edge => `${edge.consumer} → ${edge.provider} · ${edge.observation_count} observations · ${edge.source}`)")
            assert sorted(edge_titles) == sorted(expected_edges)
            verify_compact_evidence(page)
            checks.append('Compact path and relationship lists expand accurately; source/target links and lazy raw details preserve original evidence')
            page.evaluate('window.scrollTo(0,0)')
            capture(page, 'topology-desktop.png', full_page=False)
            topology_node = page.locator('#topology-canvas g[role="button"][data-service]').first
            selected_service = topology_node.get_attribute('data-service')
            topology_node.focus()
            page.keyboard.press('Enter')
            open_logs = page.get_by_role('button', name='Open service logs', exact=True)
            expect(open_logs).to_be_enabled()
            open_logs.click()
            assert page.locator('#service-filter').input_value() == selected_service
            assert result_count(page) == page.evaluate('(service) => state.data.events.filter(event => (event.service || "Unknown") === service).length', selected_service)
            checks.append('Graph edges retain recorded direction and provenance; keyboard selection opens correct service records')

            page.locator('[data-view="incidents"]').click()
            page.locator('#detect-incidents').click()
            wait_js(page, "cases.filter(incident => incident.datasetId === 'incident-lab').length === 12")
            assert page.evaluate('active') is None
            expect(page.locator('#detection-summary')).to_be_visible()
            page.locator('#detect-incidents').click()
            wait_js(page, "document.getElementById('detection-summary')?.textContent.includes('already')")
            assert page.evaluate("cases.filter(incident => incident.datasetId === 'incident-lab').length") == 12
            assert page.locator('#incident-register').get_by_role('button', name='Open investigation', exact=True).count() == 12
            capture(page, 'incidents-desktop.png')
            page.get_by_role('button', name='Open first investigation', exact=True).click()
            expect(page.locator('#investigation')).to_be_visible()
            assert page.evaluate('caseFor().candidates.length') > 0
            assert page.locator('.timeline-event:visible').count() > 0
            checks.append('Default detection finds twelve candidates, a repeat deduplicates them, and the explicit Open investigation workflow selects a case')

            evidence_panel = page.locator('#investigation-content article.panel').filter(has=page.get_by_role('heading', name='Evidence retrieval', exact=True))
            candidate = page.evaluate('eventById(caseFor().candidates[0])')
            evidence_panel.get_by_label('Evidence query', exact=True).fill(candidate['message'])
            evidence_panel.get_by_role('button', name='Retrieve evidence', exact=True).click()
            wait_js(page, 'retrieval.length > 0')
            hit_index = page.evaluate('retrieval.findIndex(hit => hit.event.event_id !== caseFor().candidates[0] && hit.event.timestamp_iso)')
            assert hit_index >= 0, 'Retrieval returned no distinct timestamped evidence'
            hit = evidence_panel.locator('.evidence-row').nth(hit_index)
            hit.get_by_role('button', name='Attach evidence', exact=True).click()
            assert page.evaluate('caseFor().annotations.length') == 1
            page.get_by_role('button', name='View root cause analysis', exact=True).click()
            page.get_by_role('button', name='Build evidence package', exact=True).click()
            expect(page.locator('#rca-content')).to_contain_text('Evidence package built locally.')
            assert page.evaluate('results[active].mode') == 'preview'
            assert page.evaluate('results[active].package.candidates.some(candidate => candidate.evidence_items.length > 0)') is True
            capture(page, 'evidence-preview-desktop.png')
            checks.append('Investigation retrieves actual log evidence, attaches an operator annotation and builds a local evidence package')

            # Independent millisecond fixture catches dropped first/last records and
            # adjacent-bin overlap; no expected bins are generated by app helpers.
            fixture_times = ['00.050', '00.051', '00.999', '01.000', '01.001', '01.999', '02.500']
            fixture_levels = ['INFO', 'ERROR', 'WARN', 'INFO', 'ERROR', 'FATAL', 'INFO']
            fixture = '\n'.join(json.dumps({'timestamp': '2026-12-02T10:00:' + stamp + 'Z', 'service': 'boundary-service', 'severity': severity, 'message': f'Timestamp boundary record {index}'}) for index, (stamp, severity) in enumerate(zip(fixture_times, fixture_levels))) + '\n'
            page.locator('#upload-top').click()
            page.locator('#file').set_input_files({'name': 'chart-boundaries.jsonl', 'mimeType': 'text/plain', 'buffer': fixture.encode()})
            page.select_option('#parser', 'jsonl')
            page.get_by_role('button', name='Analyze file', exact=True).click()
            wait_js(page, "state.data.dataset_id === 'upload' && !state.loading")
            assert page.evaluate('state.data.events.length') == 7
            page.locator('[data-view="overview"]').click()
            boundary_bins = page.locator('.chart-bin').evaluate_all('nodes => nodes.map(node => ({start:Number(node.dataset.binStart),end:Number(node.dataset.binEndExclusive),count:Number(node.dataset.binCount)}))')
            assert sum(item['count'] for item in boundary_bins) == 7
            membership = page.evaluate('bins => state.data.events.map(event => bins.filter(bin => Date.parse(event.timestamp_iso) >= bin.start && Date.parse(event.timestamp_iso) < bin.end).length)', boundary_bins)
            assert membership == [1] * 7
            nonempty = [index for index, item in enumerate(boundary_bins) if item['count']]
            for index in (nonempty[0], nonempty[-1]):
                page.locator('[data-view="overview"]').click()
                page.locator('.chart-bin').nth(index).focus()
                page.keyboard.press('Enter')
                assert result_count(page) == boundary_bins[index]['count']
                assert page.locator('#date-from').input_value()
                assert page.locator('#date-to').input_value()
            checks.append('An independent millisecond-boundary fixture has exact one-bin membership and includes first/last records in drilldown')

            # A zero-signal dataset must not gain fabricated signal marks or open
            # all records when the operator asks to inspect signals.
            quiet_fixture = '\n'.join(json.dumps({'timestamp': '2026-12-02T10:00:' + stamp + 'Z', 'service': 'quiet-service', 'severity': 'INFO', 'message': f'Healthy record {index}'}) for index, stamp in enumerate(fixture_times)) + '\n'
            page.locator('#upload-top').click()
            page.locator('#file').set_input_files({'name': 'chart-no-signals.jsonl', 'mimeType': 'text/plain', 'buffer': quiet_fixture.encode()})
            page.select_option('#parser', 'jsonl')
            page.get_by_role('button', name='Analyze file', exact=True).click()
            wait_js(page, "state.data.dataset_id === 'upload' && state.data.events[0]?.service === 'quiet-service' && !state.loading")
            page.locator('[data-view="overview"]').click()
            assert page.locator('.chart-level-button[data-level="ERROR"]').count() == 0
            assert page.locator('.chart-signal-bar').count() == 0
            page.locator('#chart-mode-signals').click()
            assert page.locator('.chart-head-stat strong').inner_text() == '0'
            assert page.locator('.chart-bin').evaluate_all('nodes => nodes.every(node => Number(node.dataset.binSignals) === 0)') is True
            page.locator('.chart-bin').first.focus()
            page.keyboard.press('Enter')
            assert result_count(page) == 0
            checks.append('A healthy zero-signal fixture shows zero signal marks and returns zero rows from Signals drilldown')

            # Chart mode, graph selection and log filters must not leak into another source.
            page.locator('[data-view="overview"]').click()
            page.locator('#chart-mode-signals').click()
            expect(page.locator('#chart-mode-signals')).to_have_attribute('aria-pressed', 'true')
            page.select_option('#dataset', 'presentation-demo')
            wait_js(page, "state.data.dataset_id === 'presentation-demo' && !state.loading")
            page.locator('[data-view="overview"]').click()
            expect(page.locator('#chart-mode-all')).to_have_attribute('aria-pressed', 'true')
            assert page.locator('#service-filter').input_value() == ''
            assert page.locator('#severity-filter').input_value() == ''
            assert page.locator('#date-from').input_value() == ''
            assert page.locator('#date-to').input_value() == ''
            assert page.locator('#chart-service-select').input_value() == ''
            assert page.evaluate("cases.filter(incident => incident.datasetId === 'incident-lab').length") == 12
            page.select_option('#dataset', 'incident-lab')
            wait_js(page, "state.data.dataset_id === 'incident-lab' && !state.loading")
            checks.append('Switching sources resets chart mode and log-filter state without deleting saved incident cases')

            # Page-level overflow is distinct from deliberate scrolling inside a graph/table.
            for width, height in ((1440, 1000), (820, 1180), (390, 844), (320, 740)):
                page.set_viewport_size({'width': width, 'height': height})
                for view in ('overview', 'incidents', 'evidence'):
                    page.evaluate('(view) => showView(view)', view)
                    page.evaluate('window.scrollTo(0,0)')
                    page.wait_for_timeout(100)
                    size = page.evaluate('({width:innerWidth, scroll:document.documentElement.scrollWidth})')
                    assert size['scroll'] <= size['width'] + 1, (view, width, size)
                    if width in (1440, 390, 820):
                        capture(page, f'{view}-{width}.png')
            checks.append('Overview, incidents and topology fit 320/390/820/1440px without page-level horizontal overflow')
            assert not errors, errors
            assert not asset_failures, asset_failures
            assert not forbidden_calls, forbidden_calls
            assert any(call['path'] == '/api/workspace/investigate' and call['mode'] == 'preview' for call in calls)
            checks.append('No uncaught JavaScript errors, failed chart assets or provider calls')
            result = {'checks_passed': len(checks), 'checks': checks, 'uncaught_errors': errors, 'provider_calls': len(forbidden_calls), 'transport': 'real localhost HTTP', 'api_requests': len(calls)}
            (args.output / 'results.json').write_text(json.dumps(result, indent=2) + '\n')
            print(json.dumps(result, indent=2))
            browser.close()
    finally:
        if server:
            server.should_exit = True


if __name__ == '__main__':
    main()
