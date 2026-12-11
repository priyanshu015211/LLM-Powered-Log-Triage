/* Observed triage signals. No severity inference, invented incidents or provider calls. */
(() => {
  'use strict';
  const errors = new Set(['ERROR', 'CRITICAL', 'FATAL']);
  const signals = new Set(['WARN', ...errors]);
  const weight = {WARN: 1, ERROR: 2, CRITICAL: 3, FATAL: 4};
  let currentData = null, mode = 'all', expanded = false;

  function eventOrder(a, b) {
    const left = Date.parse(a.timestamp_iso), right = Date.parse(b.timestamp_iso);
    if (Number.isFinite(left) && Number.isFinite(right) && left !== right) return left - right;
    if (Number.isFinite(left) !== Number.isFinite(right)) return Number.isFinite(left) ? -1 : 1;
    return String(a.event_id).localeCompare(String(b.event_id));
  }

  function summarize(data, selection = 'all') {
    const report = data?.report || {}, counts = report.severity_counts || {};
    const archived = !data?.raw_available;
    const errorCount = archived ? [...errors].reduce((sum, key) => sum + Number(counts[key] || 0), 0) : data.events.filter(event => errors.has(event.severity)).length;
    const warningCount = archived ? Number(counts.WARN || 0) : data.events.filter(event => event.severity === 'WARN').length;
    const missingSeverity = archived ? Number(report.data_quality?.missing_severity || counts.null || counts.UNKNOWN || 0) : data.events.filter(event => !event.severity || event.severity === 'UNKNOWN').length;
    if (archived) {
      const groups = Object.entries(report.service_onset_features || {}).filter(([, entry]) => entry.error_event_count > 0).map(([service, entry]) => ({
        service, count: Number(entry.error_event_count), firstSeen: entry.first_error_timestamp || '', lastSeen: '',
        errors: null, warnings: null, events: [], representative: null, highest: null
      })).sort((a, b) => b.count - a.count || a.service.localeCompare(b.service));
      return {total: errorCount + warningCount, errors: errorCount, warnings: warningCount, missingSeverity, archived, groups};
    }
    const grouped = new Map();
    for (const event of data.events) {
      if (!(selection === 'errors' ? errors : signals).has(event.severity)) continue;
      const service = event.service || 'Unknown';
      if (!grouped.has(service)) grouped.set(service, []);
      grouped.get(service).push(event);
    }
    const groups = [...grouped].map(([service, records]) => {
      const ordered = [...records].sort(eventOrder);
      const highest = ordered.reduce((best, event) => weight[event.severity] > weight[best] ? event.severity : best, 'WARN');
      const timed = ordered.filter(event => Number.isFinite(Date.parse(event.timestamp_iso)));
      return {
        service, count: records.length, errors: records.filter(event => errors.has(event.severity)).length,
        warnings: records.filter(event => event.severity === 'WARN').length, events: ordered, highest,
        firstSeen: timed[0]?.timestamp_iso || '', lastSeen: timed.at(-1)?.timestamp_iso || '',
        representative: ordered.find(event => event.severity === highest)
      };
    }).sort((a, b) => weight[b.highest] - weight[a.highest] || b.errors - a.errors || b.count - a.count || a.service.localeCompare(b.service));
    return {total: selection === 'errors' ? errorCount : errorCount + warningCount, errors: errorCount, warnings: warningCount, missingSeverity, archived, groups};
  }

  function signalIcon() {
    const icon = svg('svg', {viewBox: '0 0 24 24', width: 26, height: 26, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.5, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true'});
    icon.append(svg('path', {d: 'M3 12h4l3-7 4 14 3-7h4'}));
    return icon;
  }

  async function loadShowcase(control) {
    if (control) control.disabled = true;
    try {
      if (await selectDataset('signal-showcase')) {
        showView('overview');
        $('triage-panel').scrollIntoView({block: 'start', behavior: 'auto'});
        $('triage-signal-total')?.focus({preventScroll: true});
      }
    } finally { if (control) control.disabled = false; }
  }

  function openSignalLogs(service, selection) {
    if (!state.data?.raw_available) return;
    TraceworkCharts.openLogs({service, signalsOnly: true});
    if (selection === 'errors') {
      queryRules = [...errors].map(text => ({field: 'severity', op: 'equals', text}));
      queryMode = 'any'; drawQueryBuilder(); renderLogs();
    }
  }

  function renderSignalBoard() {
    const data = state.data;
    if (!data) return;
    if (currentData !== data) { currentData = data; mode = 'all'; expanded = false; }
    const summary = summarize(data, mode), host = clear($('signal-summary'));
    host.className = 'signal-board';
    $('triage-provenance').textContent = data.is_synthetic ? 'Synthetic' : summary.archived ? 'Archived' : 'Observed';
    const toolbar = el('div', 'signal-toolbar'), total = el('strong', '', num(summary.total));
    total.id = 'triage-signal-total'; total.tabIndex = -1;
    toolbar.append(append(el('div', 'signal-totals'), total, el('span', '', mode === 'errors' ? 'error records' : 'signal records')));
    const modes = el('div', 'signal-mode chart-segmented'); modes.setAttribute('aria-label', 'Triage signal filter');
    for (const [key, title] of [['all', 'All signals'], ['errors', 'Error signals']]) {
      const control = button(title, () => { mode = key; expanded = false; renderSignalBoard(); }, 'chart-segment');
      control.setAttribute('aria-pressed', String(mode === key));
      control.disabled = summary.archived;
      modes.append(control);
    }
    toolbar.append(modes); host.append(toolbar);
    const context = el('p', 'signal-context', `${num(summary.errors)} errors · ${num(summary.warnings)} warnings${summary.missingSeverity ? ` · ${num(summary.missingSeverity)} without severity` : ''}`);
    host.append(context);
    if (!summary.total) {
      const emptyState = el('div', 'signal-empty'), icon = el('span', 'signal-empty-icon'); icon.append(signalIcon());
      const title = mode === 'errors' ? 'No explicit error records' : summary.missingSeverity ? 'Severity is missing from this source' : 'No warning or error records';
      const explanation = mode === 'errors' ? 'Switch to All signals to review any warnings in this dataset.' : summary.missingSeverity
        ? `${num(summary.missingSeverity)} records have no severity level. Their messages remain available, but they cannot be counted as explicit warning or error signals.`
        : 'This log window has no explicit WARN, ERROR, CRITICAL or FATAL levels. Choose the synthetic showcase to practice triage.';
      emptyState.append(icon, el('h3', '', title), el('p', '', explanation));
      const actions = el('div', 'signal-empty-actions');
      if (mode === 'errors' && summary.warnings) actions.append(button('Show warnings', () => { mode = 'all'; renderSignalBoard(); }, 'button secondary small'));
      const load = button('Load signal showcase', () => loadShowcase(load), 'button primary small'); load.id = 'load-signal-showcase';
      actions.append(load);
      if (data.raw_available) actions.append(button('Browse logs', () => { resetFilters(); showView('logs'); }, 'button text-button small'));
      emptyState.append(actions); host.append(emptyState);
      return;
    }
    if (summary.archived) {
      const rows = el('div', 'signal-list');
      for (const entry of summary.groups.slice(0, 4)) {
        const row = el('div', 'signal-archive-row'); row.dataset.service = entry.service; row.dataset.count = entry.count;
        row.append(append(el('div', 'signal-row-heading'), el('strong', 'signal-service-name', entry.service), el('span', 'signal-level-badge', `${num(entry.count)} signals`)),
          el('p', 'signal-row-meta', `First recorded signal · ${fmtTime(entry.firstSeen)}`));
        rows.append(row);
      }
      host.append(rows, el('p', 'signal-context', 'These counts come from the archived report. Install its raw logs to inspect events or investigate a signal.'));
      if (['linux', 'openstack'].includes(data.dataset_id)) {
        const install = button('Install raw logs', () => downloadSample(data.dataset_id), 'button secondary small'); install.id = 'signal-install-raw';
        host.append(install);
      }
      return;
    }
    const list = el('div', 'signal-list');
    const actionStatus = el('p', 'signal-action-status'); actionStatus.setAttribute('aria-live', 'polite');
    for (const entry of summary.groups.slice(0, expanded ? summary.groups.length : 3)) {
      const row = el('article', 'triage-signal-card');
      Object.assign(row.dataset, {service: entry.service, count: entry.count, errors: entry.errors, warnings: entry.warnings, firstSeen: entry.firstSeen, lastSeen: entry.lastSeen});
      const heading = el('div', 'signal-row-heading');
      heading.append(el('strong', 'signal-service-name', entry.service), el('span', `signal-level-badge ${entry.errors ? 'tone-error' : 'tone-warning'}`, entry.highest));
      row.append(heading);
      const counts = el('p', 'signal-row-counts', `${num(entry.count)} signals · ${num(entry.errors)} errors · ${num(entry.warnings)} warnings`);
      const representative = entry.representative;
      const preview = el('p', 'signal-preview', representative.message); preview.title = representative.message;
      const time = el('time', 'signal-row-meta', representative.timestamp_iso ? `${fmtTime(representative.timestamp_iso)} · selected event` : 'Selected event has no timestamp');
      if (representative.timestamp_iso) time.dateTime = representative.timestamp_iso;
      row.append(append(el('div', 'signal-row-secondary'), counts, time), preview);
      const actions = el('div', 'signal-row-actions');
      const inspect = button('Inspect', () => openEvent(representative), 'button text-button small');
      inspect.setAttribute('aria-label', `Inspect ${entry.service} signal`); inspect.dataset.eventId = representative.event_id;
      const explore = button('Explore logs', () => openSignalLogs(entry.service, mode), 'button secondary small');
      explore.setAttribute('aria-label', `Explore ${entry.service} signals`);
      const investigate = button('Investigate', async () => {
        investigate.disabled = true; investigate.textContent = 'Opening…'; actionStatus.textContent = '';
        try {
          await investigateSignal({service: entry.service, representativeId: representative.event_id});
        } catch (problem) { actionStatus.textContent = problem.message; }
        finally { investigate.disabled = false; investigate.textContent = 'Investigate'; }
      }, 'button primary small');
      investigate.setAttribute('aria-label', `Investigate ${entry.service} signal`);
      actions.append(inspect, explore, investigate); row.append(actions); list.append(row);
    }
    host.append(list);
    if (summary.groups.length > 3) {
      const more = button(expanded ? 'Show first 3 services' : `Show all ${summary.groups.length} services with signals`, () => {
        expanded = !expanded; renderSignalBoard(); $('signal-show-more')?.focus({preventScroll: true});
      }, 'signal-show-more');
      more.id = 'signal-show-more'; more.setAttribute('aria-expanded', String(expanded)); host.append(more);
    }
    host.append(el('p', 'signal-footnote', 'Explicit log levels · highest recorded severity first. Signals are observations, not confirmed causes.'), actionStatus);
  }

  renderSignals = renderSignalBoard;
  window.TraceworkSignals = Object.freeze({summarize, openSignalLogs});
  $('overview-showcase').addEventListener('click', event => loadShowcase(event.currentTarget));
  if (state.data) renderSignalBoard();
})();
