'use strict';
const $ = id => document.getElementById(id);
const num = n => n == null || !Number.isFinite(Number(n)) ? '—' : Number(n).toLocaleString('en-US');
const percent = n => Number.isFinite(n) ? `${(n * 100).toFixed(1)}%` : '—';
const value = x => x == null || x === '' ? '—' : String(x);
const level = x => x && x !== 'null' ? String(x) : 'UNKNOWN';
const colors = {INFO:'#4d75de',WARN:'#e6a140',ERROR:'#d65c69',CRITICAL:'#a73f68',FATAL:'#7b3061',DEBUG:'#7a91bb',TRACE:'#6b9fa8',UNKNOWN:'#a8b6c9'};
const severe = new Set(['WARN','ERROR','CRITICAL','FATAL']);
const state = {data:null,catalog:[],view:'overview',page:0,pageSize:15,request:0,selectedEvent:null,upload:null,evaluation:null,loading:false};
const views = {overview:['Overview','Triage overview','Explore historical system logs and evidence-backed diagnostic signals.'],logs:['Log explorer','Log explorer','Inspect individual records, search messages and trace request identifiers.'],evidence:['Evidence & graph','Evidence & graph','Review candidate relationships, data quality and observed failure signals.'],evaluation:['Evaluation','Research evaluation','Inspect existing experiment results and their integrity checks.']};
function el(tag,cls,content){const node=document.createElement(tag);if(cls)node.className=cls;if(content!=null)node.textContent=String(content);return node;}
function clear(node){node.replaceChildren();return node;}
function append(node,...children){node.append(...children);return node;}
function button(text,fn,cls='button secondary small'){const b=el('button',cls,text);b.type='button';b.addEventListener('click',fn);return b;}
function empty(node,title,desc,action){clear(node);const box=el('div','empty');append(box,el('strong','',title),el('span','',desc));if(action)box.append(action);node.append(box);}
function kv(node,label,content,cls=''){node.append(append(el('div','kv'),el('span','',label),el('b',cls,value(content))));}
function metric(node, title, n, note, icon, cls = '') {
  const paths = {
    '≡': 'M5 5h14 M5 12h14 M5 19h14',
    '!': 'M12 3L22 20H2L12 3Z M12 9v4 M12 17h.01',
    '◇': 'M9 2h6v6H9z M2 16h6v6H2z M16 16h6v6h-6z M12 8v4 M5 16v-4h14v4',
    '⌘': 'M5 4v9a5 5 0 0 0 5 5h9 M14 13l5 5-5 5 M2 4h6',
    '◫': 'M5 5h14v16H5z M9 5V2h6v3 M9 11h6 M9 15h4',
    '↔': 'M3 7h18 M7 3L3 7l4 4 M21 17H3 M17 13l4 4-4 4',
    '✓': 'M4 12l5 5L20 6',
    '◉': 'M4 20V4 M4 20h16 M8 16v-5 M13 16V7 M18 16V3'
  };
  const mark = el('span', `metric-icon ${cls}`);
  mark.setAttribute('aria-hidden', 'true');
  const drawing = svg('svg', {viewBox: '0 0 24 24', width: 18, height: 18, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.5, 'stroke-linecap': 'round', 'stroke-linejoin': 'round'});
  drawing.append(svg('path', {d: paths[icon] || paths['◫']}));
  mark.append(drawing);
  node.append(append(el('div', 'metric'), append(el('div', 'metric-top'), el('span', '', title), mark), el('div', 'metric-value', n), el('div', 'metric-note', note)));
}
function toast(message){const t=$('toast');t.textContent=message;t.hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>{t.hidden=true;},4000);}
class ApiError extends Error {
  constructor(message, detail = {}) {
    super(message);
    this.name = 'ApiError';
    Object.assign(this, detail);
  }
}

function error(problem, options = {}) {
  const box = clear($('error'));
  box.hidden = !problem;
  if (!problem) return;
  const words = el('div', 'notice-copy');
  append(words, el('strong', '', options.title || 'Request could not be completed'),
    el('p', '', typeof problem === 'string' ? problem : problem.message));
  if (problem.recovery) words.append(el('p', 'recovery-text', problem.recovery));
  if (options.previous) words.append(el('p', 'retained-data', `Still showing ${options.previous}. Your current data and filters are unchanged.`));
  if (problem.code) {
    const details = el('details', 'error-details');
    append(details, el('summary', '', 'Technical details'),
      el('code', '', [problem.code, problem.status ? `HTTP ${problem.status}` : null, problem.artifact].filter(Boolean).join(' · ')));
    words.append(details);
  }
  const actions = el('div', 'notice-actions');
  for (const action of options.actions || []) actions.append(action);
  const dismiss = button('×', () => error(''), 'icon-button notice-dismiss');
  dismiss.setAttribute('aria-label', 'Dismiss error message');
  box.append(words, actions, dismiss);
}

