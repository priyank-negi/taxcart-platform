import { createApi } from './api.js';
import { ICONS } from './icons.js';
import { filingsPage, dueStrip, reportTable } from './filings.js';
import { esc, PERIODS, periodRange, emptyState, errorState, salesTaxReport, salesTaxCsv, csvFileName, clientCard, countryOptions, defaultFilingCurrency, EU27, tempPasswordNotice, returnsPage, guessFromFileName, kindVisibleByDefault, reviewCsv, ordersCsv, toggleFolded } from './format.js';

const root = document.getElementById('app');
const freshLogin = (info = '') => ({ busy: false, error: '', info, email: '' });
const freshPassword = () => ({ busy: false, error: '' });
const freshForgot = (email = '') => ({ busy: false, error: '', sent: '', email });

const state = {
  screen: 'boot', // boot | login | forgot | reset | password | app
  login: freshLogin(),
  forgot: freshForgot(),
  resetToken: '',
  password: freshPassword(),
  session: null,
  tenantId: null,
  view: 'sales', // sales | clients | account
  period: { key: 'last_month', ...periodRange('last_month') },
  report: { status: 'idle', data: null, error: '' },
  admin: { status: 'idle', tenants: [], drafts: {}, notice: null, error: '' },
  team: { status: 'idle', staff: [], me: null, notice: null, error: '' },
  preview: false, // staff seeing the report as the client's logins see it
  returns: { status: 'idle', data: null, error: '', notice: null, busy: false, pending: [], tab: null, editing: null },
  filings: { status: 'idle', data: null, due: null, error: '', tab: null, tenantId: null, focus: null, report: null, issueFor: null, busy: false, info: '' },
};
let token = 0; // guards against an older response overwriting a newer screen
const OPTIONS = countryOptions();

const api = createApi({
  onUnauthorized: () => {
    // Only someone who was signed in is told their session ended; a first visit just shows the form.
    if (state.screen === 'app' || state.screen === 'password') { state.session = null; state.login = freshLogin('Your session has ended. Please sign in again.'); setScreen('login'); }
  },
  onPasswordChangeRequired: () => { if (state.screen !== 'password') { state.password = freshPassword(); setScreen('password'); } },
});

function setScreen(screen) { state.screen = screen; render(); }
const brand = (dark = false) => `<div class="brand"><div class="brand-mark${dark ? ' dark' : ''}">${ICONS.mark}</div><span class="brand-name">Taxcart</span></div>`;
const isStaff = () => !!state.session?.user.is_staff;
const staffTools = () => isStaff() && !state.preview;
const currentTenant = () => state.session?.tenants.find((t) => t.id === state.tenantId) ?? null;

/* ---------------------------------------------------------------- sign-in */
function loginShell(title, sub, form) {
  const stat = (n, label) => `<div><div class="side-stat-num">${esc(n)}</div><div class="side-stat-label">${esc(label)}</div></div>`;
  return `<div class="login-wrap">
    <div class="login-side">
      <div class="login-side-top">${brand()}</div>
      <div class="login-hero-figure"><div class="login-hero-num">Sales tax,<br>handled.</div><div class="login-hero-label">Your sales and the tax collected on them, country by country, kept up to date for you.</div></div>
      <div class="login-side-bottom">${stat('By country', 'And by state in the US')}${stat('By rate', 'Each tax shown separately')}${stat('After refunds', 'Refunds counted when they happen')}</div>
    </div>
    <main class="login-form-side"><div class="login-form">
      <div class="login-form-brand">${brand(true)}</div>
      <h1>${esc(title)}</h1><div class="sub">${esc(sub)}</div>${form}
    </div></main>
  </div>`;
}

function renderLogin() {
  const l = state.login;
  const err = l.error ? `<div class="form-error" role="alert">${esc(l.error)}</div>` : '';
  const info = l.info ? `<div class="form-info" role="status">${esc(l.info)}</div>` : '';
  return loginShell('Sign in', 'Use the email and password for your Taxcart account.', `<form id="login-form" novalidate>
    <label class="field-label" for="email">Email</label>
    <div class="field-box">${ICONS.mail}<input id="email" name="email" type="email" inputmode="email" autocomplete="username" placeholder="you@company.com" value="${esc(l.email)}" required autofocus></div>
    <label class="field-label" for="password">Password</label>
    <div class="field-box">${ICONS.key}<input id="password" name="password" type="password" autocomplete="current-password" required></div>
    ${err}${info}
    <button class="btn btn-primary" type="submit" ${l.busy ? 'disabled' : ''}>${l.busy ? 'Signing in…' : 'Sign in'}</button>
    <button class="btn btn-ghost" type="button" data-action="forgot">Forgot your password?</button>
  </form>`);
}

function renderForgot() {
  const f = state.forgot;
  const err = f.error ? `<div class="form-error" role="alert">${esc(f.error)}</div>` : '';
  const sent = f.sent ? `<div class="form-info" role="status">${esc(f.sent)}</div>` : '';
  return loginShell('Reset your password', 'Enter the email you sign in with and we will email you a link to choose a new password.', `<form id="forgot-form" novalidate>
    <label class="field-label" for="email">Email</label>
    <div class="field-box">${ICONS.mail}<input id="email" name="email" type="email" inputmode="email" autocomplete="username" placeholder="you@company.com" value="${esc(f.email)}" required autofocus></div>
    ${err}${sent}
    <button class="btn btn-primary" type="submit" ${f.busy ? 'disabled' : ''}>${f.busy ? 'Sending…' : (f.sent ? 'Send another link' : 'Email me a link')}</button>
    <button class="btn btn-ghost" type="button" data-action="back-to-login">Back to sign in</button>
  </form>`);
}

