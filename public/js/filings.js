// Filing calendar: each return's timeline, what is due this month, and (for staff) every client's queue.
import { ICONS } from './icons.js';
import { esc, formatDate, countryName, cardHead, td, euLabel } from './format.js';

const STATUS = {
  open: ['Period running', 'upcoming'],
  due: ['To do', 'approaching'],
  overdue: ['Past deadline', 'overdue'],
  filed: ['Filed', 'registered'],
};

export function returnName(code, scheme, name) {
  if (code === 'EU') return euLabel(scheme);
  return name || countryName(code);
}

export function periodLabel(from, to) {
  const [fy, fm] = from.split('-').map(Number), [ty, tm, td2] = to.split('-').map(Number);
  const FULL = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  const lastDay = new Date(Date.UTC(ty, tm, 0)).getUTCDate();
  if (fy === ty && fm === tm && from.endsWith('-01') && td2 === lastDay) return `${FULL[fm - 1]} ${fy}`;
  return `${formatDate(from)} to ${formatDate(to)}`;
}

const chip = (status) => { const [label, cls] = STATUS[status] ?? [status, 'neutral']; return `<span class="status-chip ${cls}">${esc(label)}</span>`; };
const whoText = (s, staff) => (s.who === 'client' ? (staff ? 'Client' : 'You') : 'Our team');

/** Filings waiting on something, or due this month: the strip at the top of the client's pages. */
export function pendingThisMonth(list, today) {
  const month = today.slice(0, 7);
  return list.filter((f) => f.status === 'due' || f.status === 'overdue' || (f.status === 'open' && f.deadline.slice(0, 7) === month));
}

export function dueStrip(data, today, staff) {
  if (!data) return '';
  const list = pendingThisMonth(data.filings, today);
  const scheme = data.tenant?.eu_scheme;
  if (!list.length) return `<div class="due-strip quiet">${ICONS.flag}<span>Nothing waiting on a return right now.</span></div>`;
  const items = list.slice(0, 4).map((f) => {
    const next = f.next ? `${whoText(f.next, staff)}: ${f.next.label.toLowerCase()} by ${formatDate(f.next.due)}` : `Due ${formatDate(f.deadline)}`;
    return `<button class="due-item ${f.status}" data-action="open-filing" data-code="${esc(f.code)}" data-period="${esc(f.period_from)}">
      <span class="due-name">${esc(returnName(f.code, scheme, f.name))} · ${esc(periodLabel(f.period_from, f.period_to))}</span>
      <span class="due-next">${esc(next)}</span></button>`;
  }).join('');
  const more = list.length > 4 ? `<button class="link-btn" data-action="nav" data-view="filings">and ${list.length - 4} more</button>` : '';
  return `<div class="due-strip"><div class="due-title">${ICONS.flag}<span>Returns in progress</span><button class="link-btn" data-action="nav" data-view="filings">See all filings</button></div><div class="due-items">${items}${more}</div></div>`;
}

/** What can be done at one step, besides ticking it. ctx: { tenantId, staff, readOnly, issueFor, busy } */
function stepActions(f, s, ctx) {
  const { tenantId, staff, readOnly } = ctx;
  const at = `data-tenant="${esc(tenantId)}" data-code="${esc(f.code)}" data-period="${esc(f.period_from)}"`;
  const file = (doc, label) => `<a class="btn-inline small-btn" href="/api/returns/${esc(doc.id)}/download" download>${esc(label)}</a>`;
  const btn = (action, label, extra = '', cls = 'btn-inline small-btn') => `<button type="button" class="${cls}" data-action="${action}" ${at} ${extra} ${ctx.busy ? 'disabled' : ''}>${esc(label)}</button>`;
  const live = f.status === 'due' || f.status === 'overdue';
  const out = [];
  if (s.key === 'reports_shared') {
    if (f.report) out.push(btn('view-report', 'View orders'), file(f.report, 'Download'));
    if (staff && live && !readOnly && !f.calculation) out.push(btn('share-report', f.report ? 'Share again from Shopify' : 'Share order report from Shopify'));
    if (staff && live && !readOnly && f.report) out.push(btn('notify-client', 'Email client', 'data-what="report"', 'link-btn'));
  }
  if (s.needs_file && f.calculation) {
    out.push(file(f.calculation, 'Download calculation'));
    if (staff && live && !readOnly && !f.decision) out.push(btn('notify-client', 'Email client', 'data-what="calculation"', 'link-btn'));
  }
  if (readOnly || !live) return out.join('');
  if (s.key === 'orders' && !s.done && !staff) out.push(btn('tick-step', 'Confirm', 'data-step="orders"'));
  if (s.key === 'calc_approved' && f.calculation && !f.decision) {
    const id = `data-file="${esc(f.calculation.id)}"`;
    if (staff) out.push(btn('approve-calc', 'Record approval given by email', id, 'link-btn'));
    else out.push(btn('approve-calc', 'Approve', id, 'btn-inline small-btn primary'), btn('open-issue', 'Something looks wrong', '', 'link-btn'));
  }
  if (s.key === 'funds' && !staff && !s.done && f.decision === 'approved') {
    out.push(`<label class="btn-inline small-btn file-btn">${ctx.busy ? 'Uploading…' : 'Upload receipt'}<input type="file" data-receipt="1" ${at} accept=".pdf,.png,.jpg,.jpeg" ${ctx.busy ? 'disabled' : ''}></label>`);
  }
  return out.join('');
}