function connection(ok, loading = false) {
  const node = $('connection');
  node.className = `pill ${loading ? 'neutral' : ok ? 'online' : 'offline'}`;
  const label = loading ? 'Checking server' : ok ? 'Server online' : 'Server offline';
  node.replaceChildren(el('i'), document.createTextNode(label));
  node.setAttribute('aria-label', `${label}. Click to check the local server again.`);
  node.title = loading ? 'Checking the local Tracework server.' : ok
    ? 'Local server responded. This does not test Gemini or another model provider. Click to check again.'
    : 'The local server could not be reached. Click to check again.';
}

async function api(path, options = {}) {
  let res;
  try {
    res = await fetch(path, options);
  } catch (cause) {
    connection(false);
    throw new ApiError(cause.name === 'AbortError' ? 'The local server did not respond in time.' : 'Cannot reach the local Tracework server.', {
      status: 0, code: 'server_unreachable',
      recovery: 'Check that the uvicorn terminal is running on this address, then retry.'
    });
  }
  // An HTTP validation/provider error is still a response from the local server.
  connection(true);
  let payload;
  try { payload = await res.json(); }
  catch { throw new ApiError(`The server returned an unreadable response (HTTP ${res.status}).`, {status: res.status, code: 'invalid_response', recovery: 'Restart the server with the updated files, then retry.'}); }
  if (!res.ok) {
    const detail = payload.detail;
    const structured = detail && typeof detail === 'object' && !Array.isArray(detail) ? detail : {};
    const message = typeof detail === 'string' ? detail : structured.message || `Request failed (HTTP ${res.status}).`;
    throw new ApiError(message, {...structured, status: res.status, code: structured.code || `http_${res.status}`});
  }
  return payload;
}

