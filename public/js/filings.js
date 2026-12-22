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

function stepper(f, tenantId, staff, isClientNext) {
  return `<ol class="stepper">${f.steps.map((s) => {
    const tag = !s.client_sees ? '<span class="team-tag">Team only</span>' : '';
    const when = s.done ? (s.auto ? 'Done, file uploaded' : s.done_at ? `Done ${formatDate(s.done_at.slice(0, 10))}` : 'Done') : `By ${formatDate(s.due)}`;
    const action = !s.done && s.who === 'client' && !staff && isClientNext(s)
      ? `<button class="btn-inline small-btn" data-action="tick-step" data-tenant="${esc(tenantId)}" data-code="${esc(f.code)}" data-period="${esc(f.period_from)}" data-step="${esc(s.key)}">${s.key === 'orders' ? 'Confirm' : s.key === 'funds' ? 'I have paid' : 'Mark as done'}</button>`
      : '';
    const box = staff
      ? `<input type="checkbox" class="step-box" data-action="tick-step" data-tenant="${esc(tenantId)}" data-code="${esc(f.code)}" data-period="${esc(f.period_from)}" data-step="${esc(s.key)}" ${s.done ? 'checked' : ''} ${s.auto ? 'disabled title="Done because the file was uploaded"' : ''} aria-label="${esc(s.label)} done">`
      : `<span class="step-dot">${s.done ? '✓' : ''}</span>`;
    return `<li class="step ${s.done ? 'done' : ''}">${box}<div class="step-body"><div class="step-label">${esc(s.label)} ${tag}</div>
      <div class="step-meta">${esc(whoText(s, staff))} · ${esc(when)}</div>${s.note && !s.done ? `<div class="step-note">${esc(s.note)}</div>` : ''}</div>${action}</li>`;
  }).join('')}</ol>`;
}

function filingCard(f, scheme, tenantId, staff, open) {
  const next = f.next;
  const nextText = f.status === 'open' ? `Period ends ${formatDate(f.period_to)}` : next ? `Next: ${next.label.toLowerCase()} (${whoText(next, staff).toLowerCase()}) by ${formatDate(next.due)}` : 'All done';
  return `<details class="filing" id="filing-${esc(f.code)}-${esc(f.period_from)}" ${open ? 'open' : ''}><summary>
      <span class="filing-title"><strong>${esc(returnName(f.code, scheme, f.name))}</strong> ${esc(periodLabel(f.period_from, f.period_to))}</span>
      <span class="filing-next muted">${esc(nextText)}</span>
      <span class="filing-due">Deadline ${esc(formatDate(f.deadline))}</span>${chip(f.status)}</summary>
    ${stepper(f, tenantId, staff, (s) => next && next.key === s.key)}${f.deadline_note ? `<div class="filing-note">${esc(f.deadline_note)}</div>` : ''}</details>`;
}

/** The Filings page: tabs per return, then each period's timeline. */
export function filingsPage(data, { staff = false, tab = null, due = null, today = '' } = {}) {
  const scheme = data.tenant?.eu_scheme;
  const codes = [...new Set(data.filings.map((f) => f.code))];
  const current = codes.includes(tab) ? tab : codes[0];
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
  const body = live.map((f) => filingCard(f, scheme, data.tenant.id, staff, f === firstOpen)).join('')
    + (done.length ? `<div class="filing-group-label">Filed</div>${done.map((f) => filingCard(f, scheme, data.tenant.id, staff, false)).join('')}` : '');
  void today;
  return out + `<section class="card list-card">${cardHead(ICONS.flag, 'Filing calendar', staff ? 'Each return from period end to payment. Tick steps as they are done; filed returns and payment proofs tick themselves when uploaded.' : 'Where each return is, and what we need from you')}
    ${tabs}<div class="filings">${body}</div></section>`;
}
