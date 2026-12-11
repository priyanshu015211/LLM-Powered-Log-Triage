/* Local investigation workflow. All source data, retrieval and RCA come from
   the existing Python pipeline. Persist case metadata only (not log messages). */
'use strict';
Object.assign(views,{
  incidents:['Incidents','Incident workspace','Create and track investigations against a selected dataset.'],
  investigation:['Investigation','Evidence workspace','Review chronological events, retrieve related records and annotate evidence.'],
  rca:['Root cause analysis','Root cause analysis','Generate structured hypotheses, verify evidence and inspect the ranking.'],
  assistant:['AI investigator','AI investigator','Ask a focused question about the active dataset with event-level citations.'],
  settings:['Settings & data','Settings & data','Manage local datasets, source provenance and the configured model.']
});
const icons={overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',logs:'M4 5h16 M4 12h16 M4 19h16',incidents:'M4 6h16v15H4z M8 6V3h8v3 M8 11h8 M8 16h5',investigation:'M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14 M15 15l6 6',evidence:'M12 5v14 M5 12h14 M9 2h6v6H9z M2 9h6v6H2z M16 9h6v6h-6z M9 16h6v6H9z',rca:'M4 20V4 M4 20h16 M8 15l4-5 4 2 4-6',assistant:'M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z',evaluation:'M4 20V4 M4 20h16 M8 16v-5 M13 16V7 M18 16V4',settings:'M12 3v3 M12 18v3 M3 12h3 M18 12h3 M5.6 5.6l2.1 2.1 M16.3 16.3l2.1 2.1 M5.6 18.4l2.1-2.1 M16.3 7.7l2.1-2.1 M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8',upload:'M12 16V3 M7 8l5-5 5 5 M4 16v5h16v-5',refresh:'M20 8a8 8 0 1 0 0 8 M20 3v5h-5'};
const ns='http://www.w3.org/2000/svg';
function svgNode(tag,attrs){const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs||{}))n.setAttribute(k,v);return n;}
for(const b of document.querySelectorAll('.nav')){const path=icons[b.dataset.view||b.id.replace('-nav','')];if(!path)continue;const svg=svgNode('svg',{viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':'1.6','stroke-linecap':'round','stroke-linejoin':'round'});svg.append(svgNode('path',{d:path}));b.querySelector('.navicon').replaceChildren(svg);}
let cases=[];try{const stored=JSON.parse(localStorage.getItem('tracework-cases-v2')||'[]');if(Array.isArray(stored))cases=stored.filter(x=>x&&typeof x.id==='string'&&Array.isArray(x.candidates)&&Array.isArray(x.annotations)).slice(0,100);}catch{}
let active=null, results={}, chats=[], retrieval=[], retrievalQuery='', currentFingerprint=null, provider=null;
const caseFor=()=>cases.find(x=>x.id===active);
function fingerprint(){return state.data?.report?.sha256||null;}
function compatible(c){return !!c&&c.hash===fingerprint()&&c.datasetId===state.data?.dataset_id&&!!state.data?.workspace_token&&(!c.sourceName||c.sourceName===state.data.events[0]?.source_file)&&c.candidates.every(id=>state.data.events.some(e=>e.event_id===id));}
function persist(){try{localStorage.setItem('tracework-cases-v2',JSON.stringify(cases));}catch{toast('Browser storage is unavailable; cases are session-only.');}$('incident-count').textContent=cases.length;}
function datasetToken(){const token=state.data?.workspace_token;if(!token)throw new Error('Individual logs are required. Download a sample, select a public excerpt, or import logs.');return token;}
function post(endpoint,body){return api('/api/workspace/'+endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:datasetToken(),...body})});}
function panel(title,subtitle){const p=el('article','panel');p.append(append(el('div','panel-head'),append(el('div'),el('h2','',title),el('p','',subtitle||''))));return p;}
function field(label,node){return append(el('label','field'),el('span','',label),node);}
function input(type,placeholder){const n=el('input');n.type=type;if(placeholder)n.placeholder=placeholder;return n;}
function options(entries,selected){const s=el('select');for(const entry of entries){const [v,label]=Array.isArray(entry)?entry:[entry,entry];const o=el('option','',label);o.value=v;s.append(o);}if(selected!=null)s.value=selected;return s;}
function tag(txt,cls=''){return el('span',`tag ${cls}`,txt);}
function note(txt){return el('p','work-note',txt);}
function consentBox(){const cb=input('checkbox');return [cb,append(el('label','consent'),cb,el('span','','I consent to sending the selected redacted log evidence to the configured model provider. Redaction is not a guarantee of anonymity.'))];}
function statusText(node,message,error=false){node.className=error?'error-text':'global-status';node.textContent=message;}
function eventById(id){return state.data?.events.find(e=>e.event_id===id);}
function eventButton(id,label='Inspect event'){return button(label,()=>{const ev=eventById(id);if(ev)openEvent(ev);else toast('Event unavailable in the current dataset.');});}
async function openInvestigation(c, target = 'investigation') {
  if (!c) return false;
  if (!compatible(c) && c.datasetId !== 'upload' && !await selectDataset(c.datasetId)) return false;
  active = c.id;
  retrieval = [];
  if (compatible(c) && c.status === 'Open') { c.status = 'Investigating'; persist(); }
  showView(target);
  window.scrollTo({top: 0, behavior: 'auto'});
  $('page-title').focus({preventScroll: true});
  return true;
}

async function investigateSignal({service, representativeId}) {
  const data = state.data;
  const sourceRequest = state.request;
  if (state.loading) throw new Error('Wait for the selected dataset to finish loading, then choose a signal.');
  if (!data?.workspace_token || !data.raw_available) throw new Error('Load individual log records before investigating a signal.');
  const representative = data.events.find(event => event.event_id === representativeId && (event.service || 'Unknown') === service && severe.has(event.severity));
  if (!representative) throw new Error('This signal is no longer in the selected dataset. Refresh the overview and choose it again.');
  const response = await post('detect', {gap_seconds: 45, min_signals: 3});
  // A source switch while detection runs must never create a case in the new source.
  if (state.data !== data || state.request !== sourceRequest || state.loading) return false;
  const detected = response.incidents.find(item => item.signal_ids.includes(representativeId));
  let c;
  if (detected) {
    c = cases.find(item => compatible(item) && item.detection?.detection_id === detected.detection_id);
    if (!c) {
      c = createCase(detected.title);
      if (c) { c.detection = detected; c.candidates = [...detected.candidate_ids]; }
    }
  } else {
    // An isolated warning is an observation worth reviewing, not an invented incident.
    c = cases.find(item => compatible(item) && item.triageOrigin?.event_id === representativeId);
    if (!c) {
      c = createCase(`Triage review · ${service}`);
      if (c) { c.candidates = [representativeId]; c.triageOrigin = {event_id: representativeId, service}; }
    }
  }
  if (!c) throw new Error('The workspace has reached its 100-case limit. Delete an unneeded case before creating another.');
  persist();
  return openInvestigation(c);
}