async function checkConnection() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  const node = $('connection');
  node.disabled = true;
  try { await api('/api/health', {signal: controller.signal}); }
  catch (problem) { if (problem.status) connection(true); }
  finally { clearTimeout(timeout); node.disabled = false; }
}
function showView(view){if(!views[view])return;state.view=view;for(const v of Object.keys(views))$(v).hidden=v!==view;document.querySelectorAll('[data-view]').forEach(b=>{b.classList.toggle('active',b.dataset.view===view);b.setAttribute('aria-current',b.dataset.view===view?'page':'false');});const [crumb,title,subtitle]=views[view];$('crumb').textContent=crumb;$('page-title').textContent=title;$('page-subtitle').textContent=subtitle;if(view==='evaluation')loadEvaluation();if(typeof workspaceView==='function')workspaceView(view);}
function fillCatalog(selected) {
  const select = clear($('dataset'));
  const names = {saved_report: 'archived report', verified_raw: 'verified', hash_mismatch: 'checksum issue', excerpt: 'excerpt', synthetic: '', prepared: 'prepared window'};
  if (!selected) {
    const placeholder = el('option', '', 'Choose a data source');
    placeholder.value = ''; placeholder.disabled = true; select.append(placeholder);
  }
  for (const d of state.catalog) {
    const qualifier = names[d.state] ?? d.state;
    const option = el('option', '', `${d.label}${qualifier ? ' · ' + qualifier : ''}`);
    option.value = d.id; select.append(option);
  }
  if (state.upload) {
    const option = el('option', '', `Imported · ${state.upload.name}`);
    option.value = 'upload'; select.append(option);
  }
  // A refresh may remove a missing prepared dataset from the catalog. Its last
  // loaded snapshot is still usable and must remain visibly selected.
  if (selected && !Array.from(select.options).some(option => option.value === selected)) {
    const option = el('option', '', `${state.data?.name || selected} · retained in this session`);
    option.value = selected; select.append(option);
  }
  select.value = selected || '';
  select.disabled = false;
}
async function fetchCatalog(){state.catalog=await api('/api/datasets');}
async function selectDataset(id, refresh = false) {
  const ticket = ++state.request;
  state.loading = true;
  error('');
  $('export').disabled = true;
  $('dataset').disabled = true;
  $('dataset').setAttribute('aria-busy', 'true');
  const old = state.data;
  const target = state.catalog.find(d => d.id === id)?.label || id;
  try {
    if (refresh) await fetchCatalog();
    const data = id === 'upload' ? state.upload : await api(`/api/datasets/${encodeURIComponent(id)}`);
    if (ticket !== state.request) return false;
    if (!data?.report?.ingest || !Array.isArray(data.events)) throw new ApiError('The dataset response does not contain a usable log report.', {code: 'invalid_dataset_response'});
    state.data = data;
    fillCatalog(id);
    render();
    // Remember only bundled sources. Imported raw data remains session-local.
    if (id !== 'upload' && state.catalog.some(source => source.id === id)) {
      try { localStorage.setItem('tracework-source-v1', id); } catch {}
    }
    return true;
  } catch (problem) {
    if (ticket !== state.request) return false;
    // Do not rerender the old report: that would silently clear its log filters.
    state.data = old;
    fillCatalog(old?.dataset_id);
    const actions = [button('Retry', () => selectDataset(id, true), 'button secondary small')];
    if (id !== 'presentation-demo') actions.push(button('Use presentation data', () => selectDataset('presentation-demo'), 'button secondary small'));
    error(problem, {title: `Couldn’t open ${target}`, previous: old?.name, actions});
    return false;
  } finally {
    if (ticket === state.request) {
      state.loading = false;
      $('export').disabled = !state.data;
      $('dataset').disabled = false;
      $('dataset').removeAttribute('aria-busy');
    }
  }
}
function notice(data) {
  const box = clear($('notice'));
  box.hidden = false;
  box.className = 'notice source-notice';
  const words = el('div', 'notice-copy');
  const actions = el('div', 'notice-actions');
  let title, description, detail;
  if (data.state === 'saved_report' || data.state === 'hash_mismatch') {
    box.classList.add('warning');
    title = data.state === 'hash_mismatch' ? 'Checksum mismatch · archived report' : 'Archived public log report';
    description = `${num(data.report.ingest.total_lines)} source lines summarized. Install raw logs to explore individual events.`;
    detail = 'These are saved historical LogHub results. The local raw sample is absent or does not match its pinned checksum; these aggregate metrics have not been freshly verified against raw logs.';
    actions.append(button('Install verified sample', () => downloadSample(data.dataset_id), 'button secondary small'),
      button('Try presentation data', () => selectDataset('presentation-demo'), 'button text-button small'),
      button('View excerpt', () => selectDataset(`${data.dataset_id}-excerpt`), 'button text-button small'));
  } else if (data.state === 'excerpt') {
    title = 'Public log excerpt';
    description = `${num(data.report.ingest.total_lines)} genuine source lines · a small excerpt, not the full dataset.`;
    detail = 'The excerpt has no full-dataset checksum or verified root-cause labels. Select the full sample to access its archived report or install its verified raw file.';
    actions.append(button('Full sample', () => selectDataset(data.dataset_id.replace('-excerpt', ''))));
  } else if (data.state === 'verified_raw') {
    title = 'Verified historical logs';
    description = 'Pinned SHA-256 matched. Metrics are calculated from the local raw sample.';
    detail = 'Historical public telemetry, not a live feed. File integrity does not establish verified root-cause labels.';
  } else if (data.state === 'synthetic') {
    box.classList.add('synthetic');
    title = 'Synthetic demonstration data';
    description = 'For workflow practice. Not real company incidents or benchmark evidence.';
    detail = data.dataset_id === 'signal-showcase'
      ? `This signal showcase contains ${num(data.report.ingest.events)} fictional log events with explicit warning and error levels. Six designed scenarios support triage practice. The offline answer key is excluded from detection and investigation.`
      : data.dataset_id === 'incident-lab'
      ? `This lab contains ${num(data.report.ingest.events)} simulated log events across 12 designed scenarios. Service links are inferred from request order; candidate propagation paths are hypotheses, not causal proof. Its answer key is kept outside the investigation pipeline.`
      : data.dataset_id === 'presentation-demo'
        ? 'This bundled 122-line scenario contains simulated incidents for your presentation. Detection creates heuristic candidates; it does not confirm a root cause. Ground-truth notes are kept outside the investigation pipeline.'
        : 'This small 10-line fixture is designed for trying the workflow. Choose Incident lab in the data selector for a larger synthetic demonstration.';
  } else if (data.state === 'prepared') {
    title = 'Prepared RCAEval window';
    description = 'Controlled benchmark telemetry · ground-truth labels excluded from investigation.';
    detail = 'Prepared file hashes match the local adapter manifest. Local provenance has not been independently verified; controlled fault injection is distinct from a production outage.';
  } else {
    title = 'Imported log file';
    description = 'Analyzed locally. Importing does not contact a model provider.';
    detail = 'User-provided provenance has not been independently verified. Redacted records are held in this browser and bounded server memory for the current session.';
  }
  append(words, el('strong', '', title), el('p', '', description));
  const details = el('details', 'source-details');
  append(details, el('summary', '', 'About this data'), el('p', '', detail));
  if (data.source) {
    const link = el('a', '', 'View original source ↗');
    link.href = data.source; link.target = '_blank'; link.rel = 'noreferrer';
    details.append(link);
  }
  words.append(details);
  const mark = el('span', 'source-mark', data.state === 'synthetic' ? 'S' : 'i');
  mark.setAttribute('aria-hidden', 'true');
  box.append(mark, words);
  if (actions.childElementCount) box.append(actions);
}

