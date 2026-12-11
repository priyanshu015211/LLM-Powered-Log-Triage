"""Optional browser regression checks for the real Tracework frontend and API.

Requires Playwright + a Chromium installation and dashboard Python dependencies.
No external model calls are made. Default transport connects directly to a local
Uvicorn server; --in-process bridges browser fetches to FastAPI's TestClient when
local browser networking is unavailable. The bridge uses real application routes.

Example:
  python -m scripts.verify_tracework_ui --serve --output outputs/ui-verification
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import time
from playwright.sync_api import sync_playwright, expect


def wait_js(page, expression, timeout=15):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if page.evaluate('() => ('+expression+')'):
            return
        page.wait_for_timeout(50)
    raise AssertionError('Timed out: '+expression)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path.cwd())
    parser.add_argument('--base-url', default='http://127.0.0.1:8011')
    parser.add_argument('--in-process', action='store_true')
    parser.add_argument('--serve', action='store_true', help='Start a temporary local API in this test process')
    parser.add_argument('--browser', help='Optional Chromium executable path')
    parser.add_argument('--browser-args-json', help='Optional Chromium launch arguments JSON file')
    parser.add_argument('--output', type=Path, default=Path('outputs/ui-verification'))
    parser.add_argument('--skip-recovery', action='store_true', help='Baseline visual/workflow inspection only')
    args = parser.parse_args()
    args.project = args.project.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.project))
    from app.web_api import app
    if args.in_process:
        from fastapi.testclient import TestClient
        client = TestClient(app, raise_server_exceptions=False)
    checks, errors, requests = [], [], []
    server = None
    if args.serve:
        from threading import Thread
        from urllib.parse import urlparse
        import uvicorn
        address = urlparse(args.base_url)
        assert address.hostname in ('127.0.0.1', 'localhost')
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=address.port or 80, log_level='error'))
        Thread(target=server.run, daemon=True).start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started, 'Local API did not start'

    def forward(url, method, body, headers):
        requests.append((method, url))
        response = client.request(method, url, content=bytes(body) if body is not None else None, headers=headers)
        try:
            payload = response.json()
        except ValueError:
            payload = {'detail': response.text[:500]}
        return {'status': response.status_code, 'payload': payload}

    with sync_playwright() as p:
        browser_args = json.loads(Path(args.browser_args_json).read_text()) if args.browser_args_json else ['--no-sandbox']
        launch = {'headless': True, 'args': browser_args}
        if args.browser:
            launch['executable_path'] = args.browser
        browser = p.chromium.launch(**launch)
        context = browser.new_context(viewport={'width': 1440, 'height': 1000}, device_scale_factor=1)
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        if not args.in_process:
            from urllib.parse import urlparse
            page.on('request', lambda request: requests.append((request.method, urlparse(request.url).path)) if '/api/' in request.url else None)
        page.set_default_timeout(15000)
        if args.in_process:
            page.expose_function('testBackend', forward)
            html = (args.project/'app/web/index.html').read_text()
            styles = re.findall(r'<link[^>]*href="(/assets/[^\"]+\.css)(?:\?[^\"]*)?"[^>]*>', html)
            scripts = re.findall(r'<script[^>]*src="(/assets/[^\"]+\.js)(?:\?[^\"]*)?"[^>]*></script>', html)
            html = re.sub(r'<link[^>]*href="/assets/[^\"]+"[^>]*>', '', html)
            html = re.sub(r'<script[^>]*src="/assets/[^\"]+"[^>]*></script>', '', html)
            page.set_content(html)
            for source in styles:
                page.add_style_tag(path=args.project/'app/web'/Path(source).name)
            page.evaluate('''() => {
              const memory = new Map();
              Object.defineProperty(window, 'localStorage', {value: {
                getItem: key => memory.get(key) ?? null,
                setItem: (key, value) => memory.set(key, String(value)),
                removeItem: key => memory.delete(key),
                clear: () => memory.clear()
              }});
              window.fetch = async (url, options={}) => {
                const body = options.body == null ? null : [...new Uint8Array(
                  typeof options.body === 'string' ? new TextEncoder().encode(options.body).buffer : await options.body.arrayBuffer())];
                const result = await window.testBackend(String(url), options.method || 'GET', body, options.headers || {});
                return {ok: result.status >= 200 && result.status < 300, status: result.status,
                  json: async () => result.payload};
              };
            }''')
            for source in scripts:
                page.add_script_tag(path=args.project/'app/web'/Path(source).name)
        else:
            page.goto(args.base_url, wait_until='domcontentloaded')
        wait_js(page, "typeof state !== 'undefined' && state.data && !state.loading")
        page.select_option('#dataset', 'openstack')
        wait_js(page, "state.data.dataset_id === 'openstack' && !state.loading")
        assert page.evaluate('state.data.dataset_id') == 'openstack'
        checks.append('Initial archived report loads without a model call')

        page.select_option('#dataset', 'presentation-demo')
        wait_js(page, "state.data?.dataset_id === 'presentation-demo' && !state.loading")
        assert page.evaluate('state.data.events.length') == 122
        assert 'synthetic' in page.locator('#notice').inner_text().lower()
        assert page.locator('#error').is_hidden()
        checks.append('Presentation data: 122 actual parsed events; visible synthetic provenance')
        page.screenshot(path=args.output/'overview-desktop.png', full_page=True)
        page.set_viewport_size({'width':1440,'height':900})
        page.screenshot(path=args.output/'overview-desktop-900.png', full_page=False)
        assert page.locator('#refresh-nav').bounding_box()['y']+page.locator('#refresh-nav').bounding_box()['height'] <= 900
        page.set_viewport_size({'width':1440,'height':1000})

        page.locator('#quick-search').click()
        page.fill('#search', 'database')
        assert page.locator('#log-table tr[data-event]').count() > 0
        assert '122' in page.locator('#result-count').inner_text()
        page.locator('#log-table tr[data-event]').first.click()
        expect(page.locator('#event-dialog')).to_be_visible()
        assert 'database' in page.locator('#event-detail').inner_text().lower()
        page.locator('[data-close="event-dialog"]').last.click()
        checks.append('Live log filtering and event detail dialog')

        page.locator('[data-view="incidents"]').click()
        page.get_by_role('button', name='Detect incidents', exact=True).click()
        wait_js(page, 'cases.length === 3')
        page.get_by_role('button', name='Detect incidents', exact=True).click()
        expect(page.locator('#toast')).to_contain_text('already saved')
        assert page.evaluate('cases.length') == 3
        assert sorted(page.evaluate('cases.map(c => c.detection.signal_count)')) == [6, 7, 7]
        checks.append('Incident detection: three candidates; second scan does not duplicate them')
        page.screenshot(path=args.output/'incidents-desktop.png', full_page=True)
        page.set_viewport_size({'width':1440,'height':900})
        page.screenshot(path=args.output/'incidents-desktop-900.png', full_page=False)
        page.set_viewport_size({'width':1440,'height':1000})

        page.get_by_role('button', name='Open investigation', exact=True).first.click()
        expect(page.locator('#investigation')).to_be_visible()
        assert page.locator('.timeline-event:visible').count() > 0
        page.get_by_role('button', name='View root cause analysis', exact=True).click()
        page.get_by_role('button', name='Build evidence package', exact=True).click()
        expect(page.locator('#rca-content')).to_contain_text('Evidence package built locally.')
        assert page.evaluate('results[active].mode') == 'preview'
        assert page.evaluate('results[active].package.candidates.length') > 0
        checks.append('Detected case opens, timeline renders, local evidence package is built')

        page.locator('[data-view="evidence"]').click()
        expect(page.locator('#topology-canvas svg')).to_be_visible()
        page.locator('#topology-canvas g[role="button"]').first.click()
        expect(page.get_by_role('button', name='Open service logs', exact=True)).to_be_enabled()
        page.get_by_role('button', name='Open service logs', exact=True).click()
        assert page.locator('#service-filter').input_value()
        checks.append('Interactive service topology drills down into filtered logs')

        if not args.skip_recovery:
            page.evaluate('''() => {
                window.__testOriginalFetch = window.fetch;
                window.__testFailure = null;
                window.fetch = async (url, options={}) => {
                    const fault=window.__testFailure;
                    if(fault && String(url) === fault.path) {
                        if(fault.network) throw new TypeError('Failed to fetch');
                        return {ok:false,status:422,json:async()=>({detail:{code:'dataset_missing',
                            dataset_id:'demo',message:'The practice log fixture is missing.',
                            recovery:'Restore the bundled practice fixture, then retry.'}})};
                    }
                    return window.__testOriginalFetch(url,options);
                };
            }''')
            # Keep both data identity and the current search/filter on failed selection.
            page.fill('#search', 'timeout')
            prior = page.evaluate('({dataset:state.data.dataset_id,hash:state.data.report.sha256,query:document.getElementById("search").value,service:document.getElementById("service-filter").value})')
            page.evaluate("window.__testFailure={path:'/api/datasets/demo'}")
            page.select_option('#dataset', 'demo')
            expect(page.locator('#error')).to_be_visible()
            expect(page.locator('#connection')).to_contain_text('Server online')
            assert 'Still showing' in page.locator('#error').inner_text()
            assert page.evaluate('state.data.dataset_id') == prior['dataset']
            assert page.locator('#search').input_value() == prior['query']
            assert page.locator('#service-filter').input_value() == prior['service']
            assert 'Restore the bundled' in page.locator('#error').inner_text()
            page.screenshot(path=args.output/'dataset-error-desktop.png', full_page=True)
            page.evaluate('window.__testFailure=null')
            page.locator('#error').get_by_role('button', name='Retry', exact=True).click()
            wait_js(page, "state.data.dataset_id === 'demo' && !state.loading")
            expect(page.locator('#error')).to_be_hidden()
            checks.append('HTTP422 preserves previous data and filters; server stays online; Retry recovers')

            page.evaluate("window.__testFailure={path:'/api/datasets/presentation-demo',network:true}")
            page.select_option('#dataset', 'presentation-demo')
            expect(page.locator('#error')).to_be_visible()
            expect(page.locator('#connection')).to_contain_text('Server offline')
            assert page.evaluate('state.data.dataset_id') == 'demo'
            page.evaluate('window.__testFailure=null')
            page.locator('#error').get_by_role('button', name='Retry', exact=True).click()
            wait_js(page, "state.data.dataset_id === 'presentation-demo' && !state.loading")
            expect(page.locator('#connection')).to_contain_text('Server online')
            checks.append('Network failure is offline; Retry restores the selected source')

        # Test document overflow independently of intentional scrolling log tables.
        page.evaluate("showView('overview')")
        for width,height in [(1440,1000),(1440,900),(1024,768),(820,1180),(768,1024),(320,740),(390,844)]:
            page.set_viewport_size({'width':width,'height':height})
            page.evaluate('window.scrollTo(0,0)')
            page.wait_for_timeout(150)
            sizing=page.evaluate('({inner:innerWidth,scroll:document.documentElement.scrollWidth})')
            assert sizing['scroll'] <= sizing['inner']+1, (width,sizing)
            if width == 820:
                page.screenshot(path=args.output/'overview-tablet.png', full_page=True)
        page.screenshot(path=args.output/'overview-mobile.png', full_page=True)
        page.evaluate("showView('incidents')")
        page.screenshot(path=args.output/'incidents-mobile.png', full_page=True)
        sizing=page.evaluate('({inner:innerWidth,scroll:document.documentElement.scrollWidth})')
        assert sizing['scroll'] <= sizing['inner']+1, sizing
        page.set_viewport_size({'width':320,'height':740})
        sizing=page.evaluate('({inner:innerWidth,scroll:document.documentElement.scrollWidth})')
        assert sizing['scroll'] <= sizing['inner']+1, sizing
        checks.append('Overview fits 320/390/768/820/1024/1440px; incidents fit320/390px; nav fits desktop900px')
        assert not errors, errors
        checks.append('No uncaught JavaScript exceptions')
        assert ('POST','/api/workspace/investigate') in requests
        assert not any(url == '/api/workspace/ask' for _,url in requests)
        assert all(not (url.startswith('/api/workspace/ask')) for _, url in requests)
        result={'checks_passed':len(checks),'checks':checks,'transport':'TestClient bridge' if args.in_process else 'localhost HTTP','uncaught_errors':errors,'api_requests':len(requests),'screenshots':[p.name for p in args.output.glob('*.png')]}
        (args.output/'results.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result,indent=2))
        browser.close()
        if server:
            server.should_exit = True


if __name__ == '__main__':
    main()