function resetForm() {
  const p = state.password;
  const err = p.error ? `<div class="form-error" role="alert">${esc(p.error)}</div>` : '';
  return `<form id="reset-form" novalidate>
    <label class="field-label" for="new">New password</label>
    <div class="field-box">${ICONS.key}<input id="new" name="new" type="password" autocomplete="new-password" minlength="12" required autofocus></div>
    <label class="field-label" for="again">New password again</label>
    <div class="field-box">${ICONS.key}<input id="again" name="again" type="password" autocomplete="new-password" minlength="12" required></div>
    ${err}
    <button class="btn btn-primary" type="submit" ${p.busy ? 'disabled' : ''}>${p.busy ? 'Saving…' : 'Save new password'}</button>
    <p class="otp-note">Use at least 12 characters. A few unrelated words work well.</p>
    <button class="btn btn-ghost" type="button" data-action="forgot">Ask for a new link</button>
  </form>`;
}

function passwordForm(forced) {
  const p = state.password;
  const err = p.error ? `<div class="form-error" role="alert">${esc(p.error)}</div>` : '';
  const ok = p.done ? '<div class="form-info" role="status">Your password has been changed.</div>' : '';
  return `<form id="password-form" class="${forced ? '' : 'narrow-form'}" novalidate>
    <label class="field-label" for="current">${forced ? 'Temporary password' : 'Current password'}</label>
    <div class="field-box">${ICONS.key}<input id="current" name="current" type="password" autocomplete="current-password" required ${forced ? 'autofocus' : ''}></div>
    <label class="field-label" for="new">New password</label>
    <div class="field-box">${ICONS.key}<input id="new" name="new" type="password" autocomplete="new-password" minlength="12" required></div>
    <label class="field-label" for="again">New password again</label>
    <div class="field-box">${ICONS.key}<input id="again" name="again" type="password" autocomplete="new-password" minlength="12" required></div>
    ${err}${ok}
    <button class="btn btn-primary" type="submit" ${p.busy ? 'disabled' : ''}>${p.busy ? 'Saving…' : 'Save new password'}</button>
    <p class="otp-note">Use at least 12 characters. A few unrelated words work well.</p>
    ${forced ? '<button class="btn btn-ghost" type="button" data-action="logout">Sign out</button>' : ''}
  </form>`;
}

/* ---------------------------------------------------------------- app shell */
function renderShell() {
  const s = state.session;
  const tenant = currentTenant();
  const picker = s.tenants.length > 1
    ? `<label class="visually-hidden" for="tenant">Company</label><select id="tenant" class="filter-select side-select">${s.tenants.map((t) => `<option value="${esc(t.id)}" ${t.id === state.tenantId ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}</select>`
    : '';
  const nav = (key, label, icon) => `<button class="nav-item ${state.view === key ? 'active' : ''}" data-action="nav" data-view="${key}">${icon}<span>${label}</span></button>`;
  return `<div class="shell">
    <aside class="sidebar">${brand()}${picker}
      <nav>${nav('sales', 'Sales &amp; tax', ICONS.sales)}${nav('filings', 'Filings', ICONS.flag)}${nav('returns', 'Returns', ICONS.store)}${staffTools() ? nav('clients', 'Clients', ICONS.clients) + nav('team', 'Team', ICONS.shield) : ''}</nav>
      <div class="sidebar-footer">
        <div class="viewer-company">${esc(staffTools() ? 'Taxcart staff' : tenant?.name ?? '')}</div><div class="viewer-label">${esc(state.preview ? 'Client view (preview)' : s.user.email)}</div>
        ${isStaff() && tenant ? `<button class="switch-btn ${state.preview ? 'on' : ''}" data-action="toggle-preview">${ICONS.globe}<span>${state.preview ? 'Back to staff view' : 'View as client'}</span></button>` : ''}
        <button class="switch-btn ${state.view === 'account' ? 'on' : ''}" data-action="nav" data-view="account">${ICONS.key}<span>Change password</span></button>
        <button class="switch-btn" data-action="logout">${ICONS.logout}<span>Sign out</span></button>
      </div>
    </aside>
    <main class="main" id="main" tabindex="-1">${renderMain()}</main>
  </div>`;
}

const head = (title, sub, right = '') => `<div class="page-head"><div><h1 class="page-title">${title}</h1><p class="page-sub">${esc(sub)}</p></div>${right}</div>`;

function periodControls() {
  const p = state.period;
  const custom = p.key === 'custom'
    ? `<label class="visually-hidden" for="from">From</label><input class="filter-select" type="date" id="from" value="${esc(p.from)}">
       <label class="visually-hidden" for="to">To</label><input class="filter-select" type="date" id="to" value="${esc(p.to)}">
       <button class="btn-inline" data-action="apply-period">Show</button>`
    : '';
  return `<div class="toolbar period"><label class="visually-hidden" for="period">Period</label>
    <select id="period" class="filter-select">${PERIODS.map(([k, label]) => `<option value="${k}" ${k === p.key ? 'selected' : ''}>${label}</option>`).join('')}</select>${custom}
    ${state.report.status === 'ready' && state.report.data.status === 'ready' ? '<button class="btn-inline" data-action="fold-all">Hide all details</button><button class="btn-inline" data-action="unfold-all">Show all</button><button class="btn-inline" data-action="download-csv">Download all countries</button>' : ''}</div>`;
}

function renderMain() {
  if (state.view === 'account') return head('Change password', 'Changing it signs you out on your other devices.') + passwordForm(false);
  if (state.view === 'clients') return renderClients();
  if (state.view === 'team') return renderTeam();
  if (state.view === 'returns') return renderReturns();
  if (state.view === 'filings') return renderFilings();
  const tenant = currentTenant();
  if (!tenant) {
    return head('Sales &amp; tax', '') + emptyState(isStaff() ? 'No clients yet. Add your first client under Clients.' : 'No company is linked to this login yet. Please contact your Taxcart representative.');
  }
  const r = state.report;
  const top = head('Sales &amp; tax', `${tenant.name}: sales and the tax collected on them, by country.`, periodControls());
  if (r.status === 'error') return top + errorState(r.error);
  if (r.status !== 'ready') {
    // Only mention a wait if there really is one.
    setTimeout(() => { const el = document.querySelector('.loading[data-report]'); if (el) el.textContent = 'Still working on it. A long period can take up to a minute.'; }, 8000);
    return `${top}<div class="loading" role="status" data-report>Loading…</div>`;
  }
  const banner = state.preview ? `<div class="sync-note preview-note">You are seeing this report the way ${esc(tenant.name)}'s logins see it. Staff-only checks are hidden. <button class="btn-inline" data-action="toggle-preview">Back to staff view</button></div>` : '';
  return top + banner + stripFor(tenant) + salesTaxReport(r.data, { staff: staffTools() });
}