function caseHeader(node, c) {
  if (!c) {
    const intro = panel('Choose an incident to investigate', 'Open a case from the incident register. Its timeline and candidate events will appear here.');
    intro.classList.add('investigation-entry');
    intro.append(button('Browse incidents', () => showView('incidents'), 'button primary'));
    const recent = cases.filter(item => item.hash === fingerprint() && item.datasetId === state.data?.dataset_id).slice(0, 3);
    if (recent.length) {
      intro.append(el('h3', 'entry-label', 'Cases for the selected dataset'));
      for (const item of recent) intro.append(append(el('div', 'entry-case'),
        append(el('div'), el('strong', '', item.title), el('p', 'case-meta', `${item.id} · ${item.status}`)),
        button('Open investigation', () => openInvestigation(item), 'button secondary small')));
    } else intro.append(note('First select a dataset, then choose Detect incidents or create a case manually.'));
    node.append(intro);
    return false;
  }
  if (!compatible(c)) {
    empty(node, 'Matching raw data required', `This case belongs to ${c.dataset}. Select or re-import the same file to continue.`, button('Manage incidents', () => showView('incidents')));
    return false;
  }
  const heading = append(el('div', 'active-case-header'),
    append(el('div'), el('span', 'active-case-eyebrow', 'ACTIVE INVESTIGATION'), el('strong', '', c.title),
      el('p', 'case-meta', `${c.id} · ${c.dataset} · ${c.status}`)),
    button('Switch incident', () => showView('incidents'), 'button secondary small'));
  const steps = el('nav', 'case-stepper');
  steps.setAttribute('aria-label', 'Investigation steps');
  for (const [view, label] of [['incidents', '1  Choose incident'], ['investigation', '2  Review evidence'], ['rca', '3  Root cause analysis']]) {
    const item = button(label, () => showView(view), 'case-step' + (state.view === view ? ' current' : ''));
    if (state.view === view) item.setAttribute('aria-current', 'step');
    steps.append(item);
  }
  node.append(heading, steps);
  if (c.triageOrigin && !c.detection) node.append(note('Manual signal review. This selected event did not belong to a qualifying error burst at the default detection settings.'));
  return true;
}
function createCase(title){if(!state.data?.workspace_token){toast('Select a dataset with individual events before creating an incident.');return null;}if(cases.length>=100){toast('Delete an old case before creating another.');return null;}const c={id:'INC-'+Array.from(crypto.getRandomValues(new Uint8Array(4)),x=>x.toString(16).padStart(2,'0')).join('').toUpperCase(),title:title.trim().slice(0,100),hash:fingerprint(),dataset:state.data.name,datasetId:state.data.dataset_id,sourceName:state.data.events[0]?.source_file,provenance:state.data.data_type,synthetic:state.data.is_synthetic,status:'Open',created:new Date().toISOString(),candidates:[],annotations:[]};cases.unshift(c);active=c.id;retrieval=[];persist();return c;}
const incidentUi = {scope: 'current', status: 'All statuses', query: ''};
let detectionFeedback = null;

function sourceCases() {
  return incidentUi.scope === 'all' ? cases : cases.filter(c => c.datasetId === state.data?.dataset_id && c.hash === fingerprint());
}

