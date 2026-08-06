/* BOQ rate check UI. Plain browser JS, no modules, no build. Mounts into #boqpane
   and exposes one global: window.initBoq(). Calls existing globals openSource(),
   ask() and window.showTab() from web/index.html; it does not define them.

   All server text reaches the DOM through textContent, never innerHTML: BOQ
   descriptions carry angle brackets and ampersands. */

(function () {
  const $ = s => document.querySelector(s);

  function make(tag, parent, opts = {}) {
    const el = document.createElement(tag);
    if (opts.cls) el.className = opts.cls;
    if (opts.text != null) el.textContent = opts.text;
    if (opts.attr) Object.assign(el, opts.attr);
    if (parent) parent.appendChild(el);
    return el;
  }

  function clear(el) {
    while (el.firstChild) el.removeChild(el.firstChild);
  }

  function field(parent, label, value) {
    const f = make('div', parent, { cls: 'boq-field' });
    make('span', f, { cls: 'boq-label', text: label });
    make('div', f, { cls: 'boq-value', text: value });
    return f;
  }

  function mountStyle() {
    if (document.getElementById('boq-style')) return;
    const s = document.createElement('style');
    s.id = 'boq-style';
    s.textContent = `
      #boqpane { flex:1; display:flex; flex-direction:column; min-width:0; min-height:0; overflow:hidden; }
      .boq-panel { flex:1; display:flex; flex-direction:column; min-width:0; min-height:0; overflow:hidden; }
      .boq-label { display:block; font-family:var(--mono); font-size:10px; letter-spacing:.13em;
                   text-transform:uppercase; color:var(--ink-3); margin-bottom:5px; }

      /* ---------- 1. upload ---------- */
      .boq-empty { flex:1; display:flex; flex-direction:column; justify-content:center;
                   align-items:center; padding:24px; }
      .boq-drop { width:100%; max-width:440px; border:1px dashed var(--rule-2); border-radius:12px;
                  background:var(--panel); padding:30px 28px; text-align:center; cursor:pointer;
                  transition:border-color .15s, background .15s; }
      .boq-drop:hover, .boq-drop.over { border-color:var(--accent); background:var(--accent-soft); }
      .boq-drop h3 { font-size:16px; font-weight:600; color:var(--ink); margin-bottom:7px; }
      .boq-drop p { font-size:13px; line-height:1.55; color:var(--ink-2); }
      .boq-drop .boq-label { margin-bottom:9px; }
      .boq-checks { margin-top:18px; max-width:440px; display:flex; flex-wrap:wrap; gap:6px;
                    justify-content:center; }
      .boq-chip { font-family:var(--mono); font-size:10.5px; letter-spacing:.04em; color:var(--ink-3);
                  border:1px solid var(--rule); border-radius:999px; padding:3px 9px; }

      /* ---------- 2. confirm ---------- */
      .boq-scroll { flex:1; min-height:0; overflow-y:auto; }
      .boq-section { padding:16px 18px; border-bottom:1px solid var(--rule); }
      .boq-filename { display:flex; align-items:baseline; gap:9px; padding:12px 18px;
                      border-bottom:1px solid var(--rule); background:var(--sunk); }
      .boq-filename .name { font-family:var(--mono); font-size:12.5px; color:var(--ink);
                            overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
      .boq-field + .boq-field { margin-top:14px; }
      .boq-value { color:var(--ink); font-size:14px; line-height:1.55; }
      .boq-value.mono { font-family:var(--mono); font-size:12.5px; color:var(--ink-2); }
      .boq-select { width:100%; background:var(--panel); color:var(--ink); border:1px solid var(--rule-2);
                    border-radius:7px; padding:9px 10px; font-size:13.5px; font-family:var(--sans);
                    outline:none; }
      .boq-select:focus { border-color:var(--accent); }
      .boq-ask { margin:16px 18px; border:1px solid var(--mark); border-left-width:3px; border-radius:7px;
                 background:var(--mark-soft); padding:13px 15px; }
      .boq-ask p { font-size:13px; line-height:1.55; color:var(--ink-2); margin-bottom:10px; }
      .boq-checkrow { display:flex; align-items:center; gap:9px; color:var(--ink); font-size:13.5px;
                      cursor:pointer; }
      .boq-checkrow input { accent-color:var(--accent); width:15px; height:15px; }
      .boq-actions { display:flex; gap:10px; align-items:center; padding:14px 18px;
                     border-top:1px solid var(--rule); background:var(--panel); }
      .boq-btn { border:0; background:var(--accent); color:var(--panel); border-radius:8px;
                 padding:9px 17px; font-family:var(--mono); font-size:11.5px; font-weight:600;
                 letter-spacing:.09em; text-transform:uppercase; cursor:pointer; }
      .boq-btn:hover { filter:brightness(1.08); }
      .boq-btn.secondary { background:transparent; color:var(--ink-2); border:1px solid var(--rule-2); }
      .boq-btn.secondary:hover { color:var(--ink); border-color:var(--rule-2); filter:none; }

      /* ---------- 3. findings ---------- */
      .boq-stats { display:flex; gap:26px; padding:14px 18px; border-bottom:1px solid var(--rule);
                   background:var(--sunk); }
      .boq-stat .n { display:block; font-family:var(--mono); font-size:19px; font-weight:600;
                     font-variant-numeric:tabular-nums; color:var(--ink); line-height:1.1; }
      .boq-stat .l { display:block; font-family:var(--mono); font-size:9.5px; letter-spacing:.11em;
                     text-transform:uppercase; color:var(--ink-3); margin-top:4px; }
      .boq-stat.clean .n { color:var(--good); }
      .boq-stat.flagged .n { color:var(--bad); }
      .boq-note { display:flex; gap:9px; padding:11px 18px; border-bottom:1px solid var(--rule);
                  font-size:12.5px; line-height:1.5; color:var(--ink-2); background:var(--mark-soft); }
      .boq-note.clean { background:transparent; color:var(--good); }
      .boq-note b { color:var(--ink); font-weight:600; }
      .boq-sheet-finding { padding:11px 18px; border-bottom:1px solid var(--rule); font-size:13px;
                           color:var(--bad); background:var(--panel); }
      .boq-tablewrap { flex:1; min-height:0; overflow-y:auto; }
      .boq-table { width:100%; table-layout:fixed; border-collapse:collapse; font-size:13px; }
      .boq-table th { position:sticky; top:0; z-index:1; background:var(--paper);
                      font-family:var(--mono); font-size:9.5px; letter-spacing:.11em;
                      text-transform:uppercase; color:var(--ink-3); font-weight:600;
                      border-bottom:1px solid var(--rule-2); padding:9px 10px; text-align:left;
                      white-space:nowrap; }
      .boq-table td { border-bottom:1px solid var(--rule); padding:8px 10px; vertical-align:top;
                      color:var(--ink); }
      .boq-table .num { font-variant-numeric:tabular-nums; white-space:nowrap; text-align:right; }
      .boq-table .rownum { font-variant-numeric:tabular-nums; text-align:right; color:var(--ink-3);
                           font-family:var(--mono); font-size:11.5px; }
      .boq-table .code { font-family:var(--mono); font-size:12px; white-space:nowrap;
                         overflow:hidden; text-overflow:ellipsis; }
      /* The only elastic column: it absorbs whatever the fixed ones leave, so the
         table fits any pane width and the page never scrolls sideways. */
      .boq-table .desc { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
      .boq-table col.c-row { width:40px }
      .boq-table col.c-code { width:88px }
      .boq-table col.c-qty { width:60px }
      .boq-table col.c-unit { width:52px }
      .boq-table col.c-rate { width:86px }
      .boq-table col.c-amount { width:96px }
      .boq-table tbody tr.item { cursor:pointer; }
      .boq-table tbody tr.item:hover td { background:var(--accent-soft); }
      .boq-table tr.flagged td { border-bottom:0; }
      /* Severity is carried by a stripe as well as by colour, so it survives a
         greyscale print and a colour-blind reader. */
      .boq-findingrow td { padding:0 10px 9px 50px; border-bottom:1px solid var(--rule); }
      .boq-finding { font-size:12px; line-height:1.5; color:var(--bad);
                     border-left:2px solid var(--bad); padding-left:9px; }
      .boq-finding + .boq-finding { margin-top:5px; }
      .boq-finding.info { color:var(--ink-3); border-left-color:var(--rule-2); }
      .boq-foot { padding:9px 18px; border-top:1px solid var(--rule); font-size:11.5px;
                  color:var(--ink-3); }
      .boq-err { border:1px solid var(--bad); border-left-width:3px; border-radius:7px;
                 padding:12px 15px; margin:18px; color:var(--bad); font-size:13px;
                 background:var(--panel); }
    `;
    document.head.appendChild(s);
  }

  function fmtNum(n) {
    if (n == null || Number.isNaN(n)) return '';
    return Number(n).toLocaleString('en-IN', { maximumFractionDigits: 3 });
  }

  /* Rates and amounts are money and are checked to the paisa, so 961.3 must read
     961.30 or it looks like a different figure from the printed one. */
  function fmtMoney(n) {
    if (n == null || Number.isNaN(n)) return '';
    return Number(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function editionText(ed) {
    if (!ed || ed.year == null) return 'No edition stated in the file';
    const parts = [`DSR ${ed.year}`];
    if (ed.index_pct != null) parts.push(`${ed.index_pct}% cost index`);
    if (ed.rebate_pct != null) parts.push(`less ${ed.rebate_pct}%`);
    return parts.join(', ');
  }

  function columnsText(columns) {
    const order = ['code', 'description', 'qty', 'unit', 'rate', 'amount'];
    return order.filter(k => columns[k] != null).map(k => `${k} ${columns[k]}`).join('  ·  ');
  }

  function isResolvable(code) {
    if (!code) return false;
    const c = code.trim().toUpperCase();
    return c !== '' && !c.includes('A/R') && !c.includes('M/R') && !c.includes('+');
  }

  function renderError(pane, msg) {
    clear(pane);
    make('div', pane, { cls: 'boq-err', text: msg });
  }

  // ---------- state 1: upload ----------

  function renderEmpty(pane) {
    clear(pane);
    const wrap = make('div', pane, { cls: 'boq-empty' });

    const input = make('input', wrap, {
      attr: { type: 'file', accept: '.xlsx', hidden: true }
    });

    const drop = make('div', wrap, { cls: 'boq-drop' });
    make('span', drop, { cls: 'boq-label', text: 'Bill of Quantities' });
    make('h3', drop, { text: 'Drop an .xlsx file here' });
    make('p', drop, {
      text: 'Every line item is read straight from the workbook and checked against the printed DSR 2023 schedule. Nothing is rewritten and no rate is generated.'
    });

    const checks = make('div', wrap, { cls: 'boq-checks' });
    for (const c of ['code exists', 'description', 'unit', 'rate', 'amount = qty x rate', 'duplicates']) {
      make('span', checks, { cls: 'boq-chip', text: c });
    }

    drop.addEventListener('click', () => input.click());
    input.addEventListener('change', () => {
      if (input.files[0]) uploadFile(pane, input.files[0]);
    });

    drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('over'));
    drop.addEventListener('drop', e => {
      e.preventDefault();
      drop.classList.remove('over');
      if (e.dataTransfer.files[0]) uploadFile(pane, e.dataTransfer.files[0]);
    });
  }

  async function uploadFile(pane, file) {
    const form = new FormData();
    form.append('file', file);
    const r = await fetch('/api/boq/inspect', { method: 'POST', body: form });
    if (!r.ok) {
      const body = await r.json().catch(() => ({}));
      renderError(pane, body.detail || `The file could not be read (server returned ${r.status}).`);
      return;
    }
    renderConfirm(pane, await r.json());
  }

  // ---------- state 2: confirm ----------

  function renderConfirm(pane, data) {
    clear(pane);
    const panel = make('div', pane, { cls: 'boq-panel' });

    const head = make('div', panel, { cls: 'boq-filename' });
    make('span', head, { cls: 'boq-label', text: 'File' });
    make('span', head, { cls: 'name', text: data.filename });

    const scroll = make('div', panel, { cls: 'boq-scroll' });
    const top = make('div', scroll, { cls: 'boq-section' });

    const sheetField = make('div', top, { cls: 'boq-field' });
    make('span', sheetField, { cls: 'boq-label', text: 'Sheet to check' });
    const select = make('select', sheetField, { cls: 'boq-select' });
    for (const sheet of data.sheets) {
      const opt = make('option', select, {
        text: `${sheet.name} — ${sheet.reason}`,
        attr: { value: sheet.name }
      });
      if (sheet.name === data.proposed) opt.selected = true;
    }

    field(top, 'Name of work', data.name_of_work || 'Not stated in the file');
    field(top, 'Edition', editionText(data.edition));

    const cols = make('div', top, { cls: 'boq-field' });
    make('span', cols, { cls: 'boq-label', text: 'Header row and columns' });
    make('div', cols, {
      cls: 'boq-value mono',
      text: data.header ? `row ${data.header.row}  ·  ${columnsText(data.header.columns)}`
                        : 'No header row found'
    });

    // The app holds printed DSR 2023 rates only, so a file that names no edition
    // has to be confirmed by the user before its rates are compared.
    let editionBox = null;
    if (data.edition?.year == null) {
      const ask = make('div', scroll, { cls: 'boq-ask' });
      make('p', ask, {
        text: 'This file does not say which edition it was priced on. Rates are only compared against DSR 2023, so confirm the edition before the rate check runs.'
      });
      const row = make('label', ask, { cls: 'boq-checkrow' });
      editionBox = make('input', row, { attr: { type: 'checkbox' } });
      make('span', row, { text: 'Treat as DSR 2023 and check rates' });
    }

    const actions = make('div', panel, { cls: 'boq-actions' });
    const checkBtn = make('button', actions, { cls: 'boq-btn', text: 'Check' });
    make('button', actions, { cls: 'boq-btn secondary', text: 'Cancel' })
      .addEventListener('click', () => renderEmpty(pane));

    checkBtn.addEventListener('click', () => {
      runCheck(pane, data.token, select.value, editionBox?.checked ? 2023 : undefined);
    });
  }

  async function runCheck(pane, token, sheet, editionYear) {
    const body = { token, sheet };
    if (editionYear != null) body.edition_year = editionYear;
    const r = await fetch('/api/boq/check', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      renderError(pane, err.detail || `The sheet could not be checked (server returned ${r.status}).`);
      return;
    }
    renderFindings(pane, await r.json());
  }

  // ---------- state 3: findings ----------

  function stat(parent, value, label, tone) {
    const s = make('div', parent, { cls: 'boq-stat' + (tone ? ' ' + tone : '') });
    make('span', s, { cls: 'n', text: String(value) });
    make('span', s, { cls: 'l', text: label });
  }

  function renderFindings(pane, data) {
    clear(pane);
    const panel = make('div', pane, { cls: 'boq-panel' });
    const s = data.summary;

    const stats = make('div', panel, { cls: 'boq-stats' });
    stat(stats, s.rows, 'Priced rows');
    stat(stats, s.checked, 'Checked');
    stat(stats, s.unchecked, 'Need analysis');
    stat(stats, s.findings, 'Findings', s.findings ? 'flagged' : 'clean');

    if (!data.rates_checked) {
      const note = make('div', panel, { cls: 'boq-note' });
      make('b', note, { text: 'Rates not compared.' });
      make('span', note, {
        text: `The app holds printed DSR 2023 rates only, and this sheet is ${editionText(data.edition)}. Every other check still ran.`
      });
    } else if (!s.findings) {
      const note = make('div', panel, { cls: 'boq-note clean' });
      make('span', note, { text: 'Every checked row matches the printed DSR 2023 schedule.' });
    }

    for (const f of data.sheet_findings || []) {
      make('div', panel, { cls: 'boq-sheet-finding', text: f.message });
    }

    const wrap = make('div', panel, { cls: 'boq-tablewrap' });
    const table = make('table', wrap, { cls: 'boq-table' });

    const cols = make('colgroup', table);
    for (const c of ['row', 'code', 'desc', 'qty', 'unit', 'rate', 'amount']) {
      make('col', cols, { cls: 'c-' + c });
    }

    const htr = make('tr', make('thead', table));
    for (const h of ['Row', 'Code', 'Description', 'Qty', 'Unit', 'Rate', 'Amount']) {
      const th = make('th', htr, { text: h });
      if (['Row', 'Qty', 'Rate', 'Amount'].includes(h)) th.classList.add('num');
    }

    const tbody = make('tbody', table);
    for (const row of data.rows) {
      const tr = make('tr', tbody, { cls: 'item' });
      if (row.findings?.length) tr.classList.add('flagged');
      tr.addEventListener('click', () => onRowClick(row));
      make('td', tr, { cls: 'rownum', text: row.excel_row });
      make('td', tr, { cls: 'code', text: row.code || '' }).title = row.code || '';
      const desc = make('td', tr, { cls: 'desc', text: row.description || '' });
      desc.title = row.description || '';
      make('td', tr, { cls: 'num', text: fmtNum(row.qty) });
      make('td', tr, { text: row.unit || '' });
      make('td', tr, { cls: 'num', text: fmtMoney(row.rate) });
      make('td', tr, { cls: 'num', text: fmtMoney(row.amount) });

      // The findings are the point of the table, so they get the full width
      // underneath their row rather than an eighth column pushed off-screen.
      if (!row.findings?.length) continue;
      const ftr = make('tr', tbody, { cls: 'boq-findingrow' });
      const cell = make('td', ftr, { attr: { colSpan: 7 } });
      for (const f of row.findings) {
        make('div', cell, {
          cls: 'boq-finding' + (f.severity === 'info' ? ' info' : ''),
          text: f.message
        });
      }
    }

    make('div', panel, {
      cls: 'boq-foot',
      text: 'Click a row to open its page in the schedule. Click a row needing analysis to ask about it.'
    });

    const actions = make('div', panel, { cls: 'boq-actions' });
    make('button', actions, { cls: 'boq-btn secondary', text: 'Check another file' })
      .addEventListener('click', () => renderEmpty(pane));
  }

  function onRowClick(row) {
    const needsAnalysis = row.findings?.length === 1 && row.findings[0].check === 'unresolvable-code';
    if (needsAnalysis) {
      $('#input').value = row.description;
      window.showTab('chat');
      ask();
      return;
    }
    if (isResolvable(row.code)) openSource(row.code);
  }

  window.initBoq = function () {
    mountStyle();
    renderEmpty($('#boqpane'));
  };
})();