function stepper(f, ctx) {
  const { staff, readOnly } = ctx;
  const key = `${f.code}-${f.period_from}`;
  return `<ol class="stepper">${f.steps.map((s) => {
    const tag = !s.client_sees ? '<span class="team-tag">Team only</span>' : '';
    const by = s.done && s.by ? ` by ${s.by}` : '';
    const when = s.skipped ? 'Not recorded in the portal' : s.done ? (s.auto ? 'Done, file uploaded' : s.done_at ? `Done ${formatDate(s.done_at.slice(0, 10))}${by}` : 'Done') : `By ${formatDate(s.due)}`;
    // A recorded approval or an uploaded calculation is the only thing that completes these two.
    const locked = s.auto || s.key === 'calc_approved' || (s.needs_file && !s.done) || s.skipped;
    const why = s.key === 'calc_approved' ? 'Completed when the calculation is approved' : s.needs_file ? 'Completed by uploading the calculation on the Returns page' : 'Completed by the uploaded file';
    const box = staff && !readOnly
      ? `<input type="checkbox" class="step-box" data-action="tick-step" data-tenant="${esc(ctx.tenantId)}" data-code="${esc(f.code)}" data-period="${esc(f.period_from)}" data-step="${esc(s.key)}" ${s.done ? 'checked' : ''} ${locked ? `disabled title="${why}"` : ''} aria-label="${esc(s.label)} done">`
      : `<span class="step-dot">${s.done ? '✓' : ''}</span>`;
    const issue = s.key === 'calc_approved' && f.decision === 'issue'
      ? `<div class="step-note issue">${staff ? 'The client reported an issue. Upload a corrected calculation to continue.' : 'You told us something looks wrong. Our team is checking it and will share a corrected calculation.'}</div>` : '';
    const form = s.key === 'calc_approved' && ctx.issueFor === key && !staff
      ? `<form class="issue-form" id="calc-issue" data-tenant="${esc(ctx.tenantId)}" data-code="${esc(f.code)}" data-period="${esc(f.period_from)}" data-file="${esc(f.calculation?.id ?? '')}">
          <label class="field-label" for="issue-text">What looks wrong?</label>
          <textarea id="issue-text" name="comment" rows="3" maxlength="2000" placeholder="For example: order #1234 was refunded, or sales look too high" required></textarea>
          <div class="inline-form"><button class="btn-inline" type="submit">Send to our team</button><button class="link-btn" type="button" data-action="open-issue">Cancel</button></div></form>` : '';
    return `<li class="step ${s.done ? 'done' : ''}">${box}<div class="step-body"><div class="step-label">${esc(s.label)} ${tag}</div>
      <div class="step-meta">${esc(whoText(s, staff))} · ${esc(when)}</div>${s.note && !s.done && !s.skipped ? `<div class="step-note">${esc(s.note)}</div>` : ''}${issue}${form}</div><div class="step-actions">${stepActions(f, s, ctx)}</div></li>`;
  }).join('')}</ol>`;
}