function renderIncidents() {
  const node = clear($('incident-content'));
  const guide = el('div', 'incident-guide');
  append(guide, append(el('div'), el('strong', '', 'From signal to investigation'),
    el('p', '', 'Detect candidates, open a case, then review its evidence.')),
    append(el('div', 'incident-guide-steps'), el('span', '', '01 Detect'), el('span', '', '02 Open investigation'), el('span', '', '03 Review evidence')));
  node.append(guide);
  const stats = el('div', 'incident-stats');
  const layout = el('div', 'incident-grid');
  const list = panel('Incident register', 'Choose Open investigation to view a case’s timeline and selected candidate events.');
  list.classList.add('incident-register'); list.id = 'incident-register'; list.tabIndex = -1;
  const filters = el('div', 'incident-filters');
  const query = input('search', 'Search incident titles or IDs'); query.value = incidentUi.query;
  query.setAttribute('aria-label', 'Search incidents');
  const scope = options([['current', 'This dataset'], ['all', 'All datasets']], incidentUi.scope);
  scope.setAttribute('aria-label', 'Incident dataset scope');
  const statusFilter = options(['All statuses', 'Open', 'Investigating', 'Resolved'], incidentUi.status);
  statusFilter.setAttribute('aria-label', 'Filter incident status');
  filters.append(query, scope, statusFilter);
  const summary = el('div', 'detection-summary'); summary.id = 'detection-summary'; summary.setAttribute('aria-live', 'polite');
  if (detectionFeedback?.hash === fingerprint() && detectionFeedback.datasetId === state.data?.dataset_id) {
    summary.append(append(el('div'), el('strong', '', `${detectionFeedback.found} candidates found`),
      el('p', '', `${detectionFeedback.added} new · ${detectionFeedback.skipped} already saved${detectionFeedback.limited ? ' · case limit reached' : ''}`)));
    const first = cases.find(c => c.id === detectionFeedback.firstCaseId);
    if (first) summary.append(button('Open first investigation', () => openInvestigation(first), 'button secondary small'));
    else summary.append(el('p', '', detectionFeedback.note));
  } else summary.hidden = true;
  const scopeNote = el('p', 'register-count'); scopeNote.id = 'incident-scope-note';
  const rows = el('div', 'incident-rows');
  list.append(summary, filters, scopeNote, rows);
  function draw() {
    clear(stats); clear(rows);
    const scoped = sourceCases();
    for (const [label, filter, count] of [
      ['Open', 'Open', scoped.filter(c => c.status === 'Open').length],
      ['Investigating', 'Investigating', scoped.filter(c => c.status === 'Investigating').length],
      ['Resolved', 'Resolved', scoped.filter(c => c.status === 'Resolved').length],
      ['All cases', 'All statuses', scoped.length]
    ]) {
      const stat = button('', () => { incidentUi.status = filter; statusFilter.value = filter; draw(); }, 'incident-stat' + (incidentUi.status === filter ? ' selected' : ''));
      stat.setAttribute('aria-label', `${label}: ${count}. Filter cases.`);
      stat.setAttribute('aria-pressed', String(incidentUi.status === filter));
      stat.append(el('span', '', label), el('strong', '', num(count)));
      stats.append(stat);
    }
    const shown = scoped.filter(c => (incidentUi.status === 'All statuses' || c.status === incidentUi.status) &&
      `${c.title} ${c.id} ${c.dataset}`.toLowerCase().includes(incidentUi.query.trim().toLowerCase()));
    scopeNote.textContent = `${shown.length} of ${scoped.length} saved cases · ${incidentUi.scope === 'all' ? 'all datasets' : 'selected dataset'}${incidentUi.scope === 'current' && cases.length > scoped.length ? ` · ${cases.length - scoped.length} in other datasets` : ''}`;
    if (!shown.length) {
      const noFilters = !incidentUi.query.trim() && incidentUi.status === 'All statuses';
      empty(rows, noFilters ? 'No cases for this dataset yet' : 'No cases match these filters',
        noFilters ? 'Detect incident candidates using the controls beside this register, or create a case manually.' : 'Clear the search or change the status and dataset filters.',
        noFilters && state.data?.workspace_token ? button('Find incident candidates', () => $('incident-detection-form').requestSubmit(), 'button primary small') : undefined);
      return;
    }
    for (const c of shown) {
      const row = el('article', 'case-row incident-card'); row.dataset.caseId = c.id;
      const heading = el('div', 'incident-card-heading');
      const mark = el('span', 'incident-mark ' + (c.detection?.severity || 'Manual').toLowerCase()); mark.setAttribute('aria-hidden', 'true');
      if (c.detection && c.detection.severity !== 'Critical') {
        const icon = svgNode('svg', {viewBox: '0 0 24 24', width: 16, height: 16});
        icon.append(svgNode('path', {d: 'M6 18 18 6M6 6h12v12', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.6, 'stroke-linecap': 'round', 'stroke-linejoin': 'round'}));
        mark.append(icon);
      } else mark.textContent = c.detection ? '!' : '+';
      const title = append(el('div', 'incident-title-block'), el('h3', '', c.title),
        el('p', 'case-meta', `${c.id} · ${c.dataset}`));
      const open = button('Open investigation', () => openInvestigation(c), 'button primary small open-investigation');
      heading.append(mark, title, open);
      const badges = el('div', 'incident-badges');
      badges.append(tag(c.status, c.status === 'Resolved' ? 'green' : 'blue'),
        tag(c.synthetic ? 'Synthetic' : 'Historical / imported', c.synthetic ? 'orange' : ''),
        tag(`${c.candidates.length} candidates`));
      if (c.detection) badges.append(tag(`${c.detection.severity} · heuristic`, c.detection.severity === 'Critical' ? 'orange' : ''), tag(`${c.detection.signal_count} signals`));
      else badges.append(tag('Manual case'));
      row.append(heading, badges);
      if (c.detection) row.append(el('p', 'incident-window', `${fmtTime(c.detection.first_seen)} — ${fmtTime(c.detection.last_seen)} · ${c.detection.error_count} errors`));
      const controls = el('div', 'case-controls');
      const status = options(['Open', 'Investigating', 'Resolved'], c.status);
      status.setAttribute('aria-label', `Status for ${c.id}`);
      status.addEventListener('change', () => { c.status = status.value; persist(); draw(); });
      const more = el('details', 'case-more');
      more.append(el('summary', '', 'More'), button('Delete case', () => {
        if (confirm(`Delete ${c.title}?`)) {
          cases = cases.filter(item => item.id !== c.id); delete results[c.id];
          if (active === c.id) active = null;
          persist(); draw();
        }
      }, 'button secondary small'));
      controls.append(append(el('label', 'case-status-control'), el('span', '', 'Status'), status),
        el('span', 'case-services', c.detection?.services?.join(', ') || `${c.annotations.length} evidence annotations`), more);
      row.append(controls); rows.append(row);
    }
  }
  query.addEventListener('input', () => { incidentUi.query = query.value; draw(); });
  scope.addEventListener('change', () => { incidentUi.scope = scope.value; draw(); });
  statusFilter.addEventListener('change', () => { incidentUi.status = statusFilter.value; draw(); });
  draw();
  const aside = el('aside', 'incident-tools');
  aside.append(detectionPanel());
  const create = el('details', 'manual-case panel');
  create.append(el('summary', '', 'Create a case manually'));
  const title = input('text', 'e.g. Checkout request timeout'); title.maxLength = 100; title.required = true;
  const form = el('form', 'form-stack');
  const submit = el('button', 'button secondary', 'Create & investigate'); submit.type = 'submit'; submit.disabled = !state.data?.workspace_token;
  form.append(note('Use a manual case when automatic detection finds no qualifying error burst.'), field('Incident name', title), submit);
  form.addEventListener('submit', e => { e.preventDefault(); if (!title.value.trim()) return; const c = createCase(title.value); if (c) openInvestigation(c); });
  create.append(form); aside.append(create);
  layout.append(list, aside); node.append(stats, layout);
}

