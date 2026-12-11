"""Optional real-browser checks for the signal showcase and refined workspace.

Run from the project root after installing Playwright and Chromium:
  python -m scripts.verify_tracework_studio --serve

The browser context is isolated. Model-provider actions are blocked. Screenshots
are optional internal review artifacts saved only in the chosen output folder.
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

from scripts.verify_tracework_visuals import result_count, wait_js


SIGNAL_LEVELS = ('WARN', 'WARNING', 'ERROR', 'CRITICAL', 'FATAL')


def navigate(page, view: str) -> None:
    page.locator(f'[data-view="{view}"]').click()
    expect(page.locator(f'#{view}')).to_be_visible()


def select_source(page, source: str) -> None:
    page.select_option('#dataset', source)
    wait_js(page, f'state.data.dataset_id === {json.dumps(source)} && !state.loading')


def signal_action(card, action: str):
    service = card.get_attribute('data-service')
    label = {'Inspect': f'Inspect {service} signal', 'Explore logs': f'Explore {service} signals',
             'Investigate': f'Investigate {service} signal'}[action]
    return card.get_by_role('button', name=label, exact=True)


def verify_local_package(page) -> None:
    """Use a distinct retrieved record, then exercise the real preview route."""
    panel = page.locator('#investigation-content article.panel').filter(
        has=page.get_by_role('heading', name='Evidence retrieval', exact=True))
    candidate = page.evaluate('eventById(caseFor().candidates[0])')
    assert candidate and candidate['timestamp_iso']
    panel.get_by_label('Evidence query', exact=True).fill(candidate['message'])
    panel.get_by_role('button', name='Retrieve evidence', exact=True).click()
    wait_js(page, 'retrieval.length > 0')
    index = page.evaluate('retrieval.findIndex(hit => hit.event.event_id !== caseFor().candidates[0] && hit.event.timestamp_iso)')
    assert index >= 0, 'No distinct timestamped evidence returned'
    panel.locator('.evidence-row').nth(index).get_by_role('button', name='Attach evidence', exact=True).click()
    assert page.evaluate('caseFor().annotations.length') >= 1
    page.get_by_role('button', name='View root cause analysis', exact=True).click()
    page.get_by_role('button', name='Build evidence package', exact=True).click()
    expect(page.locator('#rca-content')).to_contain_text('Evidence package built locally.')
    assert page.evaluate('results[active].mode') == 'preview'
    assert page.evaluate('results[active].package.candidates.some(candidate => candidate.evidence_items.length > 0)')


def verify_pending_source_wins(page) -> None:
    """Hold real responses so the old detect resolves during a pending switch."""
    before_cases = page.evaluate('cases.map(item => item.id)')
    before_active = page.evaluate('active')
    page.evaluate("""() => {
      window.__studioFetch = window.fetch;
      window.__studioHeld = {};
      window.__studioRelease = {};
      window.fetch = async (...args) => {
        const path = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, location.href).pathname;
        const response = await window.__studioFetch(...args);
        if (path === '/api/workspace/detect' || path === '/api/datasets/demo') {
          window.__studioHeld[path] = true;
          await new Promise(resolve => { window.__studioRelease[path] = resolve; });
        }
        return response;
      };
    }""")
    try:
        action = signal_action(page.locator('.triage-signal-card').first, 'Investigate')
        action.click()
        wait_js(page, "window.__studioHeld['/api/workspace/detect']")
        page.select_option('#dataset', 'demo')
        wait_js(page, "state.loading && window.__studioHeld['/api/datasets/demo']")
        page.evaluate("window.__studioRelease['/api/workspace/detect']()")
        expect(action).to_be_enabled()
        assert page.evaluate('cases.map(item => item.id)') == before_cases
        assert page.evaluate('active') == before_active
        assert page.evaluate('state.view') == 'overview'
        page.evaluate("window.__studioRelease['/api/datasets/demo']()")
        wait_js(page, "state.data.dataset_id === 'demo' && !state.loading")
        assert page.evaluate('cases.map(item => item.id)') == before_cases
    finally:
        page.evaluate("""() => {
          for (const release of Object.values(window.__studioRelease || {})) release();
          window.fetch = window.__studioFetch;
        }""")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path.cwd())
    parser.add_argument('--base-url', default='http://127.0.0.1:8013')
    parser.add_argument('--serve', action='store_true')
    parser.add_argument('--browser', help='Optional Chromium executable path')
    parser.add_argument('--browser-args-json', type=Path)
    parser.add_argument('--output', type=Path, default=Path('outputs/studio-verification'))
    parser.add_argument('--screenshots', action='store_true')
    args = parser.parse_args()
    args.project = args.project.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.project))
    server = None
    checks, errors, calls, provider_calls, asset_failures = [], [], [], [], []
    dimensions = []

    def capture(page, name: str, selector: str | None = None) -> None:
        if not args.screenshots:
            return
        if selector:
            page.locator(selector).screenshot(path=args.output / name)
        else:
            page.screenshot(path=args.output / name, full_page=False)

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
                    mode = body.get('mode') if isinstance(body, dict) else None
                    calls.append({'method': request.method, 'path': path, 'mode': mode})
                    if path == '/api/workspace/ask' or (path == '/api/workspace/investigate' and (mode or 'preview') != 'preview'):
                        provider_calls.append(path)
                        route.abort()
                        return
                route.continue_()

            page.route('**/*', guard)
            page.on('response', lambda response: asset_failures.append((urlparse(response.url).path, response.status))
                    if '/assets/' in response.url and response.status >= 400 else None)
            initial = page.goto(args.base_url, wait_until='domcontentloaded')
            assert "script-src 'self'" in initial.headers.get('content-security-policy', '')
            wait_js(page, "typeof state !== 'undefined' && state.data && !state.loading && typeof renderSignals === 'function'")
            assert page.locator('script[src^="/assets/signals.js"]').count() == 1
            assert page.locator('link[href^="/assets/studio.css"]').count() == 1
            assert page.evaluate('state.data.dataset_id') == 'signal-showcase'
            checks.append('The real HTTP application loads signal and studio assets with its CSP enabled')

            # Genuine Linux records have no explicit severity. Message wording
            # must not be silently converted into warning/error labels.
            select_source(page, 'linux-excerpt')
            navigate(page, 'overview')
            assert page.evaluate('state.data.events.every(event => !event.severity)')
            expect(page.locator('#triage-signal-total')).to_have_text('0')
            assert page.locator('.triage-signal-card').count() == 0
            expect(page.locator('#signal-summary')).to_contain_text('severity')
            expect(page.locator('#load-signal-showcase')).to_be_visible()
            capture(page, 'linux-empty-state.png', '#triage-panel')
            checks.append('The genuine Linux excerpt retains missing severity, shows zero explicit signals and offers the showcase action')

            page.locator('#load-signal-showcase').focus()
            page.keyboard.press('Enter')
            wait_js(page, "state.data.dataset_id === 'signal-showcase' && !state.loading")
            position = page.evaluate("({panel:document.getElementById('triage-panel').getBoundingClientRect().top,toolbar:document.querySelector('.topbar').getBoundingClientRect().bottom})")
            assert position['panel'] >= position['toolbar'] - 1, position
            events = page.evaluate('state.data.events')
            assert 400 <= len(events) <= 650
            assert page.evaluate('state.data.is_synthetic')
            assert page.evaluate('state.data.report.ingest.failures') == 0
            expect(page.locator('#notice')).to_contain_text('Synthetic')
            explicit = [event for event in events if event['severity'] in SIGNAL_LEVELS]
            errors_only = [event for event in events if event['severity'] in ('ERROR', 'CRITICAL', 'FATAL')]
            by_service = {}
            for event in explicit:
                by_service.setdefault(event['service'] or 'Unknown', []).append(event)
            expect(page.locator('#triage-signal-total')).to_have_text(str(len(explicit)))
            assert page.locator('.triage-signal-card').count() == min(3, len(by_service))
            if len(by_service) > 3:
                page.locator('#signal-show-more').click()
            assert page.locator('.triage-signal-card').count() == len(by_service)
            for card in page.locator('.triage-signal-card').all():
                service = card.get_attribute('data-service')
                records = by_service[service]
                assert int(card.get_attribute('data-count')) == len(records)
                assert int(card.get_attribute('data-errors')) == len([event for event in records if event['severity'] in ('ERROR', 'CRITICAL', 'FATAL')])
                assert int(card.get_attribute('data-warnings')) == len([event for event in records if event['severity'] in ('WARN', 'WARNING')])
                first_seen = min(event['timestamp_iso'] for event in records)
                last_seen = max(event['timestamp_iso'] for event in records)
                assert card.get_attribute('data-first-seen') == first_seen
                assert card.get_attribute('data-last-seen') == last_seen
            checks.append(f'The showcase loads {len(events)} synthetic records; every service signal count, error/warning split and first/last time agrees with original events')
            if len(by_service) > 3:
                page.locator('#signal-show-more').click()
            page.evaluate('window.scrollTo(0,0)')
            capture(page, 'overview-first-1440.png')
            capture(page, 'signals-first-1440.png', '#triage-panel')

            # Filters are independent of the board implementation's summary helper.
            page.get_by_role('button', name='Error signals', exact=True).click()
            expect(page.locator('#triage-signal-total')).to_have_text(str(len(errors_only)))
            first = page.locator('.triage-signal-card').first
            selected_service = first.get_attribute('data-service')
            selected_errors = [event for event in errors_only if (event['service'] or 'Unknown') == selected_service]
            assert int(first.get_attribute('data-count')) == len(selected_errors)
            signal_action(first, 'Inspect').click()
            expect(page.locator('#event-dialog')).to_be_visible()
            inspected_id = page.evaluate('state.selectedEvent.event_id')
            assert inspected_id in {event['event_id'] for event in selected_errors}
            expect(page.locator('#event-detail')).to_contain_text(next(event['message'] for event in selected_errors if event['event_id'] == inspected_id))
            page.locator('#event-dialog').get_by_role('button', name='Done', exact=True).click()
            signal_action(first, 'Explore logs').focus()
            page.keyboard.press('Enter')
            expect(page.locator('#logs')).to_be_visible()
            assert page.locator('#service-filter').input_value() == selected_service
            assert result_count(page) == len(selected_errors)
            page.fill('#search', 'stale text that must be cleared')
            navigate(page, 'overview')
            page.get_by_role('button', name='All signals', exact=True).click()
            first = page.locator('.triage-signal-card').first
            service = first.get_attribute('data-service')
            signal_action(first, 'Explore logs').click()
            assert page.locator('#search').input_value() == ''
            assert result_count(page) == len(by_service[service])
            checks.append('Signal modes, event inspection and keyboard log drilldown use exact source records and clear stale filters')

            navigate(page, 'overview')
            verify_pending_source_wins(page)
            checks.append('A pending source switch discards a late signal-detection response without creating or selecting a stale case')
            select_source(page, 'signal-showcase')
            signal_action(page.locator('.triage-signal-card').first, 'Investigate').click()
            expect(page.locator('#investigation')).to_be_visible()
            wait_js(page, "caseFor() && compatible(caseFor()) && caseFor().status === 'Investigating'")
            initial_case = page.evaluate('caseFor()')
            assert initial_case['datasetId'] == 'signal-showcase'
            assert initial_case['candidates']
            assert initial_case.get('detection'), 'A qualifying showcase burst should open its detected case'
            assert set(initial_case['candidates']) <= {event['event_id'] for event in events}
            navigate(page, 'overview')
            signal_action(page.locator('.triage-signal-card').first, 'Investigate').click()
            wait_js(page, f'caseFor()?.id === {json.dumps(initial_case["id"])} && state.view === "investigation"')
            assert page.evaluate("cases.filter(item => item.datasetId === 'signal-showcase').length") == 1
            checks.append('Investigate opens the real matching detected case, marks it Investigating, and reuses the same case on repeat')

            navigate(page, 'incidents')
            page.locator('#detect-incidents').click()
            wait_js(page, "cases.filter(item => item.datasetId === 'signal-showcase').length === 6")
            expect(page.locator('#detection-summary')).to_contain_text('6 candidates found')
            page.locator('#detect-incidents').click()
            expect(page.locator('#detection-summary')).to_contain_text('0 new')
            assert page.evaluate("cases.filter(item => item.datasetId === 'signal-showcase').length") == 6
            page.get_by_role('button', name='Open first investigation', exact=True).click()
            verify_local_package(page)
            checks.append('Default discovery finds six cases without duplicates; distinct retrieved evidence builds a real local package')

            # The preserved chart helpers still account for every event exactly
            # once after the overview markup and styles change.
            navigate(page, 'overview')
            bins = page.locator('.chart-bin').evaluate_all('nodes => nodes.map(node => ({start:Number(node.dataset.binStart),end:Number(node.dataset.binEndExclusive),count:Number(node.dataset.binCount)}))')
            assert bins
            for item in bins:
                expected = page.evaluate('bounds => state.data.events.filter(event => { const time=Date.parse(event.timestamp_iso); return time >= bounds.start && time < bounds.end; }).length', item)
                assert expected == item['count']
            assert sum(item['count'] for item in bins) == len(events)
            checks.append('Reordered activity charts retain exact source-derived time bins')

            # Warning-only records still support explicit manual investigation;
            # they must not become a fabricated detected error burst.
            warning_fixture = '\n'.join(json.dumps({
                'timestamp': f'2026-12-03T11:00:{second:02d}Z', 'service': 'manual-warning-service',
                'severity': severity, 'message': f'Queue wait observation {index}'
            }) for index, (second, severity) in enumerate(((0, 'WARN'), (7, 'INFO'), (10, 'WARN'), (17, 'WARN')))) + '\n'
            page.locator('#upload-top').click()
            page.locator('#file').set_input_files({'name': 'manual-warning-signals.jsonl', 'mimeType': 'text/plain', 'buffer': warning_fixture.encode()})
            page.select_option('#parser', 'jsonl')
            page.get_by_role('button', name='Analyze file', exact=True).click()
            wait_js(page, "state.data.dataset_id === 'upload' && state.data.events[0]?.service === 'manual-warning-service' && !state.loading")
            navigate(page, 'overview')
            expect(page.locator('#triage-signal-total')).to_have_text('3')
            signal_action(page.locator('.triage-signal-card').first, 'Investigate').click()
            expect(page.locator('#investigation')).to_be_visible()
            manual = page.evaluate('caseFor()')
            assert manual and manual['datasetId'] == 'upload'
            assert not manual.get('detection')
            assert manual['candidates']
            assert page.evaluate('caseFor().candidates.every(id => eventById(id)?.severity === "WARN")')
            navigate(page, 'overview')
            signal_action(page.locator('.triage-signal-card').first, 'Investigate').click()
            wait_js(page, f'caseFor()?.id === {json.dumps(manual["id"])} && state.view === "investigation"')
            assert page.evaluate("cases.filter(item => item.datasetId === 'upload').length") == 1
            checks.append('Warning-only signals open and reuse an explicit manual case without inventing a detected incident')

            select_source(page, 'openstack')
            navigate(page, 'overview')
            if not page.evaluate('state.data.raw_available'):
                expected_aggregate = page.evaluate("Object.entries(state.data.report.severity_counts).filter(([level])=>['WARN','WARNING','ERROR','CRITICAL','FATAL'].includes(level)).reduce((total,[,count])=>total+count,0)")
                expect(page.locator('#triage-signal-total')).to_have_text(str(expected_aggregate))
                assert page.locator('#signal-summary .signal-row-actions').count() == 0
                expect(page.locator('#signal-install-raw')).to_be_visible()
                checks.append('Archived OpenStack signals retain aggregate counts without enabling unavailable raw-event actions')

            select_source(page, 'linux-excerpt')
            page.reload(wait_until='domcontentloaded')
            wait_js(page, "state.data?.dataset_id === 'linux-excerpt' && !state.loading")
            assert page.evaluate("cases.filter(item => item.datasetId === 'signal-showcase').length") == 6
            expect(page.locator('#triage-signal-total')).to_have_text('0')
            checks.append('The chosen bundled source survives reload and saved cases survive source changes')
            page.locator('#overview-showcase').click()
            wait_js(page, "state.data.dataset_id === 'signal-showcase' && !state.loading")
            navigate(page, 'incidents')
            page.locator('#incident-register').get_by_role('button', name='Open investigation', exact=True).first.click()
            expect(page.locator('#investigation')).to_be_visible()

            for width, height in ((1440, 1000), (820, 1180), (390, 844), (320, 740)):
                page.set_viewport_size({'width': width, 'height': height})
                for view in ('overview', 'incidents', 'evidence', 'investigation'):
                    page.evaluate('(view) => showView(view)', view)
                    page.evaluate('window.scrollTo(0,0)')
                    page.wait_for_timeout(150)
                    size = page.evaluate('({width:innerWidth, scroll:document.documentElement.scrollWidth, height:document.documentElement.scrollHeight})')
                    assert size['scroll'] <= size['width'] + 1, (view, width, size)
                    dimensions.append({'view': view, **size})
                    if width != 320:
                        capture(page, f'{view}-{width}.png')
                    if view == 'overview' and width != 320:
                        capture(page, f'signals-{width}.png', '#triage-panel')
                        capture(page, f'activity-{width}.png', '#timeline')
            checks.append('Overview, incidents, topology and investigation fit320/390/820/1440px without page-level horizontal overflow')

            assert not errors, errors
            assert not asset_failures, asset_failures
            assert not provider_calls, provider_calls
            assert any(call['path'] == '/api/workspace/investigate' and call['mode'] == 'preview' for call in calls)
            checks.append('No uncaught JavaScript errors, failed assets or model-provider calls were observed')
            result = {'checks_passed': len(checks), 'checks': checks, 'dimensions': dimensions,
                      'uncaught_errors': errors, 'asset_failures': asset_failures,
                      'provider_calls': len(provider_calls), 'transport': 'real localhost HTTP',
                      'api_requests': len(calls)}
            (args.output / 'results.json').write_text(json.dumps(result, indent=2) + '\n')
            print(json.dumps(result, indent=2))
            browser.close()
    finally:
        if server:
            server.should_exit = True


if __name__ == '__main__':
    main()