function historyList(f) {
  if (!f.history?.length) return '';
  return `<div class="filing-history"><div class="field-label">Approval history</div>${f.history.map((h) => `<div class="history-line"><span class="status-chip ${h.decision === 'approved' ? 'registered' : 'overdue'}">${h.decision === 'approved' ? 'Approved' : 'Issue reported'}</span>
    <span>${esc(new Date(h.at).toLocaleString('en-AU', { dateStyle: 'medium', timeStyle: 'short' }))} by ${esc(h.by)}${h.recorded_by_team ? ' (recorded by our team)' : ''} · ${esc(h.filename)}${h.comment ? `<div class="step-note">${esc(h.comment)}</div>` : ''}</span></div>`).join('')}</div>`;
}

const SHOW = 200;
/** The shared orders on screen. Searches every row, draws the first 200 that match. */
export function reportTable(report, query = '') {
  const q = query.trim().toLowerCase();
  const rows = q ? report.rows.filter((r) => `${r.order} ${r.date} ${r.country} ${r.type} ${r.note}`.toLowerCase().includes(q)) : report.rows;
  const num = (v) => Number(v).toLocaleString('en-AU', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const body = rows.slice(0, SHOW).map((r) => `<tr>${td('Order', `${/^https:\/\/[a-z0-9-]+\.myshopify\.com\//.test(r.link) ? `<a href="${esc(r.link)}" target="_blank" rel="noopener noreferrer">${esc(r.order)}</a>` : esc(r.order)}${r.type === 'Refund' ? ' <span class="status-chip approaching">Refund</span>' : ''}`)}
    ${td('Date', esc(formatDate(r.date)))}${td('Country', `${esc(countryName(r.country))}${r.region ? ` <span class="muted">${esc(r.region)}</span>` : ''}`)}
    ${td('Net sales', `${esc(r.currency)} ${num(r.net)}`, 'right num')}${td('Tax', num(r.tax), 'right num')}${td('Total', num(r.total), 'right num')}${td('Note', `<span class="muted">${esc(r.note)}</span>`)}</tr>`).join('');
  return `<div class="table-card review-table"><table class="data"><thead><tr><th>Order</th><th>Date</th><th>Country</th><th class="right">Net sales</th><th class="right">Tax</th><th class="right">Total</th><th>Note</th></tr></thead><tbody>${body || '<tr><td colspan="7" class="muted">No orders match.</td></tr>'}</tbody></table></div>
    ${rows.length > SHOW ? `<div class="muted small">Showing the first ${SHOW} of ${rows.length.toLocaleString('en-AU')}. Search, or download the full list.</div>` : ''}`;
}

function reportPanel(report) {
  const num = (v) => Number(v).toLocaleString('en-AU', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const totals = report.totals.map((t) => `<div class="report-total"><strong>${esc(t.currency)} ${num(t.total)}</strong><span class="muted">${t.orders} ${t.orders === 1 ? 'order' : 'orders'}, ${t.refunds} ${t.refunds === 1 ? 'refund' : 'refunds'} · net ${num(t.net)} · tax ${num(t.tax)}</span></div>`).join('');
  return `<div class="report-panel"><div class="review-head"><div><div class="review-title">Orders in this return</div>
      <div class="muted">As they were in Shopify on ${esc(formatDate(report.shared_at.slice(0, 10)))}. Changes made in the store after that are not shown here.</div></div><button class="link-btn" data-action="close-report">Close</button></div>
    <div class="report-totals">${totals || '<span class="muted">No sales in this period.</span>'}</div>
    <input class="text-input" id="report-search" type="search" placeholder="Search by order number, date or country" aria-label="Search orders" autocomplete="off">
    <div id="report-rows">${reportTable(report)}</div>
    <details class="report-help"><summary>Comparing this with Shopify</summary><ul>
      <li>Dates follow your store's time zone, the same as Shopify's own reports.</li>
      <li>Only orders shipped to the countries on this return are listed. In-store sales without a shipping address, cancelled orders and test orders are left out.</li>
      <li>A refund counts on the day it was made, even if the order is from an earlier period.</li>
      <li>Amounts are in the currency your customer paid. Shopify's reports usually show your store's currency, so totals can look different. Compare order by order using the links.</li></ul></details></div>`;
}

function filingCard(f, scheme, ctx, open) {
  const { staff } = ctx;
  const next = f.next;
  const nextText = f.status === 'open' ? `Period ends ${formatDate(f.period_to)}` : next ? `Next: ${next.label.toLowerCase()} (${whoText(next, staff).toLowerCase()}) by ${formatDate(next.due)}` : 'Return filed';
  return `<details class="filing" id="filing-${esc(f.code)}-${esc(f.period_from)}" ${open ? 'open' : ''}><summary>
      <span class="filing-title"><strong>${esc(returnName(f.code, scheme, f.name))}</strong> ${esc(periodLabel(f.period_from, f.period_to))}</span>
      <span class="filing-next muted">${esc(nextText)}</span>
      <span class="filing-due">Deadline ${esc(formatDate(f.deadline))}</span>${chip(f.status)}</summary>
    ${stepper(f, ctx)}${ctx.report?.key === `${f.code}-${f.period_from}` ? reportPanel(ctx.report.data) : ''}${historyList(f)}${f.deadline_note ? `<div class="filing-note">${esc(f.deadline_note)}</div>` : ''}</details>`;
}

/** The Filings page: tabs per return, then each period's timeline. */
export function filingsPage(data, { staff = false, tab = null, due = null, today = '', readOnly = false, report = null, issueFor = null, busy = false } = {}) {
  const scheme = data.tenant?.eu_scheme;
  const codes = [...new Set(data.filings.map((f) => f.code))];
  const current = codes.includes(tab) ? tab : codes[0];
  const ctx = { tenantId: data.tenant.id, staff, readOnly, report, issueFor, busy };
  let out = '';
  if (staff && due) {
    const rows = due.filings.map((f) => `<tr class="click-row" data-action="goto-filing" data-tenant="${esc(f.tenant.id)}" data-code="${esc(f.code)}" data-period="${esc(f.period_from)}">
      ${td('Client', `<strong>${esc(f.tenant.name)}</strong>`)}${td('Return', esc(returnName(f.code, f.tenant.eu_scheme, f.name)))}${td('Period', esc(periodLabel(f.period_from, f.period_to)))}
      ${td('Next step', f.next ? `${esc(f.next.label)} <span class="muted">(${esc(whoText(f.next, true))}, by ${esc(formatDate(f.next.due))})</span>` : '<span class="muted">Period running</span>')}
      ${td('Deadline', esc(formatDate(f.deadline)))}${td('Status', chip(f.status))}</tr>`).join('');
    out += `<section class="card list-card">${cardHead(ICONS.clients, 'Every client: waiting or due this month', 'Visible to Taxcart staff only. Click a row to open it.')}
      ${rows ? `<div class="table-card review-table"><table class="data"><thead><tr><th>Client</th><th>Return</th><th>Period</th><th>Next step</th><th>Deadline</th><th>Status</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<div class="card-body-note">Nothing waiting. Every return is filed or its period is still running.</div>'}</section>`;
  }
  if (!codes.length) {
    return out + `<section class="card"><div class="card-body-note">${staff ? 'No filings yet. Set each country\'s filing frequency and the date its registration starts from on the Clients page.' : 'Your filing calendar will appear here once our team has set up your returns.'}</div></section>`;
  }
  const tabs = `<div class="tabs" role="tablist">${codes.map((c) => {
    const f = data.filings.find((x) => x.code === c);
    const waiting = data.filings.filter((x) => x.code === c && (x.status === 'due' || x.status === 'overdue')).length;
    return `<button role="tab" class="tab ${c === current ? 'active' : ''}" aria-selected="${c === current}" data-action="filing-tab" data-code="${esc(c)}">${esc(returnName(c, scheme, f.name))}${waiting ? ` <span class="tab-count">${waiting}</span>` : ''}</button>`;
  }).join('')}</div>`;
  const list = data.filings.filter((f) => f.code === current);
  const live = list.filter((f) => f.status !== 'filed' || f.next);
  const done = list.filter((f) => f.status === 'filed' && !f.next);
  const firstOpen = live.find((f) => f.status !== 'open') ?? live[0];
  const body = live.map((f) => filingCard(f, scheme, ctx, f === firstOpen)).join('')
    + (done.length ? `<div class="filing-group-label">Filed</div>${done.map((f) => filingCard(f, scheme, ctx, false)).join('')}` : '');
  void today;
  return out + `<section class="card list-card">${cardHead(ICONS.flag, 'Filing calendar', staff ? 'Each return from period end to payment. Calculations, receipts and filed returns complete their own steps when uploaded.' : 'Where each return is, and what we need from you')}
    ${tabs}<div class="filings">${body}</div></section>`;
}
