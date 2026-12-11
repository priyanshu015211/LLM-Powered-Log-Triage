/* Interactive, source-derived charts. No chart data is fabricated or interpolated.
   Load after app.js and workspace.js. Existing archived/raw distinctions remain. */
(() => {
  'use strict';
  const originalTimeline = renderTimeline;
  const originalServices = renderServices;
  const originalEvidence = renderEvidence;
  const signalLevels = new Set(['WARN', 'WARNING', 'ERROR', 'CRITICAL', 'FATAL']);
  const palette = {INFO:'#5986df', WARN:'#d5a252', WARNING:'#d5a252', ERROR:'#d76e7e', CRITICAL:'#a25e89', FATAL:'#805685', DEBUG:'#8f9fb8', TRACE:'#6c9da5', UNKNOWN:'#b9bfcb'};
  let chartSequence = 0;
  const chartTime = ms => new Date(ms).toISOString().slice(11, 19);
  const chartDate = ms => new Date(ms).toISOString().slice(0, 10);
  const isSignal = event => signalLevels.has(event.severity);
  let topologyDataset = null, topologySelection = '';

  function accessibleAction(node, action) {
    node.addEventListener('click', action);
    node.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); action(); }
    });
  }

  function openLogs({severity = '', service = '', start = null, endExclusive = null, signalsOnly = false} = {}) {
    if (!state.data?.raw_available) return;
    resetFilters();
    showView('logs');
    if (severity) $('severity-filter').value = severity;
    if (service) $('service-filter').value = service;
    if (signalsOnly && typeof queryRules !== 'undefined') {
      queryRules = [...new Set(state.data.events.filter(isSignal).map(event => event.severity))]
        .map(text => ({field: 'severity', op: 'equals', text}));
      // No matching level must mean zero records, not an unfiltered result.
      if (!queryRules.length) queryRules = [{field:'severity', op:'equals', text:'__NO_SIGNAL_LEVEL__'}];
      queryMode = 'any';
      drawQueryBuilder();
      $('query-builder').open = true;
    }
    if (start !== null && endExclusive !== null) {
      $('date-from').step = $('date-to').step = '0.001';
      $('date-from').value = new Date(start).toISOString().slice(0, -1);
      $('date-to').value = new Date(endExclusive - 1).toISOString().slice(0, -1);
    }
    state.page = 0;
    renderLogs();
    $('workspace-content').scrollIntoView({block:'start'});
  }

  function renderSeverityChart(report) {
    const host = clear($('severity-chart'));
    host.className = 'severity-layout chart-severity';
    const values = Object.entries(report.severity_counts || {})
      .map(([name, count]) => [level(name), Number(count)])
      .filter(([, count]) => Number.isFinite(count) && count > 0)
      .sort((a, b) => b[1] - a[1]);
    const total = values.reduce((sum, [, count]) => sum + count, 0);
    if (!total) { empty(host, 'No parsed events', 'Severity distribution requires parsed log levels.'); return; }
    const ring = el('div', 'chart-ring');
    const drawing = svg('svg', {viewBox:'0 0 220 220', class:'chart-ring-svg', role:'img', 'aria-label': values.map(([name,count]) => `${name}: ${count}`).join(', ')});
    const radius = 82, circumference = 2 * Math.PI * radius;
    drawing.append(svg('circle', {cx:110, cy:110, r:radius, fill:'none', stroke:'#edf0f5', 'stroke-width':18}));
    const center = append(el('div', 'chart-ring-center'), el('strong', '', num(total)), el('span', '', 'parsed events'));
    const chartLegend = el('div', 'chart-legend');
    let offset = 0;
    const arcs = [];
    function highlight(name, count) {
      center.firstChild.textContent = name ? num(count) : num(total);
      center.lastChild.textContent = name ? name.toLowerCase() + ' events' : 'parsed events';
      for (const [arc, arcName] of arcs) arc.classList.toggle('chart-dim', !!name && arcName !== name);
    }
    for (const [name, count] of values) {
      const length = count / total * circumference;
      const arc = svg('circle', {cx:110, cy:110, r:radius, fill:'none', stroke:palette[name] || palette.UNKNOWN,
        'stroke-width':18, 'stroke-dasharray':`${length} ${circumference - length}`, 'stroke-dashoffset':-offset,
        transform:'rotate(-90 110 110)', class:'chart-ring-segment'});
      const title = svg('title'); title.textContent = `${name}: ${num(count)} (${percent(count / total)})`; arc.append(title);
      arc.addEventListener('pointerenter', () => highlight(name, count));
      arc.addEventListener('pointerleave', () => highlight(null));
      arc.addEventListener('click', () => openLogs({severity:name}));
      drawing.append(arc); arcs.push([arc, name]); offset += length;
      const item = button('', () => openLogs({severity:name}), 'chart-level-button');
      item.dataset.level = name;
      item.disabled = !state.data?.raw_available;
      item.setAttribute('aria-label', `${num(count)} ${name} events, ${percent(count / total)}. ${item.disabled ? 'Raw logs are required to inspect them.' : 'Open matching logs.'}`);
      const dot = el('i', 'chart-dot'); dot.style.background = palette[name] || palette.UNKNOWN;
      append(item, dot, el('span', 'chart-level-name', name === 'UNKNOWN' ? 'Unknown' : name), el('b', '', num(count)), el('span', 'chart-percentage', percent(count / total)));
      item.addEventListener('pointerenter', () => highlight(name, count));
      item.addEventListener('pointerleave', () => highlight(null));
      item.addEventListener('focus', () => highlight(name, count));
      item.addEventListener('blur', () => highlight(null));
      chartLegend.append(item);
    }
    const signalCount = values.filter(([name]) => signalLevels.has(name)).reduce((sum, [,count]) => sum + count, 0);
    chartLegend.append(append(el('div', 'chart-summary-line'), el('span', '', 'Warning / error share'), el('strong', '', percent(signalCount / total))));
    ring.append(drawing, center);
    host.append(ring, chartLegend);
    host.append(el('p', 'chart-footnote', state.data?.raw_available ? 'Select a level to inspect its logs.' : 'Archived counts. Raw logs are required for drilldown.'));
  }

  function buildActivityBins(data) {
    const points = data.events.map(event => ({time:Date.parse(event.timestamp_iso), signal:isSignal(event)}))
      .filter(point => Number.isFinite(point.time));
    if (!points.length) return [];
    const minimum = Math.min(...points.map(point => point.time));
    const maximum = Math.max(...points.map(point => point.time));
    const desired = Math.min(36, Math.max(1, Math.ceil(Math.sqrt(points.length) * 1.8)));
    const start = Math.floor(minimum / 1000) * 1000;
    const width = Math.max(1000, Math.ceil((maximum - start + 1) / desired / 1000) * 1000);
    const count = Math.max(1, Math.ceil((maximum - start + 1) / width));
    const bins = Array.from({length:count}, (_, index) => ({start:start + index * width, endExclusive:start + (index + 1) * width, all:0, signals:0}));
    for (const point of points) {
      const bin = bins[Math.min(bins.length - 1, Math.floor((point.time - start) / width))];
      bin.all += 1; if (point.signal) bin.signals += 1;
    }
    return bins;
  }

  function renderActivity(data) {
    if (!data.raw_available) { originalTimeline(data); return; }
    const host = clear($('timeline'));
    host.classList.add('chart-activity');
    const bins = buildActivityBins(data);
    if (!bins.length) { empty(host, 'No usable timestamps', 'Records without usable timestamps cannot appear on this chart.'); return; }
    const total = bins.reduce((sum, bin) => sum + bin.all, 0);
    const signals = bins.reduce((sum, bin) => sum + bin.signals, 0);
    const binSeconds = (bins[0].endExclusive - bins[0].start) / 1000;
    const binLabel = binSeconds >= 60 && binSeconds % 60 === 0 ? `${binSeconds / 60} min` : `${num(binSeconds)} sec`;
    $('timeline-caption').textContent = `Observed volume in ${binLabel} bins · UTC`;
    let mode = 'all';
    const header = el('div', 'chart-activity-head');
    const stat = append(el('div', 'chart-head-stat'), el('strong', '', num(total)), el('span', '', 'timestamped events'));
    const segmented = el('div', 'chart-segmented'); segmented.setAttribute('role', 'group'); segmented.setAttribute('aria-label', 'Activity chart series');
    const plot = el('div', 'chart-plot');
    const tooltip = el('div', 'chart-tooltip'); tooltip.id = 'chart-tooltip'; tooltip.setAttribute('aria-live', 'polite');
    const defaultHint = () => `${num(total)} timestamped events · ${num(signals)} warning/error signals · select a bin to inspect`;
    tooltip.textContent = defaultHint();
    const buttons = [['all', 'All events'], ['signals', 'Signals']].map(([key,label]) => {
      const control = button(label, () => { mode = key; draw(); }, 'chart-segment');
      control.id = `chart-mode-${key}`; control.dataset.mode = key; segmented.append(control); return [key, control];
    });
    header.append(stat, segmented); host.append(header, plot, tooltip);
    const dates = el('div', 'chart-axis-footer');
    dates.append(el('span', '', `${chartDate(bins[0].start)} · ${chartTime(bins[0].start)}`), el('span', '', `${chartDate(bins.at(-1).endExclusive - 1)} · ${chartTime(bins.at(-1).endExclusive - 1)}`));
    host.append(dates);
    function draw() {
      clear(plot);
      tooltip.textContent = defaultHint();
      stat.firstChild.textContent = num(mode === 'all' ? total : signals);
      stat.lastChild.textContent = mode === 'all' ? 'timestamped events' : 'warning / error signals';
      for (const [key, control] of buttons) control.setAttribute('aria-pressed', String(mode === key));
      const width = 760, height = 250, left = 38, right = 11, top = 18, baseline = 213, plotWidth = width - left - right;
      const peak = Math.max(1, ...bins.map(bin => bin[mode]));
      const roughStep = peak / 4, order = 10 ** Math.floor(Math.log10(roughStep || 1));
      const tickStep = Math.max(1, Math.ceil(roughStep / order) * order), yMax = tickStep * 4;
      const step = plotWidth / bins.length;
      const y = value => baseline - value / yMax * (baseline - top);
      const drawing = svg('svg', {viewBox:`0 0 ${width} ${height}`, class:'chart-activity-svg', role:'group', 'aria-label':`${mode === 'all' ? 'Event volume' : 'Warning and error volume'} in ${bins.length} equal ${binLabel} bins. Use Tab or arrow keys to explore; Enter opens matching logs.`});
      const id = `chart-fill-${++chartSequence}`;
      const definitions = svg('defs');
      const gradient = svg('linearGradient', {id, x1:0, x2:0, y1:0, y2:1});
      gradient.append(svg('stop', {offset:'0%', 'stop-color':mode === 'all' ? '#6497e6' : '#dc9c64', 'stop-opacity':'.28'}), svg('stop', {offset:'100%', 'stop-color':mode === 'all' ? '#6497e6' : '#dc9c64', 'stop-opacity':'.025'}));
      definitions.append(gradient); drawing.append(definitions);
      for (let tick = 0; tick <= 4; tick++) {
        const value = tick * tickStep;
        drawing.append(svg('line', {x1:left, x2:width-right, y1:y(value), y2:y(value), class:'chart-grid-line'}));
        const text = svg('text', {x:left-12, y:y(value)+4, 'text-anchor':'end', class:'chart-axis-label'}); text.textContent = num(value); drawing.append(text);
      }
      // A step plot retains each bin's actual count; there are no spline overshoots.
      let line = `M${left},${y(bins[0][mode])}`;
      for (let index = 0; index < bins.length; index++) {
        if (index) line += `V${y(bins[index][mode])}`;
        line += `H${left + (index + 1) * step}`;
      }
      drawing.append(svg('path', {d:`${line}V${baseline}H${left}Z`, fill:`url(#${id})`, stroke:'none'}));
      drawing.append(svg('path', {d:line, fill:'none', stroke:mode === 'all' ? '#5b87c9' : '#c58b54', 'stroke-width':2.4, 'stroke-linejoin':'round', 'stroke-linecap':'round', class:'chart-volume-line'}));
      if (mode === 'all' && signals) {
        for (let index = 0; index < bins.length; index++) {
          const bin = bins[index];
          if (!bin.signals) continue;
          drawing.append(svg('rect', {x:left + index*step + step*.22, y:y(bin.signals), width:step*.56, height:baseline-y(bin.signals), rx:Math.min(3,step*.15), fill:'#dba165', opacity:'.8', class:'chart-signal-bar'}));
        }
      }
      const marker = svg('line', {x1:left, x2:left, y1:top, y2:baseline, class:'chart-crosshair', visibility:'hidden'});
      const point = svg('circle', {cx:left, cy:baseline, r:4, fill:mode === 'all' ? '#4f7fbc' : '#b27b42', stroke:'white', 'stroke-width':2, visibility:'hidden'});
      drawing.append(marker, point);
      const targets = [];
      for (let index = 0; index < bins.length; index++) {
        const bin = bins[index];
        const zone = svg('rect', {x:left + index*step, y:top, width:step, height:baseline-top, fill:'transparent', class:'chart-bin', tabindex:index === 0 ? 0 : -1, role:'button',
          'data-bin-start':bin.start, 'data-bin-end-exclusive':bin.endExclusive, 'data-bin-count':bin.all, 'data-bin-signals':bin.signals,
          'aria-label':`${chartTime(bin.start)} to before ${chartTime(bin.endExclusive)} UTC: ${num(bin.all)} events and ${num(bin.signals)} signals. Open ${mode === 'all' ? 'all events' : 'signals'} in this bin.`});
        const describe = () => {
          const x = left + (index + .5)*step;
          marker.setAttribute('x1', x); marker.setAttribute('x2', x); marker.setAttribute('visibility','visible');
          point.setAttribute('cx', x); point.setAttribute('cy', y(bin[mode])); point.setAttribute('visibility','visible');
          tooltip.textContent = `${chartTime(bin.start)}–${chartTime(bin.endExclusive)} UTC · ${num(bin.all)} events · ${num(bin.signals)} signals`;
          for (const target of targets) target.setAttribute('tabindex', target === zone ? '0' : '-1');
        };
        const reset = () => { marker.setAttribute('visibility','hidden'); point.setAttribute('visibility','hidden'); tooltip.textContent = defaultHint(); };
        zone.addEventListener('pointerenter', describe); zone.addEventListener('focus', describe);
        zone.addEventListener('pointerleave', reset); zone.addEventListener('blur', reset);
        accessibleAction(zone, () => openLogs({start:bin.start, endExclusive:bin.endExclusive, signalsOnly:mode === 'signals'}));
        zone.addEventListener('keydown', event => {
          let next;
          if (event.key === 'ArrowRight') next = (index + 1) % bins.length;
          if (event.key === 'ArrowLeft') next = (index - 1 + bins.length) % bins.length;
          if (event.key === 'Home') next = 0;
          if (event.key === 'End') next = bins.length - 1;
          if (next !== undefined) { event.preventDefault(); targets[next].focus(); }
        });
        targets.push(zone); drawing.append(zone);
      }
      for (const index of [...new Set([0, Math.floor(bins.length/2), bins.length-1])]) {
        const anchor = index === 0 ? 'start' : index === bins.length - 1 ? 'end' : 'middle';
        const x = index === 0 ? left : index === bins.length - 1 ? width - right : left + (index + .5) * step;
        const text = svg('text', {x, y:237, 'text-anchor':anchor, class:'chart-axis-label'}); text.textContent = chartTime(bins[index].start); drawing.append(text);
      }
      plot.append(drawing);
      const legend = el('div', 'chart-plot-legend');
      legend.append(append(el('span'), el('i', mode === 'all' ? 'chart-key blue' : 'chart-key amber'), document.createTextNode(mode === 'all' ? 'All events' : 'Warning / error signals')));
      if (mode === 'all') legend.append(append(el('span'), el('i', 'chart-key amber'), document.createTextNode('Warning / error signals (subset)')));
      plot.append(legend);
    }
    draw();
  }

  function renderServiceRanking(data) {
    if (!data.raw_available) { originalServices(data); return; }
    const host = clear($('services')); host.classList.add('chart-services');
    const counts = new Map();
    for (const event of data.events) {
      const name = event.service || 'Unknown';
      if (!counts.has(name)) counts.set(name, {all:0, signals:0});
      counts.get(name).all += 1; if (isSignal(event)) counts.get(name).signals += 1;
    }
    const values = [...counts].sort((a,b) => b[1].all - a[1].all || a[0].localeCompare(b[0]));
    $('services-caption').textContent = `${num(values.length)} services · select a row to inspect`;
    if (!values.length) { empty(host, 'No services recorded', 'No parsed events are available.'); return; }
    let expanded = false;
    const rows = el('div', 'chart-service-rows'); host.append(rows);
    const more = button('', () => { expanded = !expanded; draw(); }, 'chart-show-more');
    more.id = 'chart-services-more';
    if (values.length > 6) host.append(more);
    function draw() {
      clear(rows);
      const maximum = values[0][1].all;
      for (const [index, [name, counts]] of (expanded ? values : values.slice(0,6)).entries()) {
        const row = button('', () => openLogs({service:name}), 'chart-service-button'); row.dataset.service = name;
        row.setAttribute('aria-label', `${name}: ${num(counts.all)} events, ${num(counts.signals)} warning/error signals. Open service logs.`);
        const rank = el('span','chart-service-rank', String(index + 1).padStart(2,'0'));
        const body = el('span','chart-service-body');
        body.append(append(el('span','chart-service-top'), el('strong','',name), el('b','',num(counts.all))));
        const track = el('span','chart-service-track');
        const volume = el('span','chart-service-volume'); volume.style.width = `${counts.all / maximum * 100}%`;
        const signal = el('span','chart-service-signals'); signal.style.width = `${counts.signals / maximum * 100}%`;
        track.append(volume, signal);
        body.append(track, append(el('span','chart-service-meta'), el('span','',percent(counts.all / data.events.length) + ' of events'), el('span',counts.signals ? 'chart-has-signals' : '',`${num(counts.signals)} signals`)));
        const arrow = svg('svg', {viewBox:'0 0 24 24', width:14, height:14, 'aria-hidden':'true'});
        arrow.append(svg('path', {d:'M6 18L18 6 M6 6h12v12', fill:'none', stroke:'currentColor', 'stroke-width':1.5, 'stroke-linecap':'round', 'stroke-linejoin':'round'}));
        row.append(rank, body, append(el('span','chart-service-arrow'), arrow)); rows.append(row);
      }
      more.textContent = expanded ? 'Show top 6 services' : `Show all ${num(values.length)} services`;
      more.setAttribute('aria-expanded', String(expanded));
    }
    draw();
  }

  function provenanceLabel(source) {
    const labels = {
      inferred_from_request_flow: 'Request-flow heuristic',
      inferred_from_log_messages: 'Log-message heuristic',
      trace_parent_child_call: 'Trace parent / child',
      configured_dependency_map: 'Configured dependency map'
    };
    return labels[source] || (source ? String(source).replaceAll('_', ' ') : 'Provenance not recorded');
  }

  function serviceChain(names) {
    const chain = el('div', 'chart-evidence-chain');
    for (const [index, name] of names.entries()) {
      if (index) { const arrow = el('span', 'chart-chain-arrow', '→'); arrow.setAttribute('aria-hidden', 'true'); chain.append(arrow); }
      chain.append(el('span', 'chart-chain-service', value(name)));
    }
    chain.setAttribute('aria-label', names.map(value).join(' to '));
    return chain;
  }

  function rawDisclosure(record, label) {
    const disclosure = el('details', 'chart-record-details');
    disclosure.append(el('summary', '', label));
    disclosure.addEventListener('toggle', () => {
      if (disclosure.open && !disclosure.querySelector('pre')) disclosure.append(el('pre', 'detail-code', JSON.stringify(record, null, 2)));
    });
    return disclosure;
  }

  function renderCompactEvidence(data) {
    // Keep ingestion quality, warnings, onset table and graph counters intact.
    originalEvidence(data);
    const report = data.report;
    const dependencyMetric = $('graph-metrics').children[2]?.querySelector('.metric-note');
    if (dependencyMetric) dependencyMetric.textContent = 'Recorded edge provenance';
    const graph = clear($('graph')); graph.classList.add('chart-relationship-list');
    const dependencies = report.dependencies || [];
    if (report.dependency_note) graph.append(el('p', 'chart-footnote', report.dependency_note));
    if (report.graph_error) graph.append(el('p', 'notice warning', report.graph_error));
    if (!dependencies.length) {
      graph.append(append(el('div', 'chart-evidence-empty'), el('strong', '', 'No recorded service links'), el('p', '', 'No qualifying dependency evidence was found. The observed services remain available in the graph.')));
    } else {
      const header = append(el('div', 'chart-evidence-heading'), el('strong', '', 'Recorded link details'), el('span', '', `${num(dependencies.length)} relationships`));
      const rows = el('div', 'chart-relationship-rows');
      const more = button('', () => { expanded = !expanded; drawRelationships(); }, 'chart-show-more');
      more.id = 'chart-relationships-more';
      let expanded = false;
      graph.append(header, rows);
      if (dependencies.length > 6) graph.append(more);
      function drawRelationships() {
        clear(rows);
        for (const [index, edge] of (expanded ? dependencies : dependencies.slice(0, 6)).entries()) {
          const row = el('div', 'chart-relationship-row');
          row.dataset.relationshipIndex = index;
          row.append(serviceChain([edge.consumer, edge.provider]), append(el('div', 'chart-relationship-meta'), el('span', '', provenanceLabel(edge.source)), el('span', '', `${num(edge.observation_count)} observations`)));
          row.append(rawDisclosure(edge, 'Provenance record'));
          rows.append(row);
        }
        more.textContent = expanded ? 'Show first 6 relationships' : `Show all ${num(dependencies.length)} relationships`;
        more.setAttribute('aria-expanded', String(expanded));
      }
      drawRelationships();
    }

    // Archived and empty states keep their existing explanation and never invent paths.
    if (!data.raw_available || report.graph_error || !data.paths?.length) return;
    const host = clear($('paths')); host.classList.add('chart-path-list');
    const eventsById = new Map(data.events.map(event => [event.event_id, event]));
    const header = el('div', 'chart-evidence-heading');
    const countLabel = el('strong');
    header.append(countLabel, el('span', '', 'Analysis order · candidates, not confirmed propagation'));
    const rows = el('div', 'chart-path-rows');
    const more = button('', () => { expanded = !expanded; drawPaths(); }, 'chart-show-more');
    more.id = 'chart-paths-more';
    const footer = el('div', 'chart-path-footer');
    let expanded = false;
    host.append(header, rows, footer);
    if (data.paths.length > 6) footer.append(more);
    footer.append(button('Export all evidence', exportData, 'button secondary small'));
    footer.append(el('p', 'chart-footnote', 'Source and target open the original log records. The export includes every candidate path and its recorded provenance.'));
    function eventLink(id, label) {
      const event = eventsById.get(id);
      const control = button(label, () => { if (event) openEvent(event); }, 'chart-event-link');
      control.dataset.eventId = value(id);
      control.disabled = !event;
      control.title = event ? value(id) : `${label} is not available in this raw window.`;
      control.setAttribute('aria-label', `${label}: ${value(id)}${event ? '. Inspect log record.' : '. Record not available.'}`);
      return control;
    }
    function drawPaths() {
      clear(rows);
      const visible = data.paths.slice(0, expanded ? 12 : 6);
      countLabel.textContent = `${num(visible.length)} of ${num(data.paths.length)} candidate paths`;
      for (const [index, path] of visible.entries()) {
        const card = el('article', 'chart-path-card'); card.dataset.pathIndex = index;
        card.dataset.sourceEvent = value(path.source_event); card.dataset.targetEvent = value(path.target_event);
        const elapsed = path.time_delta_seconds;
        const elapsedLabel = elapsed !== null && elapsed !== undefined && Number.isFinite(Number(elapsed)) ? `${String(elapsed)} s between events` : 'Event interval unavailable';
        const title = append(el('div', 'chart-path-title'), el('span', '', `Path ${String(index + 1).padStart(2, '0')}`), el('span', 'chart-path-badge', 'Candidate'));
        const chain = Array.isArray(path.dependency_path) && path.dependency_path.length ? path.dependency_path : [path.source_service, path.target_service];
        card.append(title, serviceChain(chain), append(el('div', 'chart-path-meta'), el('span', '', elapsedLabel), el('span', '', `${num(path.hop_count)} ${Number(path.hop_count) === 1 ? 'hop' : 'hops'}`)));
        const sources = [...new Set((path.dependency_provenance || []).map(edge => provenanceLabel(edge.source)))];
        if (sources.length) card.append(el('p', 'chart-path-provenance', sources.join(' · ')));
        const actions = append(el('div', 'chart-path-actions'), eventLink(path.source_event, 'Source event'), el('span', 'chart-chain-arrow', '→'), eventLink(path.target_event, 'Target event'));
        card.append(actions, rawDisclosure(path, 'Path evidence record'));
        rows.append(card);
      }
      more.textContent = expanded ? 'Show first 6 paths' : `Show ${Math.min(6, data.paths.length - 6)} more paths`;
      more.setAttribute('aria-expanded', String(expanded));
    }
    drawPaths();
  }

  function renderServiceTopology() {
    const host = clear($('topology-canvas')), controls = clear($('topology-controls'));
    host.classList.add('chart-topology'); controls.classList.add('chart-topology-controls');
    const data = state.data;
    if (!data) return;
    if (topologyDataset !== data) { topologyDataset = data; topologySelection = ''; }
    const dependencies = data.report.dependencies || [];
    const allServices = [...new Set([...(data.report.data_quality?.services || []), ...dependencies.flatMap(edge => [edge.consumer,edge.provider])])].filter(name => typeof name === 'string').sort();
    const services = allServices.slice(0,30);
    const sourceTypes = [...new Set(dependencies.map(edge => edge.source))];
    const label = !dependencies.length ? 'No recorded links' : sourceTypes.every(source => String(source).startsWith('inferred_')) ? 'Heuristic links' : sourceTypes.every(source => source === 'trace_parent_child_call') ? 'Trace-derived links' : sourceTypes.every(source => source === 'configured_dependency_map') ? 'Configured links' : 'Mixed provenance';
    if ($('relationship-provenance')) $('relationship-provenance').textContent = label;
    if (!services.length) { empty(host, 'No observed services', 'Import logs containing service identifiers.'); return; }
    const visible = new Set(services), edges = dependencies.filter(edge => visible.has(edge.consumer) && visible.has(edge.provider));
    const counts = new Map(services.map(name => [name, {events:0, signals:0}]));
    for (const event of data.events) if (counts.has(event.service)) { counts.get(event.service).events++; if (isSignal(event)) counts.get(event.service).signals++; }
    const incoming = new Map(services.map(name => [name,0]));
    const outgoing = new Map(services.map(name => [name,[]]));
    for (const edge of edges) { incoming.set(edge.provider,incoming.get(edge.provider)+1); outgoing.get(edge.consumer).push(edge.provider); }
    // Deterministic breadth-first arrangement, including cycles and disconnected nodes.
    // Columns are layout positions, not time or causal order.
    const tiers = new Map();
    const roots = services.filter(name => incoming.get(name) === 0).sort((a,b) => outgoing.get(b).length-outgoing.get(a).length || a.localeCompare(b));
    for (const first of [...roots,...services]) {
      if (tiers.has(first)) continue;
      tiers.set(first,0); const queue = [first];
      for (let index = 0; index < queue.length; index++) {
        const name = queue[index];
        for (const next of outgoing.get(name)) if (!tiers.has(next)) { tiers.set(next, Math.min(2,tiers.get(name)+1)); queue.push(next); }
      }
    }
    // A source without edges is an observed-service inventory, not a connected graph.
    if (!edges.length) services.forEach((name,index) => tiers.set(name,index%3));
    const columnCount = window.innerWidth <= 680 ? 1 : 3;
    const columns = Array.from({length:columnCount}, () => []);
    for (const name of services) columns[Math.min(columnCount - 1, tiers.get(name))].push(name);
    const rowCount = Math.max(...columns.map(column=>column.length));
    const width = columnCount === 1 ? 290 : 900, height = Math.max(290,rowCount*94+82), positions = new Map();
    for (let column = 0; column < columnCount; column++) columns[column].forEach((name,index) => positions.set(name,{x:(columnCount === 1 ? 22 : 35)+column*300,y:45+index*94+(rowCount-columns[column].length)*47}));
    const drawing = svg('svg',{viewBox:`0 0 ${width} ${height}`,class:'chart-topology-svg',role:'group','aria-label':`${num(services.length)} observed services and ${num(edges.length)} recorded directed relationships. Select a service to inspect it.`});
    drawing.style.aspectRatio = `${width}/${height}`;
    const identifier = `chart-arrow-${++chartSequence}`;
    const definitions = svg('defs'), marker = svg('marker',{id:identifier,viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:7,markerHeight:7,orient:'auto-start-reverse'});
    marker.append(svg('path',{d:'M1 1 L9 5 L1 9',fill:'none',stroke:'#a9b7ca','stroke-width':1.5,'stroke-linecap':'round','stroke-linejoin':'round'})); definitions.append(marker); drawing.append(definitions);
    const viewport = svg('g',{class:'chart-topology-viewport'}); drawing.append(viewport);
    const drawnEdges = [];
    for (const edge of edges) {
      const a=positions.get(edge.consumer),b=positions.get(edge.provider), forward=b.x>a.x;
      let path;
      if (edge.consumer === edge.provider) path=`M${a.x+208},${a.y+18} C${a.x+260},${a.y-45} ${a.x+260},${a.y+105} ${a.x+208},${a.y+54}`;
      else if (a.x === b.x) path=`M${a.x+208},${a.y+36} C${a.x+263},${a.y+36} ${b.x+263},${b.y+36} ${b.x+208},${b.y+36}`;
      else {
        const x1=forward?a.x+208:a.x,x2=forward?b.x:b.x+208,y1=a.y+36,y2=b.y+36;
        path=`M${x1},${y1} C${(x1+x2)/2},${y1} ${(x1+x2)/2},${y2} ${x2},${y2}`;
      }
      const line=svg('path',{d:path,fill:'none',class:'chart-topology-edge','marker-end':`url(#${identifier})`});
      const title=svg('title');title.textContent=`${edge.consumer} → ${edge.provider} · ${num(edge.observation_count)} observations · ${value(edge.source)}`;line.append(title);
      viewport.append(line);drawnEdges.push([line,edge]);
    }
    const detail = el('div','chart-service-detail'); detail.setAttribute('aria-live','polite');
    const open = button('Open service logs',()=>{},'button secondary small');open.disabled=true;
    const picker = el('select');picker.id='chart-service-select';picker.setAttribute('aria-label','Inspect a service in the graph');
    const prompt=el('option','','Inspect a service…');prompt.value='';picker.append(prompt);
    for(const name of services){const option=el('option','',name);option.value=name;picker.append(option);}
    const nodeElements = new Map();
    function selectService(name) {
      if(!positions.has(name))return;
      topologySelection=name;
      picker.value=name;
      for(const [service,node] of nodeElements){node.classList.toggle('selected',service===name);node.setAttribute('aria-pressed',String(service===name));}
      for(const [line,edge] of drawnEdges){line.classList.toggle('selected',edge.consumer===name||edge.provider===name);line.classList.toggle('muted',edge.consumer!==name&&edge.provider!==name);}
      clear(detail);
      const count=counts.get(name), related=dependencies.filter(edge=>edge.consumer===name||edge.provider===name);
      append(detail,append(el('div','chart-detail-heading'),el('strong','',name),el('span','',data.raw_available?`${num(count.events)} events · ${num(count.signals)} signals`:'Archived service name')),
        el('p','',`${num(related.length)} recorded ${related.length===1?'relationship':'relationships'} · ${data.is_synthetic?'synthetic observations':'see edge provenance'}`));
      if(related.length){const descriptions=el('div','chart-edge-details');for(const edge of related.slice(0,8))descriptions.append(el('span','',`${edge.consumer} → ${edge.provider} · ${value(edge.source).replaceAll('_',' ')}`));detail.append(descriptions);if(related.length>8)detail.append(el('p','',`${related.length-8} more relationships are listed below.`));}
      open.disabled=!data.raw_available;open.onclick=()=>openLogs({service:name});
    }
    for(const name of services){
      const position=positions.get(name),count=counts.get(name),hasSignals=count.signals>0||!!data.report.service_onset_features?.[name];
      const group=svg('g',{tabindex:0,role:'button','aria-label':`Inspect ${name}${data.raw_available?`: ${num(count.events)} events, ${num(count.signals)} signals`:''}`,'aria-pressed':'false','data-service':name,class:'chart-topology-node'});
      group.append(svg('rect',{x:position.x,y:position.y,width:208,height:72,rx:13,class:'chart-node-surface'}));
      group.append(svg('rect',{x:position.x+13,y:position.y+14,width:26,height:26,rx:8,class:hasSignals?'chart-node-icon warning':'chart-node-icon'}));
      const glyph=svg('path',{d:`M${position.x+20} ${position.y+22}h12 M${position.x+20} ${position.y+27}h12 M${position.x+20} ${position.y+32}h12`,class:'chart-node-glyph'});group.append(glyph);
      const nameText=svg('text',{x:position.x+48,y:position.y+28,class:'chart-node-title'});nameText.textContent=name.length>20?name.slice(0,18)+'…':name;
      const meta=svg('text',{x:position.x+14,y:position.y+56,class:'chart-node-meta'});meta.textContent=data.raw_available?`${num(count.events)} events  ·  ${num(count.signals)} signals`:'Archived service';
      const title=svg('title');title.textContent=name;group.append(nameText,meta,title);
      accessibleAction(group,()=>selectService(name));viewport.append(group);nodeElements.set(name,group);
    }
    let zoom=1, panX=0, panY=0, drag=null;
    const status=el('span','chart-zoom-label','100%');
    const transform=()=>{viewport.setAttribute('transform',`translate(${panX} ${panY}) translate(${width/2} ${height/2}) scale(${zoom}) translate(${-width/2} ${-height/2})`);status.textContent=`${Math.round(zoom*100)}%`;};
    const zoomBy=multiplier=>{zoom=Math.max(.5,Math.min(2.5,zoom*multiplier));transform();};
    const zoomOut=button('−',()=>zoomBy(.8),'button secondary small');zoomOut.setAttribute('aria-label','Zoom out service graph');
    const zoomIn=button('+',()=>zoomBy(1.25),'button secondary small');zoomIn.setAttribute('aria-label','Zoom in service graph');
    const fit=button('Reset view',()=>{zoom=1;panX=0;panY=0;transform();});
    controls.append(picker,open,append(el('div','chart-zoom-controls'),zoomOut,status,zoomIn,fit));
    picker.addEventListener('change',()=>selectService(picker.value));
    drawing.addEventListener('wheel',event=>{if(!event.ctrlKey&&!event.metaKey)return;event.preventDefault();zoomBy(event.deltaY<0?1.1:.9);},{passive:false});
    drawing.addEventListener('pointerdown',event=>{if(event.target.closest('.chart-topology-node'))return;drag=[event.clientX,event.clientY];drawing.setPointerCapture(event.pointerId);});
    drawing.addEventListener('pointermove',event=>{if(!drag)return;const scale=width/drawing.getBoundingClientRect().width;panX+=(event.clientX-drag[0])*scale;panY+=(event.clientY-drag[1])*scale;drag=[event.clientX,event.clientY];transform();});
    drawing.addEventListener('pointerup',()=>drag=null);drawing.addEventListener('pointercancel',()=>drag=null);
    const caption=el('div','chart-topology-caption');caption.append(el('span','',`${num(services.length)}${services.length<allServices.length?' / '+num(allServices.length):''} services · ${num(edges.length)} displayed links`),el('span','',edges.length?'Consumer → provider · layout is not causal order':'No edges inferred · services shown independently'));
    host.append(caption,drawing,detail,el('p','chart-footnote','Select a node or use the service picker. Drag to pan; use + / − to zoom.'));
    detail.append(el('strong','','Explore a service'),el('p','','Select a node to see its event counts and recorded relationships.'));
    if(topologySelection)selectService(topologySelection);
    if(allServices.length>services.length)host.append(el('p','chart-footnote','The graph shows the first 30 services alphabetically. All recorded relationships remain listed below.'));
  }

  renderSeverity = renderSeverityChart;
  renderTimeline = renderActivity;
  renderServices = renderServiceRanking;
  renderEvidence = renderCompactEvidence;
  drawTopology = renderServiceTopology;
  window.TraceworkCharts = Object.freeze({buildActivityBins, openLogs});
  let compactTopology = window.innerWidth <= 680, topologyResize;
  window.addEventListener('resize', () => {
    const compact = window.innerWidth <= 680;
    if (compact === compactTopology) return;
    compactTopology = compact;
    clearTimeout(topologyResize);
    topologyResize = setTimeout(() => { if (state.data && state.view === 'evidence') drawTopology(); }, 120);
  });
  if(state.data){renderSeverity(state.data.report);renderTimeline(state.data);renderServices(state.data);renderEvidence(state.data);drawTopology();}
})();
