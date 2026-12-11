"""Focused regression checks after Tracework's catalog/import/accessibility fixes.

Only target HTTP responses are stubbed. Remaining requests use the actual local
FastAPI routes. Requires dashboard dependencies, Playwright and Chromium.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from threading import Thread
import time
from playwright.sync_api import sync_playwright, expect
from scripts.verify_tracework_ui import wait_js


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',type=Path,default=Path.cwd())
    parser.add_argument('--browser',help='Optional Chromium executable path')
    parser.add_argument('--browser-args-json',type=Path)
    parser.add_argument('--output',type=Path,default=Path('outputs/ui-verification-edge'))
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str(args.project.resolve()))
    import uvicorn
    from app.web_api import app
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=8011,log_level='error'))
    Thread(target=server.run,daemon=True).start()
    for _ in range(100):
        if server.started:break
        time.sleep(.05)
    assert server.started
    errors=[]
    checks=[]
    with sync_playwright() as p:
        launch={'headless':True,'args':json.loads(args.browser_args_json.read_text()) if args.browser_args_json else []}
        if args.browser: launch['executable_path']=args.browser
        browser=p.chromium.launch(**launch)
        page=browser.new_page(viewport={'width':1440,'height':1000},device_scale_factor=1)
        page.on('pageerror',lambda error: errors.append(str(error)))
        page.set_default_timeout(15000)
        page.goto('http://127.0.0.1:8011/',wait_until='domcontentloaded')
        wait_js(page,"typeof state !== 'undefined' && state.data && !state.loading")
        page.select_option('#dataset','presentation-demo')
        wait_js(page,"state.data.dataset_id === 'presentation-demo' && !state.loading")
        assert page.evaluate('state.data.events.length')==122
        page.locator('#quick-search').click()
        page.fill('#search','timeout')
        before=page.evaluate("({hash:state.data.report.sha256,events:state.data.events.length,query:document.getElementById('search').value})")
        page.evaluate('''() => {
          window.__edgeOriginalFetch=window.fetch;
          window.__edgeMode=null;
          window.fetch=async(url, options={})=>{
            if(window.__edgeMode==='retained' && String(url)==='/api/datasets') {
              const response=await window.__edgeOriginalFetch(url,options);
              const catalog=await response.json();
              return {ok:true,status:200,json:async()=>catalog.filter(row=>row.id!=='presentation-demo')};
            }
            if(window.__edgeMode==='retained' && String(url)==='/api/datasets/presentation-demo') {
              return {ok:false,status:422,json:async()=>({detail:{code:'missing_artifact',
                message:'The presentation log is no longer installed.',
                recovery:'Restore the bundled presentation file and retry.',dataset_id:'presentation-demo'}})};
            }
            if(window.__edgeMode==='hold' && String(url)==='/api/datasets/demo') {
              window.__edgeHeldEntered=true;
              return new Promise(resolve=>{window.__edgeRelease=async()=>{
                const response=await window.__edgeOriginalFetch(url,options);
                resolve(response);window.__edgeReleased=true;
              };});
            }
            if(window.__edgeMode==='offline' && String(url)==='/api/health') {
              throw new TypeError('Failed to fetch');
            }
            return window.__edgeOriginalFetch(url,options);
          };
        }''')
        # Catalog omits the currently rendered source; refreshing that source fails.
        page.evaluate("window.__edgeMode='retained'")
        page.locator('#refresh-nav').click()
        expect(page.locator('#error')).to_be_visible()
        wait_js(page,'!state.loading')
        assert page.locator('#dataset').input_value()=='presentation-demo'
        expect(page.locator('#dataset option:checked')).to_contain_text('retained in this session')
        assert page.evaluate('state.data.report.sha256')==before['hash']
        assert page.evaluate('state.data.events.length')==before['events']
        assert page.locator('#search').input_value()==before['query']
        expect(page.locator('#error')).to_contain_text('Still showing Presentation incidents')
        expect(page.locator('#connection')).to_contain_text('Server online')
        checks.append('Catalog removal + failed refresh retains source option, snapshot and filters')
        page.screenshot(path=args.output/'retained-source-desktop.png',full_page=True)

        # Header accessible name follows live online/offline health state.
        expect(page.locator('#connection')).to_have_attribute('aria-label','Server online. Click to check the local server again.')
        page.evaluate("window.__edgeMode='offline'")
        page.locator('#connection').click()
        expect(page.locator('#connection')).to_contain_text('Server offline')
        expect(page.locator('#connection')).to_have_attribute('aria-label','Server offline. Click to check the local server again.')
        page.evaluate('window.__edgeMode=null')
        page.locator('#connection').click()
        expect(page.locator('#connection')).to_contain_text('Server online')
        expect(page.locator('#connection')).to_have_attribute('aria-label','Server online. Click to check the local server again.')
        checks.append('Connection accessible name matches offline and restored online status')

        # Hold an older dataset request, finish an upload, then release stale data.
        page.evaluate("window.__edgeMode='hold'")
        page.select_option('#dataset','demo')
        wait_js(page,'window.__edgeHeldEntered === true')
        assert page.evaluate('state.loading') is True
        expect(page.locator('#dataset')).to_have_attribute('aria-busy','true')
        page.locator('#upload-top').click()
        page.locator('#file').set_input_files(str(args.project/'data/synthetic_review1_incident.log'))
        page.select_option('#parser','project')
        page.get_by_role('button',name='Analyze file',exact=True).click()
        wait_js(page,"state.data.dataset_id === 'upload' && !state.loading")
        assert page.locator('#dataset').get_attribute('aria-busy') is None
        expect(page.locator('#dataset')).to_be_enabled()
        expect(page.locator('#export')).to_be_enabled()
        assert page.locator('#dataset').input_value()=='upload'
        imported_hash=page.evaluate('state.data.report.sha256')
        page.evaluate('window.__edgeRelease()')
        wait_js(page,'window.__edgeReleased === true')
        page.wait_for_timeout(100)
        assert page.evaluate('state.data.dataset_id')=='upload'
        assert page.evaluate('state.data.report.sha256')==imported_hash
        assert page.evaluate('state.loading') is False
        assert page.locator('#dataset').get_attribute('aria-busy') is None
        assert page.locator('#dataset').input_value()=='upload'
        expect(page.locator('#error')).to_be_hidden()
        checks.append('Successful upload supersedes pending dataset request and clears busy state; late response cannot overwrite upload')

        # Restore normal fetch and capture the small icon-only visual change.
        page.evaluate('window.__edgeMode=null')
        page.locator('#refresh-nav').click()
        wait_js(page,"state.catalog.some(row=>row.id==='presentation-demo') && !state.loading")
        page.select_option('#dataset','presentation-demo')
        wait_js(page,"state.data.dataset_id==='presentation-demo' && !state.loading")
        page.locator('[data-view="overview"]').click()
        assert page.locator('#metrics .metric-icon svg').count()==4
        assert page.locator('#metrics .metric-icon[aria-hidden="true"] svg').count()==4
        page.wait_for_timeout(4100)
        page.screenshot(path=args.output/'overview-desktop.png',full_page=True)
        page.set_viewport_size({'width':1440,'height':900})
        page.screenshot(path=args.output/'overview-desktop-900.png',full_page=False)
        page.set_viewport_size({'width':1440,'height':1000})
        page.locator('[data-view="incidents"]').click()
        page.get_by_role('button',name='Detect incidents',exact=True).click()
        wait_js(page,'cases.length===3')
        assert page.locator('#incident-content .metric-icon svg').count()==4
        page.wait_for_timeout(4100)
        page.screenshot(path=args.output/'incidents-desktop.png',full_page=True)
        page.set_viewport_size({'width':1440,'height':900})
        page.screenshot(path=args.output/'incidents-desktop-900.png',full_page=False)
        page.set_viewport_size({'width':390,'height':844})
        page.screenshot(path=args.output/'incidents-mobile.png',full_page=True)
        page.evaluate("showView('overview')")
        page.screenshot(path=args.output/'overview-mobile.png',full_page=True)
        page.set_viewport_size({'width':820,'height':1180})
        page.screenshot(path=args.output/'overview-tablet.png',full_page=True)
        assert not errors,errors
        checks.append('SVG metric icons render on overview and incidents; final desktop/mobile/tablet captures refreshed without JS errors')
        result={'checks_passed':len(checks),'checks':checks,'uncaught_errors':errors,'transport':'Real localhost HTTP with scoped test faults','provider_calls':0}
        (args.output/'edge-results.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result,indent=2))
        browser.close()
    server.should_exit=True

if __name__=='__main__':main()