const today = () => new Date().toISOString().slice(0, 10);
const stripFor = (tenant) => (state.filings.tenantId === tenant.id && state.filings.data ? dueStrip(state.filings.data, today(), staffTools()) : '');

function renderFilings() {
  const tenant = currentTenant();
  if (!tenant) return head('Filings', '') + emptyState('No company is linked to this login yet.');
  const f = state.filings;
  const top = head('Filings', `${tenant.name}: every return, its deadline and what happens before it.`);
  if (f.status === 'error') return top + errorState(f.error);
  if (f.status !== 'ready' || f.tenantId !== tenant.id) return `${top}<div class="loading" role="status">Loading…</div>`;
  const note = f.notice ? `<div class="form-error spaced" role="status">${esc(f.notice)}</div>` : '';
  const info = f.info ? `<div class="form-info spaced" role="status">${esc(f.info)}</div>` : '';
  f.notice = null; f.info = '';
  return top + note + info + filingsPage(f.data, { staff: staffTools(), tab: f.tab, due: staffTools() ? f.due : null, today: today(),
    readOnly: state.preview, report: f.report, issueFor: f.issueFor, busy: f.busy });
}

/** Do something to one filing, then show its new state with that filing still open. */
async function filingAction(el, work) {
  const f = state.filings, key = `${el.dataset.code}-${el.dataset.period}`;
  if (f.busy) return;
  const ref = { tenant: el.dataset.tenant, code: el.dataset.code, period_from: el.dataset.period };
  const repaint = () => { paintMain(); const box = document.getElementById(`filing-${key}`); if (box) box.open = true; };
  f.busy = true; repaint();
  try {
    const r = await work(ref, key);
    if (r?.filings) f.data.filings = r.filings;
    if (r?.info) f.info = r.info;
  } catch (e) { f.notice = e.message; }
  f.busy = false; repaint();
}
const readAsBase64 = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result).split(',')[1] ?? '');
  reader.onerror = () => reject(new Error('The file could not be read.'));
  reader.readAsDataURL(file);
});

async function loadFilings({ quiet = false } = {}) {
  const tenant = currentTenant();
  if (!tenant) return;
  const f = state.filings;
  if (!quiet) { f.status = 'loading'; f.report = null; f.issueFor = null; paintMain(); }
  try {
    const [data, due] = await Promise.all([api.filings(tenant.id, state.preview), isStaff() && state.view === 'filings' ? api.filingsDue() : Promise.resolve(f.due)]);
    Object.assign(f, { status: 'ready', data, due, tenantId: tenant.id, error: '' });
  } catch (e) {
    if (state.screen !== 'app') return;
    Object.assign(f, { status: 'error', error: e.message });
  }
  if (state.view === 'filings' || state.view === 'sales') paintMain();
  if (f.focus && state.view === 'filings') {
    const el = document.getElementById(`filing-${f.focus}`);
    if (el) { el.open = true; el.scrollIntoView({ block: 'center' }); }
    f.focus = null;
  }
}

function renderReturns() {
  const tenant = currentTenant();
  if (!tenant) return head('Returns', '') + emptyState('No company is linked to this login yet.');
  const r = state.returns;
  const top = head('Returns', `${tenant.name}: how often each return is filed, and a copy of every return we have lodged.`);
  if (r.status === 'error') return top + errorState(r.error);
  if (r.status !== 'ready') return `${top}<div class="loading" role="status">Loading…</div>`;
  const banner = state.preview ? `<div class="sync-note preview-note">You are seeing this page the way ${esc(tenant.name)}'s logins see it. <button class="btn-inline" data-action="toggle-preview">Back to staff view</button></div>` : '';
  return top + banner + returnsPage(r.data, { staff: staffTools(), notice: r.notice, busy: r.busy, pending: r.pending, tab: r.tab, editing: r.editing });
}

function renderTeam() {
  const t = state.team;
  const top = head('Team', 'Taxcart staff logins. Staff see every client and can change client settings.');
  const n = t.notice;
  const msg = n?.text ? `<div class="${n.error ? 'form-error' : 'form-info'} spaced" role="status">${esc(n.text)}</div>` : '';
  const temp = n?.password ? tempPasswordNotice(n) : '';
  const add = `<form class="card add-client" id="add-staff" novalidate><label class="field-label" for="new-staff">Add a staff login</label>
    <div class="inline-form"><input class="text-input" id="new-staff" name="email" type="email" placeholder="name@taxcart.com.au" autocomplete="off"><button class="btn-inline" type="submit">Add staff</button></div>
    <div class="muted spaced">We email them a link to choose their password. The link works for 7 days; after that they can use "Forgot your password?" on the sign-in page.</div>${msg}${temp}</form>`;
  if (t.status === 'error') return top + errorState(t.error);
  if (t.status !== 'ready') return `${top}<div class="loading" role="status">Loading…</div>`;
  const status = (u) => u.disabled ? '<span class="status-chip ended">Disabled</span>' : u.must_change_password ? '<span class="status-chip approaching">Awaiting first sign-in</span>' : '<span class="status-chip registered">Active</span>';
  const rows = t.staff.map((u) => `<div class="user-row"><span class="user-email">${esc(u.email)}${u.id === t.me ? ' <span class="muted">(you)</span>' : ''}</span>${status(u)}
    <span class="user-actions">${u.id === t.me ? '' : `<button class="link-btn" data-action="reset-staff" data-user="${esc(u.id)}">Reset password</button>
    <button class="link-btn" data-action="toggle-staff" data-user="${esc(u.id)}" data-disabled="${u.disabled ? '1' : '0'}">${u.disabled ? 'Enable' : 'Disable'}</button>
    <button class="link-btn danger" data-action="remove-staff" data-user="${esc(u.id)}" title="Keeps their login for any client it is linked to">Remove from team</button>`}</span></div>`).join('');
  return top + add + `<section class="card list-card"><div class="client-body"><div class="field-label">Staff logins</div><div class="user-list">${rows}</div></div></section>`;
}