async function downloadSample(kind) {
  const buttonNode = $('notice').querySelector('button');
  if (buttonNode) { buttonNode.disabled = true; buttonNode.textContent = 'Downloading…'; }
  error('');
  try {
    const response = await api(`/api/datasets/${encodeURIComponent(kind)}/download`, {method: 'POST'});
    if (await selectDataset(kind, true)) toast(response.message);
  } catch (problem) {
    error(problem, {title: 'The sample could not be installed', actions: [button('Retry download', () => downloadSample(kind))]});
  } finally {
    if (buttonNode?.isConnected) { buttonNode.disabled = false; buttonNode.textContent = 'Install verified sample'; }
  }
}
function render(){const d=state.data,r=d.report,i=r.ingest,q=r.data_quality||{},c=r.counts||{};notice(d);$('export').disabled=false;$('log-count').textContent=d.raw_available?num(d.events.length):'—';const m=clear($('metrics'));const alerts=Object.entries(r.severity_counts||{}).filter(([s])=>severe.has(s)).reduce((sum,[,v])=>sum+v,0);const unknown=r.severity_counts?.null||0;metric(m,'Parsed events',num(i.events),`${num(i.total_lines)} physical lines`,'≡');metric(m,'Warning / error signals',num(alerts),unknown?`${num(unknown)} events without severity`:'Explicit WARN and higher','!','amber');metric(m,'Observed services',num(q.services?.length),'Distinct service names','◇','teal');metric(m,'Propagation paths',num(c.propagation_paths),c.propagation_paths===0?'No candidate path found':'Candidate paths, not proof','⌘','slate');renderSeverity(r);renderIngestion(r);renderTimeline(d);renderServices(d);renderSignals(r);resetFilters();renderFailures(d);renderEvidence(d);if(typeof workspaceRefresh==='function')workspaceRefresh();}
function renderSeverity(r){const node=clear($('severity-chart'));const entries=Object.entries(r.severity_counts||{}).map(([k,n])=>[level(k),n]).sort((a,b)=>b[1]-a[1]);const total=entries.reduce((a,[,n])=>a+n,0);if(!total){empty(node,'No parsed events','Severity distribution is unavailable.');return;}let position=0;const stops=[];for(const [s,n] of entries){const end=position+n/total*100;stops.push(`${colors[s]||colors.UNKNOWN} ${position}% ${end}%`);position=end;}const donut=el('div','donut');donut.style.background=`conic-gradient(${stops.join(',')})`;donut.setAttribute('role','img');donut.setAttribute('aria-label',entries.map(([s,n])=>`${s}: ${n}`).join(', '));donut.append(append(el('div','donut-inner'),el('strong','',num(total)),el('span','','total events')));const legend=el('div','legend');for(const [s,n] of entries){const swatch=el('span','swatch');swatch.style.background=colors[s]||colors.UNKNOWN;legend.append(append(el('div','legend-row'),swatch,el('span','',s==='UNKNOWN'?'Unknown':s),el('b','',num(n)),el('span','percentage',percent(n/total))));}append(node,donut,legend);}
function renderIngestion(r){const i=r.ingest,node=clear($('ingestion'));$('parser-tag').textContent=i.parser||'—';const valid=i.total_lines?(i.events+i.continuation_lines+i.blank_lines)/i.total_lines:NaN;node.append(append(el('div','ingest-title'),el('span','','Non-failed physical lines'),el('strong','',percent(valid))));const track=el('div','progress-track');track.setAttribute('aria-label',`Parsed ${i.events}, failed ${i.failures}, other ${(i.blank_lines||0)+(i.continuation_lines||0)}`);for(const [count,color] of [[i.events,'#139984'],[i.failures,'#d65c69'],[(i.blank_lines||0)+(i.continuation_lines||0),'#aeb9cc']]){const bar=el('span');bar.style.width=`${i.total_lines?count/i.total_lines*100:0}%`;bar.style.background=color;track.append(bar);}node.append(track);kv(node,'Parsed events',num(i.events));kv(node,'Failed lines',num(i.failures),i.failures?'warn-text':'');kv(node,'Blank / continuation lines',num((i.blank_lines||0)+(i.continuation_lines||0)));kv(node,'Line accounting',i.accounting_ok?'Passed':'Failed',i.accounting_ok?'ok-text':'warn-text');}
function svg(tag,attrs={}){const n=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));return n;}
function fmtTime(t){if(!t)return '—';return t.replace('T',' ').replace('+00:00','Z');}
function renderTimeline(d){const node=clear($('timeline'));const points=d.events.map(e=>({ms:Date.parse(e.timestamp_iso),alert:severe.has(e.severity)})).filter(e=>Number.isFinite(e.ms));$('timeline-caption').textContent=d.raw_available?'Parsed event counts by timestamp · UTC*':'Observed onset records from the saved report';if(!d.raw_available){const signals=Object.entries(d.report.service_onset_features||{}).sort((a,b)=>String(a[1].first_error_timestamp).localeCompare(String(b[1].first_error_timestamp)));if(signals.length){for(const [service,v] of signals)node.append(append(el('div','timeline-event archive-onset'),el('span','case-meta',fmtTime(v.first_error_timestamp)),el('strong','',service),el('p','',`${num(v.error_event_count)} recorded warning/error signals · first observed onset`)));node.append(el('p','fineprint','Full event-volume chart requires the verified raw sample.'));}else empty(node,'Raw sample required','The archive has no recorded onset. Install the raw sample for a time series.',button('Open public excerpt',()=>selectDataset(`${d.dataset_id}-excerpt`)));return;}if(!points.length){empty(node,'No usable timestamps','Parsed records without timestamps cannot appear on the timeline.');return;}let min=Math.min(...points.map(p=>p.ms)),max=Math.max(...points.map(p=>p.ms));const n=min===max?1:24;const buckets=Array.from({length:n},()=>({all:0,alert:0}));for(const p of points){const idx=n===1?0:Math.min(n-1,Math.floor((p.ms-min)/(max-min)*n));buckets[idx].all++;if(p.alert)buckets[idx].alert++;}const peak=Math.max(1,...buckets.map(b=>b.all));const graph=svg('svg',{viewBox:'0 0 560 170',class:'timeline-svg',role:'img','aria-label':`${points.length} timestamped events grouped into ${n} time bins`});const ticks=Math.min(4,peak);for(let j=0;j<=ticks;j++){const y=12+j*136/ticks;graph.append(svg('line',{x1:38,y1:y,x2:550,y2:y,stroke:'#e7edf4'}));const label=svg('text',{x:29,y:y+4,'font-size':10,'text-anchor':'end',fill:'#8491a3'});label.textContent=Math.round(peak*(1-j/ticks));graph.append(label);}const step=512/n;for(let j=0;j<n;j++){const b=buckets[j],w=Math.min(22,step*.68),x=38+j*step+(step-w)/2,h=b.all/peak*136,alert=b.alert/peak*136;const group=svg('g');const title=svg('title');title.textContent=`${new Date(min+(max-min)*j/n).toISOString()}: ${b.all} events, ${b.alert} signals`;group.append(title,svg('rect',{x,y:148-h,width:w,height:h,rx:2,fill:'#6b8ce6'}));if(alert)group.append(svg('rect',{x,y:148-alert,width:w,height:alert,rx:2,fill:'#e5a043'}));graph.append(group);}node.append(graph,append(el('div','chart-meta'),el('span','',new Date(min).toISOString().replace('T',' ').slice(0,19)),el('span','','Blue: other levels · Amber: WARN+'),el('span','',new Date(max).toISOString().replace('T',' ').slice(0,19))));}
function renderServices(d){const node=clear($('services'));if(!d.raw_available){$('services-caption').textContent='Service names from archived report';const chips=el('div','service-chip');for(const svc of d.report.data_quality.services||[])chips.append(el('span','',svc));if(!chips.children.length)empty(node,'No services recorded','The report does not contain service names.');else node.append(chips,el('p','fineprint','Per-service event counts require the raw sample.'));return;}$('services-caption').textContent='Service volume in parsed events';const count=new Map();for(const e of d.events)count.set(e.service||'Unknown',(count.get(e.service||'Unknown')||0)+1);const entries=[...count].sort((a,b)=>b[1]-a[1]);if(!entries.length){empty(node,'No services recorded','No parsed events are available.');return;}const max=entries[0][1];for(const [svc,n] of entries){const bar=el('i');bar.style.width=`${n/max*100}%`;node.append(append(el('div','service-row'),el('b','',svc),el('span','',num(n)),append(el('div','service-meter'),bar)));}}
function renderSignals(r){const node=clear($('signal-summary'));const signals=Object.entries(r.service_onset_features||{}).sort((a,b)=>(b[1].error_event_count||0)-(a[1].error_event_count||0));if(!signals.length){empty(node,'No explicit warning/error onset found','Unknown severity is not treated as INFO or as a failure. No root cause is asserted.');return;}for(const [svc,info] of signals){node.append(append(el('div','signal-card'),el('span','signal-icon','!'),append(el('div'),el('strong','',svc),el('p','',`First signal · ${fmtTime(info.first_error_timestamp)}`)),append(el('div','signal-count',num(info.error_event_count)),el('small','','signal events'))));}}
function optionList(id,values,label){const select=clear($(id));const all=el('option','',label);all.value='';select.append(all);for(const v of values){const o=el('option','',v);o.value=v;select.append(o);}}
function resetFilters(){const d=state.data;state.page=0;$('search').value='';$('sort').value='latest';for(const k of ['date-from','date-to','exclude'])if($(k))$(k).value='';if(typeof resetQueryBuilder==='function')resetQueryBuilder();optionList('severity-filter',[...new Set(d.events.map(e=>level(e.severity)))].sort(),'All severities');optionList('service-filter',[...new Set(d.events.map(e=>e.service||'Unknown'))].sort(),'All services');renderLogs();}
function renderLogs(){const d=state.data;if(!d)return;const controls=$('log-controls'),unavailable=$('log-unavailable');controls.hidden=!d.raw_available;$('advanced-filters').hidden=!d.raw_available;$('query-builder').hidden=!d.raw_available;$('log-table-wrap').hidden=!d.raw_available;$('pagination').hidden=!d.raw_available;unavailable.hidden=d.raw_available;if(!d.raw_available){clear(unavailable);append(unavailable,el('strong','','Individual records are not in the archived report.'),el('span','','Download the complete sample, select a genuine excerpt, or import your own logs.'),button('View excerpt',()=>selectDataset(`${d.dataset_id}-excerpt`)));$('result-count').textContent=`${num(d.report.ingest.events)} aggregate events`;return;}const query=$('search').value.trim().toLowerCase();const severity=$('severity-filter').value,service=$('service-filter').value;const matches=d.events.filter(e=>(typeof advancedMatch!=='function'||advancedMatch(e))&&(!severity||level(e.severity)===severity)&&(!service||(e.service||'Unknown')===service)&&(!query||[e.message,e.raw,e.event_id,e.service,e.timestamp_iso,JSON.stringify(e.attributes||{})].some(v=>String(v||'').toLowerCase().includes(query))));const sort=$('sort').value;if(sort!=='source'){matches.sort((a,b)=>{const x=Date.parse(a.timestamp_iso),y=Date.parse(b.timestamp_iso);if(!Number.isFinite(x))return Number.isFinite(y)?1:0;if(!Number.isFinite(y))return -1;return sort==='latest'?y-x:x-y;});}const pages=Math.max(1,Math.ceil(matches.length/state.pageSize));state.page=Math.min(state.page,pages-1);const offset=state.page*state.pageSize,table=clear($('log-table'));for(const e of matches.slice(offset,offset+state.pageSize)){const tr=el('tr');tr.dataset.event=e.event_id;tr.tabIndex=0;tr.setAttribute('aria-label',`Inspect event ${e.event_id}`);tr.addEventListener('click',()=>openEvent(e));tr.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();openEvent(e);}});const timestamp=el('td','mono',fmtTime(e.timestamp_iso));const badge=el('span',`severity level-${level(e.severity)}`,level(e.severity));const message=el('td','msg',e.message);message.title=e.message;append(tr,timestamp,append(el('td'),badge),el('td','mono',e.service||'Unknown'),message,el('td','mono',value(e.line_number)));table.append(tr);}if(!matches.length){const td=el('td','','No records match the current filters.');td.colSpan=5;table.append(append(el('tr'),td));}$('result-count').textContent=`${num(matches.length)} / ${num(d.events.length)} events`;$('page-info').textContent=matches.length?`${num(offset+1)}–${num(Math.min(offset+state.pageSize,matches.length))} of ${num(matches.length)} · Page ${state.page+1}/${pages}`:'0 matching events';$('prev').disabled=state.page===0;$('next').disabled=state.page>=pages-1;}
function renderFailures(d){const node=clear($('failure-list'));$('failure-count').textContent=num(d.report.ingest.failures);if(!d.raw_available){if(d.report.ingest.failures){for(const [reason,count] of Object.entries(d.report.ingest.failure_reasons||{}))kv(node,reason,num(count));node.append(el('p','fineprint','Individual failed lines require the raw sample.'));}else empty(node,'No parse failures in archived report','Raw lines are not installed locally.');return;}if(!d.failures.length){empty(node,'No parse failures','All non-blank, non-continuation lines were parsed.');return;}for(const f of d.failures.slice(0,50))node.append(append(el('div','failure-row'),el('strong','',`Line ${f.line_number} · ${f.reason}`),el('pre','',f.raw)));if(d.failures.length>50)node.append(el('p','fineprint',`First 50 of ${num(d.failures.length)} failures. Export JSON for all records.`));}
function renderEvidence(d){const r=d.report,c=r.counts||{},node=clear($('graph-metrics'));metric(node,'Temporal nodes',num(c.temporal_nodes),'Events in graph','◇');metric(node,'Temporal edges',num(c.temporal_edges),'Candidate chronological edges','⌘','teal');metric(node,'Service dependencies',num(r.dependencies?.length),'Request-flow heuristic','↔','slate');metric(node,'Candidate source events',num(c.candidate_source_events),'Sources in candidate paths','!','amber');const graph=clear($('graph'));graph.append(el('p','fineprint',r.dependency_note||'See edge provenance.'));if(r.graph_error)graph.append(el('p','notice warning',r.graph_error));if(!r.dependencies?.length){empty(graph,'No service dependencies inferred','No qualifying request-flow transitions were found. Absence of evidence is not proof of independence.');}else for(const edge of r.dependencies){graph.append(append(el('div','graph-edge'),append(el('div','graph-flow'),el('span','node',edge.consumer),el('span','arrow','→'),el('span','node',edge.provider)),el('div','edge-meta',`${num(edge.observation_count)} observations · ${edge.source==='trace_parent_child_call'?'trace-derived':'heuristic score '+value(edge.confidence)} · ${value(edge.source)}`)));}const quality=clear($('quality')),q=r.data_quality||{};for(const [key,label] of [['missing_severity','Missing severity'],['missing_timestamp','Missing timestamp'],['missing_service','Missing service'],['duplicate_event_ids','Duplicate event IDs'],['invalid_timestamp','Invalid timestamps'],['usable_for_severity_aware_propagation','Usable for severity-aware analysis']])kv(quality,label,num(q[key]),q[key]&&key.startsWith('missing')?'warn-text':'');for(const [key,n] of Object.entries(r.ingest.parse_warnings||{}))kv(quality,key.replaceAll('_',' '),num(n));if(r.ingest.redaction_counts)for(const [key,n] of Object.entries(r.ingest.redaction_counts))kv(quality,`Redacted: ${key}`,num(n));const onset=clear($('onset'));const rows=Object.entries(r.service_onset_features||{}).sort((a,b)=>a[1].onset_rank-b[1].onset_rank);if(!rows.length)empty(onset,'No observed onset records','No explicit WARN or higher events with usable service and timestamp were found, or graph analysis is unavailable.');else simpleTable(onset,['Service','First signal (UTC*)','Signal events','Onset rank','Earlier failing providers'],rows.map(([s,v])=>[s,fmtTime(v.first_error_timestamp),num(v.error_event_count),value(v.onset_rank),num(v.failing_provider_count)]));const paths=clear($('paths'));if(!d.raw_available)empty(paths,'Archived aggregate only',`${num(c.propagation_paths)} candidate paths recorded; row-level evidence is unavailable.`);else if(r.graph_error)empty(paths,'Graph unavailable',r.graph_error);else if(!d.paths?.length)empty(paths,'No candidate propagation paths','The current evidence does not justify a cross-service propagation claim.');else {for(const p of d.paths.slice(0,50)){const box=el('div','graph-edge');box.append(el('pre','detail-code',JSON.stringify(p,null,2)));paths.append(box);}if(d.paths.length>50)paths.append(el('p','fineprint','Showing first 50 paths; export JSON for all.'));}}
function simpleTable(node,headers,rows){const wrap=el('div','table-scroll');const table=el('table');const head=el('thead'),tr=el('tr');for(const h of headers)tr.append(el('th','',h));head.append(tr);const body=el('tbody');for(const row of rows){const r=el('tr');for(const cell of row){const td=el('td');if(cell instanceof Node)td.append(cell);else td.textContent=value(cell);r.append(td);}body.append(r);}append(table,head,body);wrap.append(table);node.append(wrap);}
async function loadEvaluation(refresh=false){if(state.evaluation&&!refresh){renderEvaluation();return;}const node=$('evaluation-content');empty(node,'Loading experiment artifacts','Checking existing run manifests and artifact integrity.');try{state.evaluation=await api('/api/evaluation');renderEvaluation();}catch(e){empty(node,'Evaluation unavailable',e.message,button('Retry',()=>loadEvaluation(true)));}}
function renderEvaluation(){const data=state.evaluation,node=clear($('evaluation-content')),o=data.overview;const notice=el('div','eval-warnings');append(notice,el('strong','',`Evaluation dataset classification: ${String(o.dataset_classification).toUpperCase()}`),el('p','','Saved experiment results are separate from historical LogHub ingestion. Synthetic fixtures are not real-world RCA accuracy. Unverified metrics are not displayed as trusted scores.'));for(const warning of data.warnings)notice.append(el('p','',warning));node.append(notice);const metrics=el('div','metrics');metric(metrics,'Discovered runs',num(o.total_experiments),'Saved experiment artifacts','≡');metric(metrics,'Integrity verified',num(o.verified_ok),'Run checksums passed','✓','teal');metric(metrics,'Unverified runs',num(o.unverified_experiments),'Do not treat as validated','!','amber');metric(metrics,'Verified scored cases',num(o.total_cases_scored),'Only verified RCA experiments','◉','slate');node.append(metrics);const runs=el('article','panel');runs.append(append(el('div','panel-head'),append(el('div'),el('h2','','Experiment runs'),el('p','','Existing repository artifacts and verified metrics only')),button('Refresh',()=>loadEvaluation(true))));if(!data.experiments.length)empty(runs,'No experiment artifacts','No saved experiment manifests were found.');else simpleTable(runs,['Run ID','Dataset type','Status','Integrity','Top-1','MRR'],data.experiments.map(e=>[e.id,e.dataset_type,e.status,el('span',`pill-text ${e.verified?'verified':'unverified'}`,e.verified?'Verified':'Unverified'),e.metrics.top_1_accuracy==null?'—':percent(e.metrics.top_1_accuracy),e.metrics.mean_reciprocal_rank==null?'—':Number(e.metrics.mean_reciprocal_rank).toFixed(3)]));node.append(runs);const llm=el('article','panel');llm.append(append(el('div','panel-head'),append(el('div'),el('h2','','LLM capability status'),el('p','','Repository inspection; not a live provider test'))));kv(llm,'Core components present',data.llm?.core_components_exist?'Yes':'No');kv(llm,'Evaluation adapters implemented',data.llm?.adapters_implemented?'Yes':'No');kv(llm,'LLM evaluation availability',data.llm?.llm_available?'Available according to repository inspection':'Not ready / unavailable');llm.append(el('p','fineprint','Live provider calls are available in the investigation workspace after configuration and consent. This page shows saved evaluation artifacts only; it does not treat interactive investigations as benchmark results.'));node.append(llm);if(typeof renderBenchmarkDetails==='function')renderBenchmarkDetails(node,data);}
function openEvent(event){state.selectedEvent=event;const node=clear($('event-detail'));for(const [label,v] of [['Event ID',event.event_id],['Source',event.source_file],['Line',event.line_number],['Timestamp (UTC*)',fmtTime(event.timestamp_iso)],['Timestamp assumed UTC',event.timestamp_tz_assumed?'Yes':'No'],['Severity',level(event.severity)],['Service',event.service],['Parser',event.parser],['Parse status',event.parse_status],['Warnings',(event.parse_warnings||[]).join(', ')||'None']])kv(node,label,v);for(const [label,v] of [['Message',event.message],['Normalized template',event.template],['Attributes',JSON.stringify(event.attributes||{},null,2)],['Redacted raw record',event.raw]])append(node,el('div','detail-title',label),el('pre','detail-code',value(v)));$('event-dialog').showModal();}
function exportData(){if(!state.data)return;const {workspace_token,...exportable}=state.data;const blob=new Blob([JSON.stringify(exportable,null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=el('a');a.href=url;a.download=`log-triage-${state.data.dataset_id}.json`;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);toast('Dataset and analysis exported.');}
function openImport(){if(!$('import-dialog').open){$('import-error').hidden=true;$('import-dialog').showModal();}}
let fileOverride=null;
function showFile(f){$('file-label').textContent=f?`${f.name} · ${num(f.size)} bytes`:'Choose a log file or drop it here';}
async function importFile(event){event.preventDefault();const file=fileOverride||$('file').files[0];const errorBox=$('import-error');errorBox.hidden=true;if(!file){errorBox.textContent='Choose a log file.';errorBox.hidden=false;return;}if(file.size>2*1024*1024){errorBox.textContent='File exceeds 2 MiB.';errorBox.hidden=false;return;}const b=$('import-submit');b.disabled=true;b.textContent='Analyzing…';try{const params=new URLSearchParams({filename:file.name,parser:$('parser').value,year:$('year').value});const data=await api(`/api/upload?${params}`,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});++state.request;state.loading=false;$('dataset').removeAttribute('aria-busy');state.upload=data;state.data=data;fillCatalog('upload');render();error('');connection(true);$('import-dialog').close();showView('logs');toast(`${num(data.report.ingest.events)} events parsed from ${file.name}.`);$('import-form').reset();$('file').required=true;fileOverride=null;showFile(null);}catch(e){errorBox.textContent=e.message;errorBox.hidden=false;}finally{b.disabled=false;b.textContent='Analyze file';}}
for(const b of document.querySelectorAll('[data-view]'))b.addEventListener('click',()=>showView(b.dataset.view));for(const b of document.querySelectorAll('[data-go]'))b.addEventListener('click',()=>showView(b.dataset.go));$('dataset').addEventListener('change',e=>selectDataset(e.target.value));$('refresh-nav').addEventListener('click',()=>state.view==='evaluation'?loadEvaluation(true):selectDataset(state.data?.dataset_id||'openstack',true));$('export').addEventListener('click',exportData);for(const id of ['upload-nav','upload-top'])$(id).addEventListener('click',openImport);for(const b of document.querySelectorAll('[data-close]'))b.addEventListener('click',()=>$(b.dataset.close).close());$('import-form').addEventListener('submit',importFile);$('file').addEventListener('change',()=>{fileOverride=null;showFile($('file').files[0]);});const dropzone=$('dropzone');for(const event of ['dragover','dragenter'])dropzone.addEventListener(event,e=>{e.preventDefault();dropzone.classList.add('drag');});for(const event of ['dragleave','drop'])dropzone.addEventListener(event,e=>{e.preventDefault();dropzone.classList.remove('drag');});dropzone.addEventListener('drop',e=>{const f=e.dataTransfer.files[0];if(f){try{const files=new DataTransfer();files.items.add(f);$('file').files=files.files;fileOverride=null;}catch{fileOverride=f;$('file').required=false;}showFile(f);}});for(const id of ['search','severity-filter','service-filter','sort'])$(id).addEventListener(id==='search'?'input':'change',()=>{state.page=0;renderLogs();});$('clear-filters').addEventListener('click',resetFilters);$('prev').addEventListener('click',()=>{state.page=Math.max(0,state.page-1);renderLogs();});$('next').addEventListener('click',()=>{state.page++;renderLogs();});$('copy-event').addEventListener('click',async()=>{try{await navigator.clipboard.writeText(JSON.stringify(state.selectedEvent,null,2));toast('Event JSON copied.');}catch{toast('Clipboard is unavailable. Export JSON instead.');}});
$('connection').addEventListener('click', checkConnection);
window.addEventListener('online', checkConnection);
window.addEventListener('focus', checkConnection);
async function init() {
  try {
    await fetchCatalog();
    let saved;
    try { saved = localStorage.getItem('tracework-source-v1'); } catch {}
    const available = new Set(state.catalog.map(source => source.id));
    const selected = available.has(saved) ? saved : available.has('signal-showcase') ? 'signal-showcase' : 'openstack';
    fillCatalog(selected);
    await selectDataset(selected);
  }
  catch (problem) { error(problem, {title: 'The workspace could not start', actions: [button('Retry', init)]}); }
}
init();