function detectionPanel() {
  const p = panel('Discover incidents', 'Group nearby warning and error records into candidates.');
  p.classList.add('discovery-panel');
  const form = el('form', 'discovery-form'); form.id = 'incident-detection-form';
  const gap = input('number'); gap.id = 'detection-gap'; gap.min = 5; gap.max = 300; gap.value = 45; gap.required = true;
  const minimum = input('number'); minimum.id = 'detection-minimum'; minimum.min = 2; minimum.max = 30; minimum.value = 3; minimum.required = true;
  const scan = el('button', 'button primary', 'Detect incidents'); scan.id = 'detect-incidents'; scan.type = 'submit'; scan.disabled = !state.data?.workspace_token;
  const status = el('p', 'global-status'); status.setAttribute('aria-live', 'polite');
  form.append(append(el('div', 'detection-fields'), field('Maximum gap (seconds)', gap), field('Minimum signals', minimum)), scan, status);
  p.append(form, note('Requires at least one ERROR, CRITICAL or FATAL event per group. These are investigation candidates, not confirmed causes.'));
  const demos = el('div', 'demo-dataset-actions');
  demos.append(el('span', 'entry-label', 'TRY A BUNDLED DATASET'));
  const showcase = button('Load signal showcase', async () => {
    if (await selectDataset('signal-showcase')) { incidentUi.scope = 'current'; incidentUi.query = ''; incidentUi.status = 'All statuses'; showView('incidents'); }
  }, 'button secondary'); showcase.id = 'dataset-signal-load';
  const lab = button('Load incident lab', async () => {
    if (await selectDataset('incident-lab')) { incidentUi.scope = 'current'; incidentUi.query = ''; incidentUi.status = 'All statuses'; showView('incidents'); }
  }, 'button secondary'); lab.id = 'dataset-lab-load';
  const presentation = button('Load presentation data', async () => {
    if (await selectDataset('presentation-demo')) { incidentUi.scope = 'current'; incidentUi.query = ''; incidentUi.status = 'All statuses'; showView('incidents'); }
  }, 'button text-button small');
  demos.append(showcase, el('p', '', '6 synthetic scenarios · explicit triage signals'), lab, el('p', '', '12 synthetic scenarios · practice with more incidents'), presentation);
  p.append(demos);
  form.addEventListener('submit', async e => {
    e.preventDefault(); scan.disabled = true; statusText(status, 'Scanning logs…');
    const token = state.data?.workspace_token, priorActive = active;
    try {
      const r = await post('detect', {gap_seconds: Number(gap.value), min_signals: Number(minimum.value)});
      if (token !== state.data?.workspace_token) return;
      let added = 0, skipped = 0, limited = false;
      const matched = [];
      for (const d of r.incidents) {
        const existing = cases.find(c => c.hash === fingerprint() && c.datasetId === state.data.dataset_id && c.detection?.detection_id === d.detection_id);
        if (existing) { skipped++; matched.push(existing); continue; }
        if (cases.length >= 100) { limited = true; continue; }
        const c = createCase(d.title); if (!c) continue;
        c.detection = d; c.candidates = d.candidate_ids; added++; matched.push(c);
      }
      // Detection saves candidates; opening a particular investigation is explicit.
      active = cases.some(c => c.id === priorActive) ? priorActive : null;
      const counts = state.data.report.severity_counts || {};
      const errorCount = ['ERROR', 'CRITICAL', 'FATAL'].reduce((sum, key) => sum + (counts[key] || 0), 0);
      detectionFeedback = {hash: fingerprint(), datasetId: state.data.dataset_id, found: r.incidents.length, added, skipped, limited,
        firstCaseId: matched[0]?.id,
        note: limited && !matched.length ? 'Candidates were found, but this workspace already has 100 saved cases. Choose All datasets and delete an old case before detecting again.' : errorCount ? 'No error groups matched these thresholds. Adjust the settings or create a case manually.' : 'This source has no explicit ERROR, CRITICAL or FATAL records. You can still create a case manually.'};
      incidentUi.scope = 'current'; incidentUi.status = 'All statuses'; incidentUi.query = '';
      persist(); renderIncidents();
      toast(`${r.incidents.length} candidates found · ${added} new · ${skipped} already saved`);
      requestAnimationFrame(() => { const register = $('incident-register'); register.focus({preventScroll: true}); register.scrollIntoView({block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'}); });
    } catch (problem) { statusText(status, problem.message, true); }
    finally { scan.disabled = !state.data?.workspace_token; }
  });
  return p;
}
function addCandidate(id){let c=caseFor();if(!compatible(c)){c=createCase('Investigation · '+(state.data?.name||'logs'));if(!c)return;}if(!c.candidates.includes(id)){if(c.candidates.length>=10){toast('Up to 10 candidates per investigation.');return;}c.candidates.push(id);delete results[c.id];persist();}toast('Candidate added to '+c.id);}
$('add-candidate').addEventListener('click',()=>{if(state.selectedEvent){addCandidate(state.selectedEvent.event_id);$('event-dialog').close();showView('investigation');}});
function renderInvestigation(){const node=clear($('investigation-content')),c=caseFor();if(!caseHeader(node,c))return;const layout=el('div','work-grid'),left=panel('Event timeline','Chronological log observations. Select any event as a candidate.'),right=panel('Candidate selection','Select suspected events before assigning evidence polarity.');const sev=options(['Warning / error','All events'],'Warning / error'),svc=options([['','All services'],...Array.from(new Set(state.data.events.map(e=>e.service||'Unknown'))).sort()]);const scope=options(c.detection?['Incident window','Whole dataset']:['Whole dataset']);const events=el('div','timeline-list');const draw=()=>{clear(events);const list=state.data.events.filter(e=>(scope.value==='Whole dataset'||(Date.parse(e.timestamp_iso)>=Date.parse(c.detection.context_start)&&Date.parse(e.timestamp_iso)<=Date.parse(c.detection.context_end)))&&(sev.value==='All events'||severe.has(e.severity))&&(!svc.value||(e.service||'Unknown')===svc.value)).sort((a,b)=>String(a.timestamp_iso||'').localeCompare(String(b.timestamp_iso||'')));const valid=list.slice(0,80);if(!valid.length){empty(events,'No matching events','Switch to All events to inspect records with unknown severity.');return;}for(const ev of valid){const row=el('div','timeline-event');row.append(append(el('div','row-head'),el('span','case-meta',fmtTime(ev.timestamp_iso)),tag(level(ev.severity),severe.has(ev.severity)?'orange':'')),el('strong','',ev.service||'Unknown'),el('p','',ev.message),append(el('div','action-row'),eventButton(ev.event_id,'Inspect'),button(c.candidates.includes(ev.event_id)?'Selected':'Add candidate',()=>{addCandidate(ev.event_id);renderInvestigation();})));events.append(row);}if(list.length>80)events.append(note('First 80 matching events; use Log explorer for the complete dataset.'));};sev.addEventListener('change',draw);svc.addEventListener('change',draw);scope.addEventListener('change',draw);left.append(append(el('div','toolbar'),sev,svc,scope),events);draw();if(!c.candidates.length)right.append(note('No candidate selected. Add a candidate from the timeline or Log explorer.'));for(const id of c.candidates){const ev=eventById(id);right.append(append(el('div','evidence-row'),el('strong','',ev?.service||id),el('p','evidence-message',ev?.message||'Event unavailable'),append(el('div','action-row'),eventButton(id),button('Remove',()=>{c.candidates=c.candidates.filter(x=>x!==id);c.annotations=c.annotations.filter(a=>a.candidate_id!==id);delete results[c.id];persist();renderInvestigation();}))));}right.append(button('View root cause analysis',()=>showView('rca'),'button primary'));layout.append(left,right);node.append(layout);
const evidence=panel('Evidence retrieval','Search related events with the repository’s lexical TF-IDF retriever. Relevance is not causality.');const query=input('search','Search error, timeout, service, request…');query.value=retrievalQuery;const form=el('form','toolbar');const go=el('button','button primary','Retrieve evidence');go.type='submit';query.required=true;query.maxLength=500;form.append(field('Evidence query',query),go);const result=el('div');const status=el('p','global-status');evidence.append(form,status,result);const drawHits=()=>{clear(result);if(!retrieval.length){result.append(note('No retrieval results yet. Try a message or service name from the timeline.'));return;}for(const hit of retrieval){const ev=hit.event;const row=el('div','evidence-row');const candidate=options(c.candidates.map(id=>[id,`${eventById(id)?.service||'Event'} · ${id.slice(-8)}`]));const polarity=options(['supporting','contradicting']);row.append(append(el('div','row-head'),el('strong','',ev.service||'Unknown'),tag('Lexical '+Number(hit.lexical_score||0).toFixed(3))),el('p','case-meta',fmtTime(ev.timestamp_iso)),el('p','evidence-message',ev.message),append(el('div','action-row'),eventButton(ev.event_id),button('Use as candidate',()=>{addCandidate(ev.event_id);renderInvestigation();})));if(c.candidates.length)row.append(append(el('div','toolbar'),field('Candidate',candidate),field('Operator assessment',polarity),button('Attach evidence',()=>{if(candidate.value===ev.event_id){toast('Choose a distinct related event.');return;}if(!ev.timestamp_iso||!eventById(candidate.value)?.timestamp_iso){toast('Temporal evidence requires both timestamps.');return;}if(c.annotations.length>=40&&!c.annotations.some(a=>a.candidate_id===candidate.value&&a.event_id===ev.event_id)){toast('Up to 40 evidence annotations.');return;}c.annotations=c.annotations.filter(a=>!(a.candidate_id===candidate.value&&a.event_id===ev.event_id));c.annotations.push({candidate_id:candidate.value,event_id:ev.event_id,polarity:polarity.value});delete results[c.id];persist();renderInvestigation();},'button primary small')));result.append(row);}};drawHits();form.addEventListener('submit',async e=>{e.preventDefault();go.disabled=true;statusText(status,'Retrieving evidence…');const hash=fingerprint(),cid=active;try{const res=await post('search',{query:query.value,top_k:15});if(hash!==fingerprint()||cid!==active)return;retrieval=res.hits;retrievalQuery=query.value;drawHits();statusText(status,`${retrieval.length} matches · ${res.method}`);}catch(e){statusText(status,e.message,true);}finally{go.disabled=false;}});node.append(evidence);const attached=panel('Annotated evidence',`${c.annotations.length} operator-assigned temporal relationships`);if(!c.annotations.length)attached.append(note('Attach related records above. Timing does not establish cause; supporting or contradicting is your explicit assessment.'));for(const a of c.annotations){const ev=eventById(a.event_id);attached.append(append(el('div','evidence-row'),append(el('div','row-head'),el('strong','',`${eventById(a.candidate_id)?.service||'Candidate'} → ${ev?.service||'Evidence'}`),tag(a.polarity,a.polarity==='supporting'?'green':'orange')),el('p','evidence-message',ev?.message||a.event_id),append(el('div','action-row'),eventButton(a.event_id),button('Remove evidence',()=>{c.annotations=c.annotations.filter(x=>x!==a);delete results[c.id];persist();renderInvestigation();}))));}node.append(attached);}
function saveBlob(name,data,type){const u=URL.createObjectURL(new Blob([data],{type})),a=el('a');a.href=u;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),1000);}
function report(c,r){const lines=[`# ${c.title}`,`Incident: ${c.id}`,`Status: ${c.status}`,`Dataset: ${c.dataset}`,`Provenance: ${c.provenance}`,`SHA-256: ${c.hash}`,`Generated: ${new Date().toISOString()}`,'','## Candidate evidence',...c.candidates.map(id=>{const ev=eventById(id);return `- ${id} | ${ev?.timestamp_iso||'unknown'} | ${ev?.service||'unknown'} | ${ev?.message||'unavailable'}`;}),'','## Operator annotations',...c.annotations.map(a=>`- ${a.candidate_id} / ${a.event_id}: ${a.polarity}`),'','## Model and verification',r?JSON.stringify(r,null,2):'No investigation result generated.','', 'Scores are ranking heuristics, not probabilities. Verification checks references and relationships, not causal truth.'];saveBlob(c.id+'-report.md',lines.join('\n'),'text/markdown');}
function renderRca(){const node=clear($('rca-content')),c=caseFor();if(!caseHeader(node,c))return;const p=panel('Investigation run',`${c.candidates.length} selected candidates · ${c.annotations.length} annotated links`),status=el('p','global-status');const [cb,consent]=consentBox();const controls=el('div','action-row');const preview=button('Build evidence package',()=>run('preview'),'button secondary'),live=button('Generate & verify hypotheses',()=>run('openai'),'button primary');const exportB=button('Download investigation report',()=>report(c,results[c.id]));controls.append(preview,live,exportB,button('Edit evidence',()=>showView('investigation')));p.append(note('The existing evidence builder, hypothesis generator, verifier and RCA ranker run on the server. Operator annotations and source timestamps are checked. No simulated model output.'),consent,controls,status);node.append(p);const output=el('div');node.append(output);function display(){clear(output);const r=results[c.id];if(!r){empty(output,'No investigation result','Build an evidence package locally, or configure your model provider and generate hypotheses.');return;}const pkg=panel('Evidence package',`${r.package.candidates.length} candidates · ${r.mode==='preview'?'local preview':'provider workflow'}`);for(const item of r.package.candidates){pkg.append(append(el('div','evidence-row'),el('strong','',item.candidate.service||item.candidate_event_id),el('p','evidence-message',item.candidate.message),el('p','case-meta',`${item.supporting_events.length} supporting · ${item.contradicting_events.length} contradicting`),eventButton(item.candidate_event_id)));for(const ev of item.evidence_items||[])pkg.append(append(el('div','action-row'),tag(ev.polarity),el('span','case-meta',`${ev.relation} · score ${Number(ev.score).toFixed(3)}`),eventButton(ev.event_id)));}pkg.append(button('Export package JSON',()=>saveBlob(c.id+'-evidence.json',JSON.stringify(r.package,null,2),'application/json')));output.append(pkg);if(!r.ranking)return;const ranked=panel('Ranked hypotheses',r.ranking.scope_note);ranked.append(append(el('div','toolbar'),tag(r.hypotheses.status,'blue'),tag(r.verification.status),tag(r.metadata.model||'Unknown model')));if(!r.ranking.ranked_hypotheses.length)ranked.append(note(r.hypotheses.message||'Insufficient evidence for ranking.'));for(const h of r.ranking.ranked_hypotheses){const row=el('div','evidence-row');const bar=el('div','rank-track'),fill=el('span');fill.style.width=`${h.heuristic_score*100}%`;bar.append(fill);row.append(append(el('div','row-head'),el('h3','',`#${h.rank} ${h.root_cause}`),el('span','rank-score',h.heuristic_score.toFixed(3))),bar,tag(h.verification_status,h.eligible_for_recommendation?'green':'orange'),el('p','',r.hypotheses.hypotheses.find(x=>x.hypothesis_id===h.hypothesis_id)?.explanation||''),el('p','case-meta',`Eligible for recommendation: ${h.eligible_for_recommendation?'Yes':'No'} · ${h.valid_cited_event_count} valid cited events`));for(const [k,v] of Object.entries(h.feature_scores))kv(row,k.replaceAll('_',' '),v==null?'Unavailable':Number(v).toFixed(3));const hyp=r.hypotheses.hypotheses.find(x=>x.hypothesis_id===h.hypothesis_id);for(const id of hyp?.cited_event_ids||[])row.append(eventButton(id,`Evidence · ${id.slice(-8)}`));ranked.append(row);}output.append(ranked);const verify=panel('Verification report','Reference integrity, relationship checks and claim-reference limitations.');verify.append(el('pre','detail-code',JSON.stringify(r.verification,null,2)));output.append(verify);const meta=panel('Run metadata','Reported by the provider adapter, when available.');for(const [k,v] of Object.entries(r.metadata))kv(meta,k.replaceAll('_',' '),Array.isArray(v)?v.length:typeof v==='object'?JSON.stringify(v):v);output.append(meta);}display();async function run(mode){if(mode==='openai'&&!cb.checked){statusText(status,'Confirm consent before sending logs to the provider.',true);return;}preview.disabled=live.disabled=true;statusText(status,mode==='preview'?'Building package…':'Generating and verifying hypotheses…');const signature=JSON.stringify([c.candidates,c.annotations]);try{const r=await post('investigate',{incident_id:c.id,candidate_ids:c.candidates,annotations:c.annotations,mode,consent:cb.checked});if(signature!==JSON.stringify([c.candidates,c.annotations]))return;results[c.id]=r;display();statusText(status,mode==='preview'?'Evidence package built locally.':'Workflow finished. Review verification before interpreting rankings.');}catch(e){statusText(status,e.message,true);}finally{preview.disabled=live.disabled=false;}}}
function renderAssistant(){const node=clear($('assistant-content'));const p=panel('Ask about your logs','Grounded Q&A using retrieved evidence. Each accepted answer must cite existing event IDs.');const q=el('textarea');q.placeholder='What events mention timeouts or connection failures?';q.required=true;q.maxLength=500;const [cb,consent]=consentBox();const status=el('p','global-status'),thread=el('div');const form=el('form','form-stack'),submit=el('button','button primary','Ask investigator');submit.type='submit';form.append(field('Your question',q),consent,submit,status);p.append(note('Requires a model provider configured on your server. Check Settings & data for its configuration status. No key is sent to the browser. Answers can be uncertain and citation validation does not verify free-text claims.'),thread,form);node.append(p);const draw=()=>{clear(thread);for(const t of chats){const row=el('div','chat-turn');row.append(append(el('div','row-head'),el('strong','','You'),tag('Question')),el('p','',t.q),append(el('div','row-head'),el('strong','','Investigator'),tag(t.res.model,'blue')),el('p','answer',t.res.answer));for(const id of t.res.citations)row.append(eventButton(id,`Source · ${id.slice(-8)}`));if(t.res.note)row.append(el('p','case-meta',t.res.note));thread.append(row);}};draw();form.addEventListener('submit',async e=>{e.preventDefault();if(!cb.checked){statusText(status,'Confirm consent first.',true);return;}const query=q.value,hash=fingerprint();submit.disabled=true;statusText(status,'Retrieving evidence and contacting provider…');try{const res=await post('ask',{query,top_k:12,consent:true});if(hash!==fingerprint())return;chats.push({q:query,res});draw();q.value='';cb.checked=false;statusText(status,'Response completed.');}catch(e){statusText(status,e.message,true);}finally{submit.disabled=false;}});}
async function renderSettings(){const node=clear($('settings-content')),p=panel('Model configuration','Credentials are read from the server environment, never entered into browser storage.');node.append(p);try{provider=await api('/api/workspace/settings');kv(p,'Provider',provider.provider);kv(p,'Model',provider.model);kv(p,'API key',provider.key_configured?'Configured':'Not configured');kv(p,'SDK',provider.sdk_installed?'Installed':'Not installed');p.append(note('This is configuration status, not a successful provider-call test. The header checks the local server separately. Keep your existing provider configuration and restart the server after changing environment variables.'),el('pre','detail-code','python -m uvicorn app.web_api:app --host 127.0.0.1 --port 8000'),note('Provider requests require your consent. Check your provider account for availability and usage limits.'));}catch(e){p.append(note(e.message));}const data=panel('Data sources','Install public logs or import your own bounded log window.');for(const d of state.catalog){data.append(append(el('div','case-row'),append(el('div','row-head'),el('strong','',d.label),tag(d.state.replaceAll('_',' '))),append(el('div','action-row'),button('Open',async()=>{if(await selectDataset(d.id))showView('overview');}),...(['openstack','linux'].includes(d.id)&&d.state!=='verified_raw'?[button('Download & verify',async()=>{await selectDataset(d.id);await downloadSample(d.id);renderSettings();})]:[]))));}data.append(button('Import log file',openImport,'button primary'));node.append(data);const sources=panel('Incident dataset library','Use telemetry for evaluation; use postmortems for narrative case studies.');for(const [name,url,desc] of [['RCAEval','https://huggingface.co/datasets/phamquiluan/RCAEval','735 controlled fault-injection cases. RE2/RE3 contain logs; ground truth kept separate.'],['LogHub','https://github.com/logpai/loghub','Public system logs including historical Linux, OpenStack and anomaly-labeled HDFS.'],['RCAEval archives','https://zenodo.org/records/14590730','Original benchmark archives.'],['Public postmortems','https://github.com/danluu/post-mortems','Production outage write-ups; usually not raw telemetry.']]){const a=el('a','',name+' ↗');a.href=url;a.target='_blank';a.rel='noreferrer';sources.append(append(el('div','case-row'),a,el('p','case-meta',desc)));}sources.append(el('pre','detail-code','python -m pip install huggingface-hub pyarrow\npython -m scripts.download_rcaeval_index\npython -m scripts.download_rcaeval_case\npython -m scripts.prepare_rcaeval_pilot --before-seconds 30 --after-seconds 30'),note('After preparation, refresh the dataset catalog. The workspace accepts at most 2,000 lines / 2 MiB; shorten the window if needed.'));node.append(sources);}
function renderBenchmarkDetails(node,data){const compare=panel('Verified run comparison','Compare like-for-like metrics only within a selected dataset classification.');const kind=options([['','All dataset types'],...Array.from(new Set(data.experiments.map(e=>e.dataset_type))).map(v=>[v,v])]);const metricSelect=options([['top_1_accuracy','Top-1 accuracy'],['mean_reciprocal_rank','Mean reciprocal rank']]);const bars=el('div');const draw=()=>{clear(bars);const runs=data.experiments.filter(e=>e.verified&&(!kind.value||e.dataset_type===kind.value)&&Number.isFinite(e.metrics[metricSelect.value]));if(!runs.length){empty(bars,'No verified comparable scores','Unverified results are excluded. Run and verify benchmark experiments before comparing.');return;}for(const e of runs){const track=el('div','rank-track'),fill=el('span');fill.style.width=`${Math.max(0,Math.min(1,e.metrics[metricSelect.value]))*100}%`;track.append(fill);bars.append(append(el('div','evidence-row'),append(el('div','row-head'),el('strong','',e.id),tag(e.dataset_type)),track,el('p','case-meta',Number(e.metrics[metricSelect.value]).toFixed(3))));}};kind.addEventListener('change',draw);metricSelect.addEventListener('change',draw);compare.append(append(el('div','toolbar'),kind,metricSelect),bars);draw();node.append(compare);const p=panel('Baseline & ablation registry','Registered methods, not automatically executed experiments.');for(const [k,v] of Object.entries(data.baselines||{}))kv(p,k,v);for(const [k,v] of Object.entries(data.ablations||{}))kv(p,k,v.description||JSON.stringify(v));node.append(p);const robustness=panel('Robustness & performance','Only integrity-verified benchmark results are shown as measurements.');for(const r of data.robustness||[])kv(robustness,r.id,r.verified?`${r.passed} / ${r.total} passed (${r.synthetic?'synthetic':'dataset type as recorded'})`:'Unverified — withheld');for(const r of data.performance||[])kv(robustness,r.id,r.verified?JSON.stringify(r.benchmark):'Unverified — withheld');node.append(robustness);}
function drawTopology(){const canvas=clear($('topology-canvas')),controls=clear($('topology-controls'));const d=state.data;if(!d)return;const deps=d.report.dependencies||[];const services=[...new Set([...(d.report.data_quality?.services||[]),...deps.flatMap(x=>[x.consumer,x.provider])])];if(!services.length){empty(canvas,'No observed services','Import logs containing service identifiers.');return;}const shown=services.slice(0,30);const svg=svgNode('svg',{viewBox:'0 0 760 420',role:'img','aria-label':'Service dependency topology'});const defs=svgNode('defs');const marker=svgNode('marker',{id:'arrowhead',markerWidth:7,markerHeight:7,refX:6,refY:3,orient:'auto'});marker.append(svgNode('path',{d:'M0 0 L6 3 L0 6 Z',fill:'#9aa8bd'}));defs.append(marker);svg.append(defs);const group=svgNode('g');svg.append(group);const pts={};shown.forEach((s,i)=>{const angle=2*Math.PI*i/shown.length-Math.PI/2;pts[s]=shown.length===1?[380,210]:[380+Math.cos(angle)*265,210+Math.sin(angle)*155];});for(const edge of deps){if(!pts[edge.consumer]||!pts[edge.provider])continue;const [x1,y1]=pts[edge.consumer],[x2,y2]=pts[edge.provider];const dx=x2-x1,dy=y2-y1,len=Math.hypot(dx,dy)||1;const line=svgNode('line',{x1:x1+dx/len*35,y1:y1+dy/len*20,x2:x2-dx/len*45,y2:y2-dy/len*22,stroke:'#9aa8bd','stroke-width':1.5,'marker-end':'url(#arrowhead)'});const title=svgNode('title');title.textContent=`${edge.consumer} → ${edge.provider}: ${edge.observation_count} observations`;line.append(title);group.append(line);}const detail=el('p','work-note','Select a service to inspect its records. Scroll or drag to explore.');for(const svc of shown){const [x,y]=pts[svc],g=svgNode('g',{tabindex:0,role:'button','aria-label':`Explore ${svc}`,style:'cursor:pointer'});const alert=!!d.report.service_onset_features?.[svc];g.append(svgNode('rect',{x:x-59,y:y-18,width:118,height:36,rx:9,fill:alert?'#fff4e4':'#fff',stroke:alert?'#e4b973':'#cad7e7','stroke-width':1.4}));const text=svgNode('text',{x,y:y+4,'text-anchor':'middle','font-size':11,fill:'#29384b','font-family':'Segoe UI, sans-serif'});text.textContent=svc.length>17?svc.slice(0,15)+'…':svc;g.append(text);const title=svgNode('title');title.textContent=svc;g.append(title);const select=()=>{detail.textContent=`${svc} · ${d.raw_available?d.events.filter(e=>e.service===svc).length+' observed events':'archived service name'} · ${deps.filter(e=>e.consumer===svc||e.provider===svc).length} inferred links`;open.disabled=!d.raw_available;open.onclick=()=>{showView('logs');$('service-filter').value=svc;state.page=0;renderLogs();};};g.addEventListener('click',select);g.addEventListener('keydown',e=>{if(e.key==='Enter')select();});group.append(g);}let zoom=1,x=0,y=0,drag=null;const transform=()=>group.setAttribute('transform',`translate(${x} ${y}) translate(380 210) scale(${zoom}) translate(-380 -210)`);const adjust=amount=>{zoom=Math.max(.5,Math.min(3,zoom*amount));transform();};const open=el('button','button secondary small','Open service logs');open.disabled=true;controls.append(button('−',()=>adjust(.8)),button('+',()=>adjust(1.25)),button('Reset view',()=>{zoom=1;x=y=0;transform();}),open,tag(`${shown.length}/${services.length} services`));svg.addEventListener('wheel',e=>{e.preventDefault();adjust(e.deltaY<0?1.1:.9);},{passive:false});svg.addEventListener('pointerdown',e=>{if(e.target.closest('g[role=button]'))return;drag=[e.clientX,e.clientY];svg.setPointerCapture(e.pointerId);});svg.addEventListener('pointermove',e=>{if(!drag)return;const ratio=760/svg.getBoundingClientRect().width;x+=(e.clientX-drag[0])*ratio;y+=(e.clientY-drag[1])*ratio;drag=[e.clientX,e.clientY];transform();});svg.addEventListener('pointerup',()=>drag=null);svg.addEventListener('pointercancel',()=>drag=null);canvas.append(svg,detail);}
function advancedMatch(e){if(!queryMatches(e))return false;const from=$('date-from').value,to=$('date-to').value,exclude=$('exclude').value.trim().toLowerCase(),time=Date.parse(e.timestamp_iso);return (!from||Number.isFinite(time)&&time>=Date.parse(from+'Z'))&&(!to||Number.isFinite(time)&&time<=Date.parse(to+'Z'))&&(!exclude||!`${e.message||''} ${e.raw||''}`.toLowerCase().includes(exclude));}
for(const id of ['date-from','date-to','exclude','rows-per-page'])$(id).addEventListener(id==='exclude'?'input':'change',()=>{state.page=0;state.pageSize=Number($('rows-per-page').value);renderLogs();});
$('quick-search').addEventListener('click',()=>{showView('logs');$('search').focus();});document.addEventListener('keydown',e=>{if(e.key==='/'&&!e.target.matches('input,textarea,select')&&!document.querySelector('dialog[open]')){e.preventDefault();showView('logs');$('search').focus();}});
function workspaceView(view){if(view==='incidents')renderIncidents();if(view==='investigation')renderInvestigation();if(view==='rca')renderRca();if(view==='assistant')renderAssistant();if(view==='settings')renderSettings();if(view==='evidence')drawTopology();}
function workspaceRefresh(){const identity=[fingerprint(),state.data?.dataset_id,state.data?.events[0]?.source_file].join('|');if(currentFingerprint!==identity){currentFingerprint=identity;retrieval=[];retrievalQuery='';chats=[];}if(state.view!=='evaluation')workspaceView(state.view);drawTopology();}
persist();

let queryRules=[], queryMode='all';
function queryMatches(ev){const rules=queryRules.filter(r=>r.text.trim());if(!rules.length)return true;const checks=rules.map(r=>{const raw=r.field==='attributes'?JSON.stringify(ev.attributes||{}):String(ev[r.field]||'');const actual=raw.toLowerCase(),wanted=r.text.trim().toLowerCase();return r.op==='equals'?actual===wanted:r.op==='not_contains'?!actual.includes(wanted):actual.includes(wanted);});return queryMode==='all'?checks.every(Boolean):checks.some(Boolean);}
function resetQueryBuilder(){queryRules=[];queryMode='all';drawQueryBuilder();}
function drawQueryBuilder(){const node=clear($('query-controls'));const mode=options([['all','Match ALL conditions (AND)'],['any','Match ANY condition (OR)']],queryMode);mode.addEventListener('change',()=>{queryMode=mode.value;state.page=0;renderLogs();});node.append(append(el('div','toolbar'),mode,button('+ Add condition',()=>{if(queryRules.length>=6){toast('Maximum 6 conditions.');return;}queryRules.push({field:'message',op:'contains',text:''});drawQueryBuilder();})));for(const rule of queryRules){const a=options([['message','Message'],['service','Service'],['severity','Severity'],['event_id','Event ID'],['attributes','Attributes'],['template','Template']],rule.field),b=options([['contains','contains'],['equals','equals'],['not_contains','does not contain']],rule.op),c=input('text','Value');c.value=rule.text;const apply=()=>{rule.field=a.value;rule.op=b.value;rule.text=c.value;state.page=0;renderLogs();};a.addEventListener('change',apply);b.addEventListener('change',apply);c.addEventListener('input',apply);node.append(append(el('div','toolbar query-rule'),a,b,c,button('Remove',()=>{queryRules=queryRules.filter(r=>r!==rule);drawQueryBuilder();state.page=0;renderLogs();})));}}
drawQueryBuilder();