function renderClients() {
  const a = state.admin;
  const top = head('Clients', 'Set up each client: where their sales come from, which countries they report, and who can sign in.');
  const add = `<form class="card add-client" id="add-client" novalidate><label class="field-label" for="new-client">Add a client</label>
    <div class="inline-form"><input class="text-input" id="new-client" name="name" placeholder="Company name" maxlength="120" autocomplete="off"><button class="btn-inline" type="submit">Add client</button></div>
    ${a.notice && !a.notice.tenant && a.notice.text ? `<div class="${a.notice.error ? 'form-error' : 'form-info'} spaced" role="status">${esc(a.notice.text)}</div>` : ''}</form>`;
  if (a.status === 'error') return top + errorState(a.error);
  if (a.status !== 'ready') return `${top}<div class="loading" role="status">Loading…</div>`;
  const cards = a.tenants.map((t) => clientCard(t, a.drafts[t.id], OPTIONS, a.notice)).join('');
  return top + add + (cards || emptyState('No clients yet.'));
}

/* ---------------------------------------------------------------- loading */
function paintMain() {
  const main = document.getElementById('main');
  if (main && state.screen === 'app') main.innerHTML = renderMain();
}

async function loadReport() {
  const my = ++token;
  const tenant = currentTenant();
  if (!tenant || state.view !== 'sales') return;
  state.report = { status: 'loading', data: null, error: '' };
  paintMain();
  try {
    const data = await api.salesTax({ tenant: tenant.id, from: state.period.from, to: state.period.to });
    if (my !== token) return;
    state.report = { status: 'ready', data, error: '' };
  } catch (e) {
    if (my !== token || state.screen !== 'app') return;
    state.report = { status: 'error', data: null, error: e.message };
  }
  paintMain();
}

const draftOf = (t) => ({ name: t.name, shop_domain: t.shop_domain ?? '', eu_scheme: t.eu_scheme ?? '', crm_account: t.crm_account_id ?? '', countries: t.countries.map((c) => ({ ...c })) });

function putTenant(t, keepDraft = false) {
  const a = state.admin;
  const i = a.tenants.findIndex((x) => x.id === t.id);
  if (i >= 0) a.tenants[i] = t; else a.tenants.push(t);
  a.tenants.sort((x, y) => x.name.localeCompare(y.name));
  if (!keepDraft || !a.drafts[t.id]) a.drafts[t.id] = draftOf(t);
}

async function loadClients() {
  const my = ++token;
  state.admin = { ...state.admin, status: 'loading', error: '' };
  paintMain();
  try {
    const { tenants } = await api.admin.tenants();
    if (my !== token) return;
    state.admin = { status: 'ready', tenants: [], drafts: {}, notice: state.admin.notice, error: '' };
    tenants.forEach((t) => putTenant(t));
  } catch (e) {
    if (my !== token || state.screen !== 'app') return;
    state.admin = { ...state.admin, status: 'error', error: e.message };
  }
  paintMain();
}

async function loadReturns() {
  const my = ++token;
  const tenant = currentTenant();
  if (!tenant || state.view !== 'returns') return;
  state.returns = { ...state.returns, status: 'loading', error: '' };
  paintMain();
  try {
    const data = await api.returns(tenant.id);
    if (my !== token) return;
    state.returns = { ...state.returns, status: 'ready', data, error: '' };
  } catch (e) {
    if (my !== token || state.screen !== 'app') return;
    state.returns = { ...state.returns, status: 'error', error: e.message };
  }
  paintMain();
}
const returnsNotice = (text, error = false) => { state.returns.notice = { text, error }; paintMain(); };

async function loadTeam() {
  const my = ++token;
  state.team = { ...state.team, status: 'loading', error: '' };
  paintMain();
  try {
    const r = await api.admin.staff();
    if (my !== token) return;
    state.team = { ...state.team, status: 'ready', staff: r.staff, me: r.me, error: '' };
  } catch (e) {
    if (my !== token || state.screen !== 'app') return;
    state.team = { ...state.team, status: 'error', error: e.message };
  }
  paintMain();
}
function teamResult(r, text = '') {
  if (r.emailed) text = text || `We have emailed ${r.email} a link to choose their password (it works for 7 days).`;
  state.team = { ...state.team, status: 'ready', staff: r.staff, me: r.me,
    notice: r.temporary_password ? { text, email: r.email, password: r.temporary_password } : { text } };
  paintMain();
}
const teamError = (e) => { state.team.notice = { text: e.message, error: true }; paintMain(); };

const load = () => (state.view === 'clients' ? loadClients() : state.view === 'team' ? loadTeam() : state.view === 'returns' ? loadReturns() : state.view === 'filings' ? loadFilings() : state.view === 'sales' ? (loadReport(), loadFilings({ quiet: true })) : undefined);

/** Copy what is typed in a client card into its draft, so a repaint does not lose it. */
function syncDraft(tenantId) {
  const d = state.admin.drafts[tenantId];
  const name = document.getElementById(`name-${tenantId}`), shop = document.getElementById(`shop-${tenantId}`);
  if (d && name && shop) { d.name = name.value; d.shop_domain = shop.value; }
  const scheme = document.getElementById(`scheme-${tenantId}`);
  if (d && scheme) d.eu_scheme = scheme.value;
  const crm = document.getElementById(`crm-${tenantId}`);
  if (d && crm) d.crm_account = crm.value;
  if (d) {
    document.querySelectorAll(`[data-action="set-included"][data-tenant="${tenantId}"]`).forEach((el) => {
      const c = d.countries[Number(el.dataset.index)];
      if (c) c.vat_included_rate = el.value.trim() || null;
    });
  }
}
const syncAllDrafts = () => Object.keys(state.admin.drafts).forEach(syncDraft);
function notify(tenant, text, extra = {}) { state.admin.notice = { tenant, text, ...extra }; paintMain(); }

/** Refresh the tenant list in the sidebar after staff add or rename a client. */
async function refreshSession() {
  try { state.session = await api.session(); chooseDefaults(); if (state.screen === 'app') { syncAllDrafts(); render(); } } catch { /* handled by the api hooks */ }
}

/* ---------------------------------------------------------------- boot / render */
function chooseDefaults() {
  const s = state.session;
  state.tenantId = (s.tenants.find((t) => t.id === state.tenantId) ?? s.tenants[0])?.id ?? null;
  if ((state.view === 'clients' || state.view === 'team') && !isStaff()) state.view = 'sales';
}

async function boot() {
  // A reset link carries its token after #reset= so it never reaches server logs. Take it out of the address bar.
  const m = location.hash.match(/^#reset=([A-Za-z0-9_-]{20,200})$/);
  if (m) {
    state.resetToken = m[1];
    history.replaceState(null, '', location.pathname + location.search);
    state.password = freshPassword();
    return setScreen('reset');
  }
  try {
    state.session = await api.session();
    if (state.session.user.must_change_password) { state.password = freshPassword(); return setScreen('password'); }
    chooseDefaults();
    if (isStaff() && state.session.tenants.length === 0) state.view = 'clients';
    setScreen('app');
    load();
  } catch (e) {
    if (e.status === 401) return setScreen('login');
    if (e.code === 'password_change_required') return;
    root.innerHTML = loginShell('We are having trouble', e.message, '<button class="btn btn-primary" data-action="reload">Try again</button>');
  }
}

function render() {
  root.innerHTML = state.screen === 'login' ? renderLogin()
    : state.screen === 'forgot' ? renderForgot()
    : state.screen === 'reset' ? loginShell('Choose a new password', 'Choose a new password for your Taxcart login. You will be signed in straight after.', resetForm())
    : state.screen === 'password' ? loginShell('Choose your password', 'You signed in with a temporary password. Choose your own to continue.', passwordForm(true))
    : state.screen === 'app' ? renderShell()
    : '<div class="loading" role="status">Loading…</div>';
}

/* ---------------------------------------------------------------- events */
async function submitLogin(form) {
  const l = state.login;
  if (l.busy) return;
  const email = form.elements.email.value.trim(), password = form.elements.password.value;
  if (!email || !password) { Object.assign(l, { email, error: 'Enter your email and password.', info: '' }); return render(); }
  Object.assign(l, { email, busy: true, error: '', info: '' }); render();
  try {
    await api.login(email, password);
    state.login = freshLogin();
    await boot();
  } catch (e) {
    Object.assign(l, { busy: false, error: e.message }); render();
  }
}

async function submitPassword(form) {
  const p = state.password;
  if (p.busy) return;
  const current = form.elements.current.value, next = form.elements.new.value, again = form.elements.again.value;
  const fail = (error) => { Object.assign(p, { busy: false, error, done: false }); state.screen === 'app' ? paintMain() : render(); };
  if (!current || !next) return fail('Fill in all three boxes.');
  if (next !== again) return fail('The two new passwords do not match.');
  Object.assign(p, { busy: true, error: '', done: false }); state.screen === 'app' ? paintMain() : render();
  try {
    await api.changePassword(current, next);
    if (state.screen === 'password') { state.password = freshPassword(); return boot(); }
    state.password = { busy: false, error: '', done: true }; paintMain();
  } catch (e) { fail(e.message); }
}

async function submitForgot(form) {
  const f = state.forgot;
  if (f.busy) return;
  const email = form.elements.email.value.trim();
  if (!email) { Object.assign(f, { email, error: 'Enter the email you sign in with.', sent: '' }); return render(); }
  Object.assign(f, { email, busy: true, error: '' }); render();
  try {
    const r = await api.forgot(email);
    Object.assign(f, { busy: false, sent: r.message });
  } catch (e) { Object.assign(f, { busy: false, error: e.message, sent: '' }); }
  render();
}

async function submitReset(form) {
  const p = state.password;
  if (p.busy) return;
  const next = form.elements.new.value, again = form.elements.again.value;
  const fail = (error) => { Object.assign(p, { busy: false, error }); render(); };
  if (!next) return fail('Enter a new password.');
  if (next !== again) return fail('The two passwords do not match.');
  Object.assign(p, { busy: true, error: '' }); render();
  try {
    await api.resetPassword(state.resetToken, next);
    state.resetToken = ''; state.password = freshPassword();
    await boot();
  } catch (e) { fail(e.message); }
}

root.addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const form = ev.target;
  syncAllDrafts();
  if (form.id === 'login-form') return submitLogin(form);
  if (form.id === 'password-form') return submitPassword(form);
  if (form.id === 'forgot-form') return submitForgot(form);
  if (form.id === 'reset-form') return submitReset(form);
  if (form.id === 'add-client') {
    const name = form.elements.name.value.trim();
    if (!name) return notify(null, 'Enter the company name.', { error: true });
    try {
      const { tenant } = await api.admin.createTenant(name);
      putTenant(tenant); notify(tenant.id, 'Client added. Connect their store, choose their countries, then add a login.');
      refreshSession();
    } catch (e) { notify(null, e.message, { error: true }); }
  } else if (form.id === 'calc-issue') {
    const comment = form.elements.comment.value.trim();
    if (!comment) return;
    await filingAction(form, async (ref) => { const r = await api.decide({ ...ref, decision: 'issue', file_id: form.dataset.file, comment }); state.filings.issueFor = null; return { ...r, info: 'Thanks. Our team has been told and will check it.' }; });
  } else if (form.id === 'add-staff') {
    const email = form.elements.email.value.trim();
    if (!email) { state.team.notice = { text: 'Enter an email address.', error: true }; return paintMain(); }
    try { teamResult(await api.admin.addStaff(email)); } catch (e) { teamError(e); }
  } else if (form.dataset.form === 'add-user') {
    const id = form.dataset.tenant, email = form.elements.email.value.trim();
    if (!email) return notify(id, 'Enter an email address.', { error: true });
    try {
      const r = await api.admin.addUser(id, email);
      putTenant(r.tenant, true);
      if (r.emailed) notify(id, `Login added. We have emailed ${r.email} a link to choose their password (it works for 7 days).`);
      else notify(id, r.temporary_password ? '' : `${r.email} already has a login, so they keep their existing password.`, r.temporary_password ? { email: r.email, password: r.temporary_password } : {});
    } catch (e) { notify(id, e.message, { error: true }); }
  }
});

root.addEventListener('input', (ev) => {
  if (ev.target.id === 'report-search' && state.filings.report) document.getElementById('report-rows').innerHTML = reportTable(state.filings.report.data, ev.target.value);
});
root.addEventListener('change', async (ev) => {
  const el = ev.target;
  if (el.id === 'tenant') {
    state.tenantId = el.value; state.returns.notice = null;
    if (state.view === 'returns') return loadReturns();
    if (state.view === 'filings') return loadFilings();
    loadFilings({ quiet: true });
    if (state.view !== 'sales') { state.view = 'sales'; render(); }
    loadReport();
  }
  else if (el.dataset.receipt) {
    const file = el.files?.[0];
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) { state.filings.notice = 'The file is larger than 10 MB.'; paintMain(); return; }
    await filingAction(el, async (ref) => ({ ...await api.receipt({ ...ref, filename: file.name, content: await readAsBase64(file) }), info: 'Receipt received. Our team will check it before the return is filed.' }));
  }
  else if (el.id === 'doc-files') {
    const known = new Set((state.returns.data?.schedule ?? []).map((c) => c.country));
    if ((state.returns.data?.schedule ?? []).filter((c) => EU27.includes(c.country)).length >= 2) known.add('EU');
    for (const file of el.files ?? []) {
      const g = guessFromFileName(file.name);
      state.returns.pending.push({ file, name: file.name, size: file.size, kind: g.kind, country: known.has(g.country) ? g.country : '',
        from: g.from, to: g.to, visible: kindVisibleByDefault(g.kind), error: '' });
    }
    el.value = ''; state.returns.notice = null; paintMain();
  }
  else if (el.dataset.pending !== undefined) {
    const p = state.returns.pending[Number(el.dataset.pending)];
    if (p) {
      const f = el.dataset.field;
      p[f] = f === 'visible' ? el.checked : el.value;
      if (f === 'kind') { p.visible = kindVisibleByDefault(el.value); paintMain(); }
    }
  }
  else if (el.id === 'period') {
    const range = periodRange(el.value);
    state.period = range ? { key: el.value, ...range } : { ...state.period, key: 'custom' };
    paintMain();
    if (range) loadReport();
  } else if (el.dataset.action === 'set-currency') {
    syncDraft(el.dataset.tenant);
    state.admin.drafts[el.dataset.tenant].countries[Number(el.dataset.index)].filing_currency = el.value || null;
  } else if (el.dataset.action === 'set-since') {
    syncDraft(el.dataset.tenant);
    const list = state.admin.drafts[el.dataset.tenant].countries, row = list[Number(el.dataset.index)];
    const euRow = (c) => EU27.includes(c.country) && c.filing_currency === 'EUR';
    // EU member states share one IOSS / OSS registration, so they share its start date.
    (euRow(row) ? list.filter(euRow) : [row]).forEach((c) => { c.registered_from = el.value || null; });
    if (euRow(row)) paintMain();
  } else if (el.dataset.action === 'set-regions') {
    syncDraft(el.dataset.tenant);
    state.admin.drafts[el.dataset.tenant].countries[Number(el.dataset.index)].registered_regions =
      el.value.split(/[\s,;]+/).map((x) => x.trim().toUpperCase()).filter(Boolean);
  } else if (el.dataset.action === 'set-frequency') {
    syncDraft(el.dataset.tenant);
    const list = state.admin.drafts[el.dataset.tenant].countries, row = list[Number(el.dataset.index)];
    // EU member states filed in EUR share one IOSS / OSS return, so they share one frequency.
    const euRow = (c) => EU27.includes(c.country) && c.filing_currency === 'EUR';
    (euRow(row) ? list.filter(euRow) : [row]).forEach((c) => { c.filing_frequency = el.value || null; });
    if (euRow(row)) paintMain();
  } else if (el.dataset.action === 'set-included') {
    syncDraft(el.dataset.tenant);
  } else if (el.dataset.action === 'toggle-split') {
    syncDraft(el.dataset.tenant);
    state.admin.drafts[el.dataset.tenant].countries[Number(el.dataset.index)].split_by_region = el.checked;
  }
});

root.addEventListener('click', async (ev) => {
  const el = ev.target.closest('[data-action]');
  if (!el || el.tagName === 'INPUT' || el.tagName === 'SELECT') return;
  const a = el.dataset.action, id = el.dataset.tenant, admin = state.admin;
  syncAllDrafts(); // keep anything typed in the client cards before this action repaints them
  if (a === 'reload') location.reload();
  else if (a === 'forgot') { state.forgot = freshForgot(document.getElementById('email')?.value.trim() ?? state.login.email); setScreen('forgot'); }
  else if (a === 'back-to-login') { state.login = freshLogin(); state.login.email = state.forgot.email; setScreen('login'); }
  else if (a === 'retry') load();
  else if (a === 'nav') { state.view = el.dataset.view; state.password = freshPassword(); admin.notice = null; state.team.notice = null; render(); load(); }
  else if (a === 'toggle-preview') {
    state.preview = !state.preview;
    state.filings.status = 'idle'; state.filings.report = null;   // the client's version is loaded afresh
    if (!['returns', 'filings'].includes(state.view)) state.view = 'sales';
    render(); if (state.view === 'sales' && state.report.status !== 'ready') loadReport();
    if (state.view !== 'returns') loadFilings({ quiet: state.view === 'sales' });
  }
  else if (a === 'drop-pending') { state.returns.pending.splice(Number(el.dataset.index), 1); paintMain(); }
  else if (a === 'clear-pending') { state.returns.pending = []; state.returns.notice = null; paintMain(); }
  else if (a === 'upload-pending') {
    const tenant = currentTenant(), r = state.returns;
    if (r.busy) return;
    let done = 0;
    for (const p of r.pending) {
      p.error = '';
      if (p.kind === 'return' && (!p.country || !p.from || !p.to)) p.error = 'A filed return needs its country and period.';
      else if ((p.from && !p.to) || (!p.from && p.to) || (p.from && p.to < p.from)) p.error = 'Check the period dates.';
      else if (p.size > 10 * 1024 * 1024) p.error = 'Larger than 10 MB.';
    }
    if (r.pending.some((p) => p.error)) return returnsNotice('Fix the rows marked in red, then upload again.', true);
    r.busy = true; returnsNotice(`Uploading ${r.pending.length} files…`);
    for (const p of [...r.pending]) {
      try {
        const content = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result).split(',')[1] ?? '');
          reader.onerror = () => reject(new Error('The file could not be read.'));
          reader.readAsDataURL(p.file);
        });
        const res = await api.admin.uploadReturn(tenant.id, { kind: p.kind, visible_to_client: p.visible, country: p.country || null,
          period_from: p.from || null, period_to: p.to || null, filename: p.name, content });
        r.data.returns = res.returns; r.pending.splice(r.pending.indexOf(p), 1); done++;
      } catch (e) { p.error = e.message; }
      paintMain();
    }
    r.busy = false;
    returnsNotice(r.pending.length ? `Uploaded ${done}. ${r.pending.length} could not be uploaded, see the rows marked in red.` : `Uploaded ${done} ${done === 1 ? 'file' : 'files'}.`, r.pending.length > 0);
  }
  else if (a === 'toggle-share') {
    try { const res = await api.admin.shareReturn(el.dataset.return, el.dataset.visible !== '1'); state.returns.data.returns = res.returns; returnsNotice(el.dataset.visible !== '1' ? 'Shared with the client.' : 'Now visible to the team only.'); }
    catch (e) { returnsNotice(e.message, true); }
  }
  else if (a === 'delete-return') {
    if (!confirmDelete()) return;
    try { const r = await api.admin.deleteReturn(el.dataset.return); state.returns.data.returns = r.returns; returnsNotice('Return deleted.'); }
    catch (e) { returnsNotice(e.message, true); }
  }
  else if (a === 'reset-staff') { try { teamResult(await api.admin.resetStaff(el.dataset.user)); } catch (e) { teamError(e); } }
  else if (a === 'toggle-staff') {
    const disable = el.dataset.disabled !== '1';
    try { teamResult(await api.admin.setStaffDisabled(el.dataset.user, disable), disable ? 'Staff login disabled and signed out.' : 'Staff login enabled.'); } catch (e) { teamError(e); }
  }
  else if (a === 'tick-step') {
    const done = el.type === 'checkbox' ? el.checked : true;
    try {
      const r = await api.tickStep({ tenant: el.dataset.tenant, code: el.dataset.code, period_from: el.dataset.period, step: el.dataset.step, done });
      state.filings.data.filings = r.filings;
      state.filings.focus = `${el.dataset.code}-${el.dataset.period}`;
      paintMain();
      const box = document.getElementById(`filing-${state.filings.focus}`); if (box) box.open = true;
    } catch (e) { if (el.type === 'checkbox') el.checked = !done; state.filings.notice = e.message; paintMain(); }
  }
  else if (a === 'view-report') await filingAction(el, async (ref, key) => { state.filings.report = { key, data: await api.orderReport(ref) }; });
  else if (a === 'close-report') { const box = el.closest('.filing'); state.filings.report = null; paintMain(); const again = box && document.getElementById(box.id); if (again) again.open = true; }
  else if (a === 'share-report') await filingAction(el, async (ref) => { state.filings.report = null; return { ...await api.admin.shareReport(ref), info: 'Order report shared. The client can see it now.' }; });
  else if (a === 'notify-client') await filingAction(el, async (ref) => { const r = await api.admin.notifyClient({ ...ref, what: el.dataset.what }); return { ...r, info: `Emailed ${r.emailed.join(', ')}.` }; });
  else if (a === 'approve-calc') await filingAction(el, async (ref) => { const r = await api.decide({ ...ref, decision: 'approved', file_id: el.dataset.file }); state.filings.issueFor = null; return { ...r, info: 'Approval recorded.' }; });
  else if (a === 'open-issue') {
    const box = el.closest('.filing'), key = box.id.replace('filing-', '');
    state.filings.issueFor = state.filings.issueFor === key ? null : key;
    paintMain(); const again = document.getElementById(box.id); if (again) again.open = true;
    document.getElementById('issue-text')?.focus();
  }
  else if (a === 'returns-tab') { state.returns.tab = el.dataset.code; state.returns.editing = null; paintMain(); }
  else if (a === 'edit-doc') { state.returns.editing = el.dataset.return; paintMain(); }
  else if (a === 'cancel-doc') { state.returns.editing = null; paintMain(); }
  else if (a === 'save-doc') {
    const box = el.closest('[data-edit]'); const payload = {};
    box.querySelectorAll('[data-edit-field]').forEach((f) => { payload[f.dataset.editField] = f.value || null; });
    try { const res = await api.admin.updateReturn(el.dataset.return, payload); state.returns.data.returns = res.returns; state.returns.editing = null; returnsNotice('Saved.'); }
    catch (e) { returnsNotice(e.message, true); }
  }
  else if (a === 'filing-tab') { state.filings.tab = el.dataset.code; paintMain(); }
  else if (a === 'open-filing') {
    state.view = 'filings'; state.filings.tab = el.dataset.code; state.filings.focus = `${el.dataset.code}-${el.dataset.period}`;
    render(); loadFilings();
  }
  else if (a === 'goto-filing') {
    state.tenantId = el.dataset.tenant; state.filings.tab = el.dataset.code; state.filings.focus = `${el.dataset.code}-${el.dataset.period}`;
    render(); loadFilings();
  }
  else if (a === 'toggle-card') { toggleFolded(el.dataset.card); paintMain(); }
  else if (a === 'fold-all' || a === 'unfold-all') {
    for (const c of state.report.data?.countries ?? []) toggleFolded(EU27.includes(c.country) ? 'EU' : c.country, a === 'fold-all');
    paintMain();
  }
  else if (a === 'remove-staff') {
    try { teamResult(await api.admin.removeStaff(el.dataset.user), 'Removed from the team. They keep any client logins they had.'); } catch (e) { teamError(e); }
  }
  else if (a === 'apply-period') {
    const from = document.getElementById('from').value, to = document.getElementById('to').value;
    if (!from || !to || to < from) { state.report = { status: 'error', data: null, error: 'Choose a start date and an end date that is not before it.' }; return paintMain(); }
    state.period = { key: 'custom', from, to }; loadReport();
  } else if (a === 'logout') {
    try { await api.logout(); } catch { /* either way, show the sign-in screen */ }
    state.session = null; token++; state.login = freshLogin(); state.report = { status: 'idle', data: null, error: '' };
    state.admin = { status: 'idle', tenants: [], drafts: {}, notice: null, error: '' };
    state.team = { status: 'idle', staff: [], me: null, notice: null, error: '' }; state.preview = false;
    state.returns = { status: 'idle', data: null, error: '', notice: null, busy: false, pending: [] }; setScreen('login');
  } else if (a === 'add-country') {
    const code = document.getElementById(`add-country-${id}`).value;
    if (!code) return;
    const list = admin.drafts[id].countries;
    if (code === 'EU27') {
      // IOSS and OSS returns are in EUR for every member state, including those outside the euro.
      const have = new Set(list.map((c) => c.country));
      EU27.filter((c) => !have.has(c)).forEach((c) => list.push({ country: c, split_by_region: false, filing_currency: 'EUR', filing_frequency: 'monthly' }));
    } else {
      list.push({ country: code, split_by_region: code === 'US', filing_currency: defaultFilingCurrency(code) });
    }
    admin.notice = null; paintMain();
  } else if (a === 'remove-country') {
    admin.drafts[id].countries.splice(Number(el.dataset.index), 1); admin.notice = null; paintMain();
  } else if (a === 'save-tenant') {
    const d = admin.drafts[id];
    try {
      const { tenant } = await api.admin.updateTenant(id, { name: d.name, shop_domain: d.shop_domain, eu_scheme: d.eu_scheme || null, crm_account: d.crm_account, countries: d.countries });
      putTenant(tenant); notify(id, 'Saved.'); refreshSession();
    } catch (e) { notify(id, e.message, { error: true }); }
  } else if (a === 'reset-user') {
    try {
      const r = await api.admin.resetPassword(el.dataset.user);
      const owner = admin.tenants.find((t) => t.users.some((u) => u.id === el.dataset.user));
      await loadClientsQuietly();
      if (r.emailed) notify(owner?.id ?? null, `Password reset. We have emailed ${r.email} a link to choose a new one.`);
      else notify(owner?.id ?? null, '', { email: r.email, password: r.temporary_password });
    } catch (e) { notify(el.closest('[data-tenant-card]')?.dataset.tenantCard ?? null, e.message, { error: true }); }
  } else if (a === 'toggle-user') {
    const card = el.closest('[data-tenant-card]')?.dataset.tenantCard ?? null;
    try { await api.admin.setDisabled(el.dataset.user, el.dataset.disabled !== '1'); await loadClientsQuietly(); notify(card, 'Updated.'); }
    catch (e) { notify(card, e.message, { error: true }); }
  } else if (a === 'remove-user') {
    try { const { tenant } = await api.admin.removeUser(id, el.dataset.user); putTenant(tenant, true); notify(id, 'Login removed from this client.'); }
    catch (e) { notify(id, e.message, { error: true }); }
  } else if (a === 'download-csv') {
    const report = state.report.data;
    if (!report || report.status !== 'ready') return;
    // A leading byte-order mark makes Excel read accented names correctly.
    const country = el.dataset.country || null; // set on a country's own button, absent on "all countries"
    const url = URL.createObjectURL(new Blob(['\ufeff', salesTaxCsv(report, country)], { type: 'text/csv;charset=utf-8' }));
    const link = Object.assign(document.createElement('a'), { href: url, download: csvFileName(report, country) });
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } else if (a === 'download-review') {
    const report = state.report.data;
    if (!report?.review) return;
    saveCsv(reviewCsv(report.review, el.dataset.list), `${report.tenant.name} ${el.dataset.list} ${report.period.date_from} to ${report.period.date_to}.csv`);
  } else if (a === 'download-orders') {
    const tenant = currentTenant(), p = state.period;
    const label = el.textContent; el.textContent = 'Preparing…'; el.disabled = true;
    try {
      const data = await api.orders({ tenant: tenant.id, from: p.from, to: p.to });
      saveCsv(ordersCsv(data, data.shop), `${tenant.name} orders ${p.from} to ${p.to}.csv`);
      el.textContent = data.truncated ? 'Downloaded (first 20,000 orders)' : label;
    } catch (e) { el.textContent = e.message; }
    el.disabled = false;
  } else if (a === 'copy-temp') {
    const text = document.getElementById('temp-pass')?.textContent ?? '';
    try { await navigator.clipboard.writeText(text); el.textContent = 'Copied'; } catch { el.textContent = 'Select and copy'; }
  }
});

// A delete cannot be undone, so it is checked in the page rather than with a browser dialog.
let pendingDelete = null;
function confirmDelete() {
  const now = Date.now();
  if (pendingDelete && now - pendingDelete < 5000) { pendingDelete = null; return true; }
  pendingDelete = now; returnsNotice('Click Delete again within 5 seconds to remove this file for good.', true);
  return false;
}

function saveCsv(text, name) {
  const url = URL.createObjectURL(new Blob(['\ufeff', text], { type: 'text/csv;charset=utf-8' }));
  const link = Object.assign(document.createElement('a'), { href: url, download: name.replace(/[\\/:*?"<>|]/g, '-') });
  document.body.append(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Re-read the client list (statuses changed) while keeping unsaved edits. */
async function loadClientsQuietly() {
  const { tenants } = await api.admin.tenants();
  tenants.forEach((t) => putTenant(t, true));
}

// A reset link opened in a tab that already has the portal open.
window.addEventListener('hashchange', () => { if (location.hash.startsWith('#reset=')) boot(); });

boot();
