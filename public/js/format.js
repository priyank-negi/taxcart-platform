// Display helpers: pure functions that turn data into text or HTML. No browser globals at import time.
import { ICONS } from './icons.js';
import { COUNTRY_CODES, REGIONS } from './countries.js';

/** Escape text for HTML. Everything from the server or the person goes through this. */
export function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

let names = null;
export function countryName(code) {
  try {
    names ??= new Intl.DisplayNames(['en-AU'], { type: 'region' });
    const name = names.of(code);
    return name && name !== code ? name : code;
  } catch { return code; }
}

export function regionName(country, region) {
  if (!region) return 'State not provided';
  return REGIONS[country]?.[region] ?? region;
}

let currencies = null;
/** ISO currency codes the browser knows, with the common ones first. */
export function currencyOptions() {
  if (currencies) return currencies;
  const common = ['USD', 'EUR', 'GBP', 'CAD', 'AUD', 'NZD', 'CHF', 'SEK', 'NOK', 'DKK', 'PLN', 'CZK', 'HUF', 'RON', 'JPY', 'SGD'];
  let all = [];
  try { all = Intl.supportedValuesOf('currency'); } catch { /* older browser: common list only */ }
  currencies = [...common, ...all.filter((c) => !common.includes(c))];
  return currencies;
}

const EURO = ['AT', 'BE', 'BG', 'HR', 'CY', 'EE', 'FI', 'FR', 'DE', 'GR', 'IE', 'IT', 'LV', 'LT', 'LU', 'MT', 'NL', 'PT', 'SK', 'SI', 'ES'];
const LOCAL = { US: 'USD', GB: 'GBP', CA: 'CAD', AU: 'AUD', NZ: 'NZD', CH: 'CHF', NO: 'NOK', SE: 'SEK', DK: 'DKK', PL: 'PLN', CZ: 'CZK', HU: 'HUF', RO: 'RON', JP: 'JPY', SG: 'SGD' };
/** A sensible starting filing currency for a country. Staff can change it. Null means the store's currency. */
export const defaultFilingCurrency = (country) => (EURO.includes(country) ? 'EUR' : LOCAL[country] ?? null);

/** The 27 EU member states. IOSS and OSS returns are filed in EUR for all of them. */
export const EU27 = ['AT', 'BE', 'BG', 'HR', 'CY', 'CZ', 'DK', 'EE', 'FI', 'FR', 'DE', 'GR', 'HU', 'IE', 'IT', 'LV', 'LT', 'LU', 'MT', 'NL', 'PL', 'PT', 'RO', 'SK', 'SI', 'ES', 'SE'];

export const countryOptions = () => COUNTRY_CODES.map((code) => ({ code, name: countryName(code) })).sort((a, b) => a.name.localeCompare(b.name));

/** "1234.5000" with currency "USD" becomes "USD 1,234.50". Unknown currency shows a plain number. */
export function formatMoney(value, currency) {
  const n = Number(value);
  if (!Number.isFinite(n)) return '–';
  if (currency) {
    try { return new Intl.NumberFormat('en-AU', { style: 'currency', currency, currencyDisplay: 'code' }).format(n); } catch { /* fall through */ }
  }
  return new Intl.NumberFormat('en-AU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n);
}

/** "0.062500" becomes "6.25%". */
export function formatRate(rate) {
  const n = Number(rate);
  if (!Number.isFinite(n)) return '';
  return `${new Intl.NumberFormat('en-AU', { maximumFractionDigits: 4 }).format(n * 100)}%`;
}

export function formatDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? '');
  if (!m) return '';
  return new Intl.DateTimeFormat('en-AU', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])));
}

/* ---------------------------------------------------------------- periods (UTC days) */
const iso = (d) => d.toISOString().slice(0, 10);
const utc = (y, m, d) => new Date(Date.UTC(y, m, d));

export const PERIODS = [
  ['this_month', 'This month'], ['last_month', 'Last month'], ['this_quarter', 'This quarter'],
  ['last_quarter', 'Last quarter'], ['this_year', 'This year'], ['custom', 'Custom dates'],
];

/** The first and last day of a named period, as YYYY-MM-DD. */
export function periodRange(key, today = new Date()) {
  const y = today.getUTCFullYear(), m = today.getUTCMonth(), q = Math.floor(m / 3) * 3;
  switch (key) {
    case 'this_month': return { from: iso(utc(y, m, 1)), to: iso(utc(y, m + 1, 0)) };
    case 'last_month': return { from: iso(utc(y, m - 1, 1)), to: iso(utc(y, m, 0)) };
    case 'this_quarter': return { from: iso(utc(y, q, 1)), to: iso(utc(y, q + 3, 0)) };
    case 'last_quarter': return { from: iso(utc(y, q - 3, 1)), to: iso(utc(y, q, 0)) };
    case 'this_year': return { from: iso(utc(y, 0, 1)), to: iso(utc(y, 11, 31)) };
    default: return null;
  }
}

/* ---------------------------------------------------------------- shared pieces */
export const emptyState = (text) => `<div class="empty-state">${esc(text)}</div>`;
export const errorState = (message) => `<div class="error-state" role="alert"><p>${esc(message)}</p><button class="btn-inline" data-action="retry">Try again</button></div>`;
export const cardHead = (icon, title, sub, right = '') => `<div class="card-head"><div class="card-head-left"><div class="card-icon">${icon}</div><div><div class="card-title">${esc(title)}</div><div class="card-sub">${esc(sub)}</div></div></div>${right}</div>`;
export const td = (label, html, cls = '') => `<td data-label="${esc(label)}"${cls ? ` class="${cls}"` : ''}>${html}</td>`;

/* ---------------------------------------------------------------- sales and tax report */
const marketplaceRow = (amount, currency) => (Number(amount) > 0 ? `<tr class="sub-row">
    ${td('Tax', '<span class="sub-mark">Collected and remitted by a marketplace</span>')}
    ${td('', '')}${td('', '')}
    ${td('Tax collected', esc(formatMoney(amount, currency)), 'right num')}
    ${td('', '')}${td('', '')}</tr>` : '');

function componentRows(components, currency) {
  return components.map((c) => `<tr class="sub-row">
    ${td('Tax', `<span class="sub-mark">${esc(c.title)}</span> <span class="muted">${esc(formatRate(c.rate))}</span>`)}
    ${td('', '')}
    ${td('Taxable sales', `<span class="muted">${esc(formatMoney(c.taxable_sales, currency))} taxable</span>`, 'right num')}
    ${td('Tax collected', esc(formatMoney(c.tax, currency)), 'right num')}
    ${td('', '')}${td('', '')}</tr>`).join('');
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const trimRate = (r) => String(Number(r));
/** "HMRC monthly rate, Oct 2026: 1.25 USD per GBP 1" */
export function describeRate(x) {
  const when = x.period ? `${MONTHS[Number(x.period.slice(5, 7)) - 1]} ${x.period.slice(0, 4)}` : formatDate(x.date);
  return `${x.source}, ${when}: ${trimRate(x.rate)} ${x.quote}`;
}

/** Says that VAT was worked out of VAT-inclusive prices, because Shopify charged none. */
function workedOutNote(part) {
  const w = part.worked_out;
  if (!w) return '';
  const rate = w.rate ? `${Number(w.rate)}%` : 'the set rate';
  return `<div class="currency-note converted"><span class="status-chip registered">Worked out</span>
  <div class="currency-note-text">Shopify charged no VAT on some orders, and prices include VAT, so ${esc(formatMoney(w.tax, part.currency))} of VAT was worked out of the prices paid at ${esc(rate)}${_d(w.refunded_tax) ? `, less ${esc(formatMoney(w.refunded_tax, part.currency))} on refunds` : ''}. Each order is rounded to the cent.</div></div>`;
}
const _d = (v) => Number(v || 0) !== 0;

/** A strip above a part charged in a currency other than the filing currency. */
function otherCurrencyNote(c, part) {
  const conv = part.converted;
  const charged = esc(part.currency ?? 'an unknown currency');
  if (conv && !conv.unavailable) {
    return `<div class="currency-note converted"><span class="status-chip registered">Converted</span>
  <div class="currency-note-text">Orders charged in ${charged} are shown below as charged, and counted in the ${esc(conv.currency)} total above as net sales ${esc(formatMoney(conv.net_sales, conv.currency))}, tax collected ${esc(formatMoney(conv.tax_charged, conv.currency))}, tax refunded ${esc(formatMoney(conv.refunded_tax, conv.currency))} and net tax <b>${esc(formatMoney(conv.net_tax, conv.currency))}</b>.
  <div class="muted">Rate used: ${conv.rates.map((x) => esc(describeRate(x))).join('; ')}</div></div></div>`;
  }
  return `<div class="currency-note"><span class="status-chip approaching">Not converted</span>
  Orders charged in ${charged}, shown as charged. Not included in the ${esc(c.filing_currency ?? 'filing currency')} figures above.${conv?.unavailable ? ` <span class="muted">${esc(conv.unavailable)}.</span>` : ''}</div>`;
}

function splitPart(c, part) {
  const cur = part.currency;
  // Only the states the client is registered in are listed; the rest are added up in one row.
  const reg = new Set((c.registered_regions ?? []).map((x) => x.toUpperCase()));
  let regions = part.regions;
  let others = null;
  if (reg.size) {
    regions = part.regions.filter((r) => reg.has(String(r.region ?? '').toUpperCase()))
      .sort((a, b) => regionName(c.country, a.region).localeCompare(regionName(c.country, b.region)));
    const rest = part.regions.filter((r) => !reg.has(String(r.region ?? '').toUpperCase()));
    if (rest.length) {
      const sum = (k) => rest.reduce((n, r) => n + Number(r[k] || 0), 0);
      others = { orders: rest.reduce((n, r) => n + r.orders, 0), net_sales: sum('net_sales'), tax_charged: sum('tax_charged'),
        refunded_tax: sum('refunded_tax'), net_tax: sum('net_tax'), names: rest.map((r) => r.region || '?').sort() };
    }
  }
  const otherRow = others ? `<tr class="others-row">
    ${td('State / region', `<strong>Other states</strong> <span class="muted">not registered (${others.names.length})</span><div class="muted small">${esc(others.names.join(', '))}</div>`)}
    ${td('Orders', esc(others.orders), 'right num')}
    ${td('Net sales', esc(formatMoney(others.net_sales, cur)), 'right num')}
    ${td('Tax collected', esc(formatMoney(others.tax_charged, cur)), 'right num')}
    ${td('Tax refunded', esc(formatMoney(others.refunded_tax, cur)), 'right num')}
    ${td('Net tax', `<strong>${esc(formatMoney(others.net_tax, cur))}</strong>`, 'right num')}</tr>` : '';
  const rows = regions.map((r) => `<tr>
    ${td('State / region', `<strong>${esc(regionName(c.country, r.region))}</strong>${r.region ? '' : ' <span class="status-chip approaching">Needs review</span>'}`)}
    ${td('Orders', esc(r.orders), 'right num')}
    ${td('Net sales', esc(formatMoney(r.net_sales, cur)), 'right num')}
    ${td('Tax collected', esc(formatMoney(r.tax_charged, cur)), 'right num')}
    ${td('Tax refunded', esc(formatMoney(r.refunded_tax, cur)), 'right num')}
    ${td('Net tax', `<strong>${esc(formatMoney(r.net_tax, cur))}</strong>`, 'right num')}</tr>${componentRows(r.components, cur)}${marketplaceRow(r.marketplace_tax, cur)}`).join('') + otherRow;
  return part.regions.length
    ? `<div class="table-card"><table class="data"><thead><tr><th>State / region</th><th class="right">Orders</th><th class="right">Net sales</th><th class="right">Tax collected</th><th class="right">Tax refunded</th><th class="right">Net tax</th></tr></thead><tbody>${rows}</tbody></table></div>`
    : '<div class="card-body-note">No sales in this period.</div>';
}

function singlePart(c, part) {
  const cur = part.currency;
  const rows = part.components.map((k) => `<tr>
    ${td('Tax type', `<strong>${esc(k.title)}</strong>`)}
    ${td('Rate', esc(formatRate(k.rate)), 'right num')}
    ${td('Taxable sales', esc(formatMoney(k.taxable_sales, cur)), 'right num')}
    ${td('Tax collected', esc(formatMoney(k.tax, cur)), 'right num')}</tr>`).join('');
  const table = part.components.length
    ? `<div class="table-card"><table class="data"><thead><tr><th>Tax type</th><th class="right">Rate</th><th class="right">Taxable sales</th><th class="right">Tax collected</th></tr></thead><tbody>${rows}</tbody></table></div>`
    : `<div class="card-body-note">${part.orders ? 'No tax was collected on these sales.' : 'No sales in this period.'}</div>`;
  const foot = part.orders
    ? `<div class="card-foot">${esc(part.orders)} ${part.orders === 1 ? 'order' : 'orders'} · Net sales ${esc(formatMoney(part.net_sales, cur))} · Tax refunded ${esc(formatMoney(part.refunded_tax, cur))} · Net tax ${esc(formatMoney(part.net_tax, cur))}${Number(part.marketplace_tax) > 0 ? ` · ${esc(formatMoney(part.marketplace_tax, cur))} collected and remitted by a marketplace` : ''}</div>`
    : '';
  return table + foot;
}

/* ---------------------------------------------------------------- filing frequency */
export const FREQUENCIES = [['monthly', 'Monthly'], ['two_monthly', 'Two-monthly'], ['quarterly', 'Quarterly'], ['six_monthly', 'Six-monthly'], ['annual', 'Yearly']];
export const frequencyLabel = (f) => FREQUENCIES.find(([k]) => k === f)?.[1] ?? '';
/* IOSS returns are monthly and OSS returns quarterly, by law, so the scheme decides the EU frequency. */
export const EU_SCHEMES = [['ioss', 'IOSS only'], ['oss', 'OSS only'], ['both', 'IOSS and OSS']];
export const euLabel = (scheme) => ({ ioss: 'EU (IOSS)', oss: 'EU (OSS)' }[scheme] ?? 'EU (IOSS / OSS)');
const euFrequency = (scheme, list) => ({ ioss: 'Monthly', oss: 'Quarterly', both: 'IOSS monthly, OSS quarterly' }[scheme] ?? groupFrequency(list));
/** One frequency for a group of countries, '' if none is set, or 'Varies' when they differ. */
function groupFrequency(list) {
  const set = new Set(list.map((c) => c.filing_frequency).filter(Boolean));
  return set.size === 1 ? frequencyLabel([...set][0]) : set.size > 1 ? 'Varies' : '';
}
const withFrequency = (text, label) => (label ? `${text} · ${label === 'Varies' ? 'Return frequency varies' : label.includes(',') ? label : `${label} returns`}` : text);

/* Cards a viewer has folded away, remembered in this browser. */
let folded = new Set();
try { folded = new Set(JSON.parse(localStorage.getItem('taxcart.folded') || '[]')); } catch { /* storage unavailable */ }
export function toggleFolded(key, fold) {
  if (fold ?? !folded.has(key)) folded.add(key); else folded.delete(key);
  try { localStorage.setItem('taxcart.folded', JSON.stringify([...folded])); } catch { /* storage unavailable */ }
}
export const isFolded = (key) => folded.has(key);
const foldButton = (key, name) => `<button class="fold-btn" data-action="toggle-card" data-card="${esc(key)}" aria-expanded="${folded.has(key) ? 'false' : 'true'}" aria-label="${folded.has(key) ? 'Show' : 'Hide'} ${esc(name)} details">${folded.has(key) ? 'Show' : 'Hide'}</button>`;

function countryCard(c) {
  const [main, ...others] = c.parts;
  const body = (part) => workedOutNote(part) + (c.split_by_region ? splitPart(c, part) : singlePart(c, part));
  const extra = others.map((p) => otherCurrencyNote(c, p) + body(p)).join('');
  const sub = withFrequency(`${c.split_by_region ? 'By state or region' : 'By tax type and rate'} · Filed in ${c.filing_currency ?? 'store currency'}`, frequencyLabel(c.filing_frequency));
  const ft = c.filing_total;
  const leftOver = others.filter((p) => !p.converted || p.converted.unavailable);
  const headline = ft ? formatMoney(ft.net_tax, ft.currency) : formatMoney(main.net_tax, main.currency);
  const subParts = [];
  if (ft && ft.converted_parts) subParts.push('includes converted orders');
  if (leftOver.length) subParts.push(`plus ${leftOver.map((p) => esc(formatMoney(p.net_tax, p.currency))).join(', ')} not converted`);
  const right = `<div class="card-head-right">${foldButton(c.country, countryName(c.country))}<button class="btn-inline" data-action="download-csv" data-country="${esc(c.country)}" aria-label="Download ${esc(countryName(c.country))} as CSV">Download CSV</button>
    <div class="card-total"><div class="card-total-num num">${esc(headline)}</div><div class="card-sub">Net tax${subParts.length ? ` · ${subParts.join(' · ')}` : ''}</div></div></div>`;
  return `<section class="card list-card${folded.has(c.country) ? ' folded' : ''}" data-country="${esc(c.country)}">${cardHead(c.split_by_region ? ICONS.flag : ICONS.globe, countryName(c.country), sub, right)}${body(main)}${extra}</section>`;
}

/* ---------------------------------------------------------------- EU (IOSS / OSS) in one place */
const EU_SET = new Set(EU27);
const isEuEur = (c) => EU_SET.has(c.country) && c.filing_currency === 'EUR' && c.filing_total;
const cents = (v) => Math.round(Number(v || 0) * 100);
const fromCents = (n) => (n / 100).toFixed(2);
const hasActivity = (t) => !!(t && (t.orders || cents(t.net_sales) || cents(t.refunded_tax) || cents(t.net_tax)));

/** One card listing every EU member state in EUR, with the VAT rates for each and an EU total. */
function euSummaryCard(list, scheme = null) {
  const total = { orders: 0, net_sales: 0, tax_charged: 0, refunded_tax: 0, net_tax: 0 };
  let incomplete = false;
  const quiet = [];
  const rows = [];
  for (const c of list) {
    const ft = c.filing_total;
    // A member state with no new orders can still have a refund of an earlier sale, which must show.
    if (!hasActivity(ft)) { quiet.push(countryName(c.country)); continue; }
    if (!ft.complete) incomplete = true;
    total.orders += ft.orders;
    for (const k of ['net_sales', 'tax_charged', 'refunded_tax', 'net_tax']) total[k] += cents(ft[k]);
    const inEur = c.parts.find((p) => p.in_filing_currency);
    rows.push(`<tr>
      ${td('Member state', `<strong>${esc(countryName(c.country))}</strong> <span class="muted">${esc(c.country)}</span>${ft.complete ? '' : ' <span class="status-chip approaching">Not all converted</span>'}`)}
      ${td('Orders', esc(ft.orders), 'right num')}
      ${td('Net sales', esc(formatMoney(ft.net_sales, 'EUR')), 'right num')}
      ${td('Tax collected', esc(formatMoney(ft.tax_charged, 'EUR')), 'right num')}
      ${td('Tax refunded', esc(formatMoney(ft.refunded_tax, 'EUR')), 'right num')}
      ${td('Net tax', `<strong>${esc(formatMoney(ft.net_tax, 'EUR'))}</strong>`, 'right num')}</tr>${componentRows(inEur?.components ?? [], 'EUR')}`);
  }
  const t = (k) => formatMoney(fromCents(total[k]), 'EUR');
  const totalRow = rows.length ? `<tr class="total-row">
      ${td('Member state', '<strong>EU total</strong>')}
      ${td('Orders', `<strong>${esc(total.orders)}</strong>`, 'right num')}
      ${td('Net sales', `<strong>${esc(t('net_sales'))}</strong>`, 'right num')}
      ${td('Tax collected', `<strong>${esc(t('tax_charged'))}</strong>`, 'right num')}
      ${td('Tax refunded', `<strong>${esc(t('refunded_tax'))}</strong>`, 'right num')}
      ${td('Net tax', `<strong>${esc(t('net_tax'))}</strong>`, 'right num')}</tr>` : '';
  const table = rows.length
    ? `<div class="table-card"><table class="data"><thead><tr><th>Member state</th><th class="right">Orders</th><th class="right">Net sales</th><th class="right">Tax collected</th><th class="right">Tax refunded</th><th class="right">Net tax</th></tr></thead><tbody>${rows.join('')}${totalRow}</tbody></table></div>`
    : '<div class="card-body-note">No EU sales in this period.</div>';
  const notes = [
    incomplete ? '<div class="currency-note"><span class="status-chip approaching">Incomplete</span> Some orders were charged in another currency and could not be converted to EUR yet, so they are not in these totals. See the member state below.</div>' : '',
    quiet.length && rows.length ? `<div class="card-foot">No sales in: ${esc(quiet.join(', '))}.</div>` : '',
    '<div class="card-foot muted">IOSS covers parcels worth up to EUR 150. Sales above that are included here, so check them before filing an IOSS return.</div>',
  ].join('');
  const right = `<div class="card-head-right">${foldButton('EU', euLabel(scheme))}<button class="btn-inline" data-action="download-csv" data-country="EU" aria-label="Download the EU summary as CSV">Download CSV</button>
    <div class="card-total"><div class="card-total-num num">${esc(t('net_tax'))}</div><div class="card-sub">Net tax, all EU${incomplete ? ' · incomplete' : ''}</div></div></div>`;
  return `<section class="card list-card eu-card${folded.has('EU') ? ' folded' : ''}" data-country="EU">${cardHead(ICONS.globe, euLabel(scheme), withFrequency(`${list.length} member states · Filed in EUR`, euFrequency(scheme, list)), right)}${table}${notes}</section>`;
}

export function salesTaxReport(report, { staff = true } = {}) {
  if (report.status === 'not_set_up') {
    const what = report.missing.includes('data_source') ? 'Your sales data is not connected yet.' : 'Your countries have not been chosen yet.';
    return emptyState(`${what} Your Taxcart representative is finishing the setup.`);
  }
  const totals = report.totals_by_currency;
  const period = `${formatDate(report.period.date_from)} to ${formatDate(report.period.date_to)}`;
  const chip = (num, label) => `<div class="hero-chip"><div class="hero-chip-num num">${esc(num)}</div><div class="hero-chip-label">${esc(label)}</div></div>`;
  const orders = totals.reduce((n, t) => n + t.orders, 0);
  let hero;
  if (totals.length <= 1) {
    const t = totals[0] ?? { currency: report.store_currency, net_tax: '0', net_sales: '0', refunded_tax: '0' };
    hero = `<div class="hero-stat"><div class="hero-stat-left"><div class="hero-stat-label">Net tax collected</div>
      <div class="hero-stat-num num">${esc(formatMoney(t.net_tax, t.currency))}</div>
      <div class="hero-stat-sub">${esc(period)}, after refunds</div></div>
      <div class="hero-stat-chips">${chip(formatMoney(t.net_sales, t.currency), 'Net sales')}${chip(orders, orders === 1 ? 'Order' : 'Orders')}${chip(formatMoney(t.refunded_tax, t.currency), 'Tax refunded')}</div></div>`;
  } else {
    // Different currencies are never added together, so each gets its own figure.
    // One tile per filing currency, named after the return(s) it belongs to.
    const owner = (cur) => {
      const list = report.countries.filter((c) => c.filing_currency === cur);
      const eu = list.filter((c) => EU_SET.has(c.country));
      const names = list.filter((c) => !EU_SET.has(c.country)).map((c) => countryName(c.country));
      if (eu.length >= 2) names.push(euLabel(report.tenant?.eu_scheme));
      else names.push(...eu.map((c) => countryName(c.country)));
      return names.join(' · ') || cur;
    };
    hero = `<div class="hero-stat hero-multi-wrap"><div class="hero-top"><div><div class="hero-stat-label">Net tax collected, by currency</div>
      <div class="hero-stat-sub">${esc(period)}, after refunds. Currencies are never added together.</div></div>
      <div class="hero-orders"><span class="num">${esc(orders.toLocaleString('en-AU'))}</span> ${orders === 1 ? 'order' : 'orders'}</div></div>
      <div class="hero-tiles">${totals.map((t) => `<div class="hero-tile"><div class="hero-tile-label">${esc(owner(t.currency))}</div>
        <div class="hero-tile-num num"><span class="cur">${esc(t.currency)}</span> ${esc(formatMoney(t.net_tax, t.currency).replace(t.currency, '').trim())}</div></div>`).join('')}</div></div>`;
  }
  const mp = totals.filter((t) => Number(t.marketplace_tax) > 0);
  const marketplace = mp.length ? `<div class="sync-note">${esc(mp.map((t) => formatMoney(t.marketplace_tax, t.currency)).join(' and '))} of the tax shown was collected and remitted by a marketplace on your behalf. It is included in the figures below and marked where it applies.</div>` : '';
  const others = report.countries.flatMap((c) => c.parts.filter((p) => !p.in_filing_currency));
  const failed = others.some((p) => !p.converted || p.converted.unavailable);
  const unconverted = (failed
    ? '<div class="sync-note stale">Some orders were charged in a currency other than the country\'s filing currency and could not be converted yet. They are shown separately as charged and marked "Not converted".</div>' : '')
    + (others.some((p) => p.converted && !p.converted.unavailable)
      ? '<div class="sync-note">Orders charged in another currency have been converted to the filing currency: at HMRC\'s monthly rate for UK returns, and at the ECB reference rate for the last day of the period otherwise. The rate used is shown on each country.</div>' : '');
  // With two or more EU member states filed in EUR, they are shown together in one EU card, and
  // the detail card of each member state with sales follows it, folded away.
  const eu = report.countries.filter(isEuEur);
  let cards;
  if (eu.length >= 2) {
    const euCodes = new Set(eu.map((c) => c.country));
    cards = report.countries.filter((c) => !euCodes.has(c.country)).map(countryCard).join('') + euSummaryCard(eu, report.tenant?.eu_scheme);
  } else cards = report.countries.map(countryCard).join('');
  const tz = report.period?.timezone;
  const tzText = !tz || tz === 'UTC' ? 'Periods use UTC dates.' : `Periods use the store's time zone (${esc(tz.replace(/_/g, ' '))}), the same as Shopify's own reports.`;
  const note = `<p class="foot-note">${tzText} Sales are counted on the order date and refunds on the refund date. Amounts in a filing currency other than the store's are what the customer was charged, as recorded by Shopify. Taxable sales are worked back from the tax collected, so they can differ from net sales by a few cents.</p>`;
  return hero + marketplace + unconverted + cards + (report.review && staff ? reviewCard(report.review) : '') + note;
}

/* ---------------------------------------------------------------- download */
// Text from outside (tax names, region codes) could start with a character a spreadsheet
// would run as a formula. A leading apostrophe makes it plain text.
const safeText = (v) => { const t = String(v ?? ''); return /^[=+\-@\t\r]/.test(t) ? `'${t}` : t; };
const cell = (v) => { const t = String(v ?? ''); return /[",\r\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
// "8729.8000" -> "8729.80"; keeps extra decimals only when they carry value.
const amount = (v) => { const n = Number(v); if (v === '' || v == null || !Number.isFinite(n)) return ''; const t = String(v); const m = /^(-?\d+)(?:\.(\d+))?$/.exec(t); if (!m) return t; const dec = (m[2] ?? '').replace(/0+$/, ''); return `${m[1]}.${dec.padEnd(2, '0')}`; };
const percent = (rate) => { const n = Number(rate); return Number.isFinite(n) ? String(Number((n * 100).toFixed(4))) : ''; };

export const CSV_COLUMNS = ['Country', 'Country code', 'State / region', 'Row type', 'Tax name', 'Tax rate %', 'Orders', 'Net sales', 'Taxable sales', 'Tax collected', 'Tax refunded', 'Net tax', 'Of which collected by a marketplace', 'Currency', 'Filing currency', 'In filing currency', 'Period from', 'Period to', 'Exchange rate used'];

/**
 * The report as CSV text, for every country or just one. For each country and currency there is a
 * "Country total" row, a "Region total" row per state for countries reported by region, and a "Tax"
 * row for each tax type and rate. Filter on "Row type", and on "Currency", before adding a column
 * up: totals and their breakdown are both listed, and amounts in different currencies must not be
 * added together.
 */
export function salesTaxCsv(report, country = null) {
  const { date_from: from, date_to: to } = report.period;
  const rows = [CSV_COLUMNS];
  const rateText = (conv) => conv.rates.map(describeRate).join('; ');
  const wanted = (c) => !country || (country === 'EU' ? EU_SET.has(c.country) : c.country === country);
  const euTotal = { orders: 0, net_sales: 0, tax_charged: 0, refunded_tax: 0, net_tax: 0, complete: true };
  for (const c of report.countries) {
    if (!wanted(c)) continue;
    if (country === 'EU' && c.filing_total && c.filing_currency === 'EUR') {
      euTotal.orders += c.filing_total.orders; if (!c.filing_total.complete) euTotal.complete = false;
      for (const k of ['net_sales', 'tax_charged', 'refunded_tax', 'net_tax']) euTotal[k] += cents(c.filing_total[k]);
    }
    const line = (region, type, x, tail) => rows.push([countryName(c.country), c.country, region, type, '', '', x.orders ?? '', amount(x.net_sales), '', amount(x.tax_charged), amount(x.refunded_tax), amount(x.net_tax), amount(x.marketplace_tax), ...tail]);
    for (const part of c.parts) {
      const conv = part.converted;
      const ok = conv && !conv.unavailable;
      const status = part.in_filing_currency ? 'Yes' : ok ? 'No, converted (see the converted total row)' : `No, not converted${conv?.unavailable ? ` (${conv.unavailable})` : ''}`;
      const tail = [part.currency, c.filing_currency, status, from, to, ''];
      const convTail = ok ? [conv.currency, c.filing_currency, `Converted from ${part.currency}`, from, to, rateText(conv)] : null;
      const taxes = (region, list) => list.forEach((k) => rows.push([countryName(c.country), c.country, region, 'Tax', safeText(k.title), percent(k.rate), '', '', amount(k.taxable_sales), amount(k.tax), '', '', '', ...tail]));
      line('', 'Country total', part, tail);
      if (ok) line('', 'Country total, converted', { ...conv, orders: part.orders }, convTail);
      if (c.split_by_region) {
        for (const r of part.regions) {
          const name = safeText(regionName(c.country, r.region));
          line(name, 'Region total', r, tail);
          if (r.converted && !r.converted.unavailable) {
            line(name, 'Region total, converted', { ...r.converted, orders: r.orders }, [r.converted.currency, c.filing_currency, `Converted from ${part.currency}`, from, to, rateText(r.converted)]);
          }
          taxes(name, r.components);
        }
      } else taxes('', part.components);
    }
    const ft = c.filing_total;
    if (ft && ft.converted_parts) {
      line('', ft.complete ? 'Filing total' : 'Filing total (incomplete)', ft,
        [ft.currency, c.filing_currency, ft.complete ? 'Yes, including converted orders' : 'Excludes orders that could not be converted', from, to, '']);
    }
  }
  if (country === 'EU') {
    rows.push(['EU', 'EU', '', euTotal.complete ? 'EU total' : 'EU total (incomplete)', '', '', euTotal.orders, fromCents(euTotal.net_sales), '', fromCents(euTotal.tax_charged), fromCents(euTotal.refunded_tax), fromCents(euTotal.net_tax), '', 'EUR', 'EUR', euTotal.complete ? 'Yes, including converted orders' : 'Excludes orders that could not be converted', from, to, '']);
  }
  return rows.map((r) => r.map(cell).join(',')).join('\r\n') + '\r\n';
}

export function csvFileName(report, country = null) {
  const slug = report.tenant.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'client';
  return `taxcart-sales-tax-${slug}-${country ? `${country.toLowerCase()}-` : ''}${report.period.date_from}-to-${report.period.date_to}.csv`;
}

/* ---------------------------------------------------------------- staff: clients */
function userStatus(u) {
  if (u.disabled) return '<span class="status-chip ended">Disabled</span>';
  if (u.must_change_password) return '<span class="status-chip approaching">Awaiting first sign-in</span>';
  return '<span class="status-chip registered">Active</span>';
}

export function tempPasswordNotice(n) {
  return `<div class="temp-note" role="status"><div><strong>Temporary password for ${esc(n.email)}</strong><div class="muted">Shown once. Send it to them securely; they choose their own at first sign-in.</div></div><code class="temp-pass" id="temp-pass">${esc(n.password)}</code><button class="btn-inline" data-action="copy-temp">Copy</button></div>`;
}

export function clientCard(t, draft, options, notice) {
  const id = esc(t.id);
  const countries = draft.countries.map((c, i) => `<div class="country-row">
      <span class="country-name">${esc(countryName(c.country))} <span class="muted">${esc(c.country)}</span></span>
      <label class="check"><input type="checkbox" data-action="toggle-split" data-tenant="${id}" data-index="${i}" ${c.split_by_region ? 'checked' : ''}> By state or region</label>
      <label class="check">Filed in <select class="filter-select small-select" data-action="set-currency" data-tenant="${id}" data-index="${i}" aria-label="Filing currency for ${esc(countryName(c.country))}">
        <option value="" ${c.filing_currency ? '' : 'selected'}>Store currency</option>${currencyOptions().map((code) => `<option value="${esc(code)}" ${c.filing_currency === code ? 'selected' : ''}>${esc(code)}</option>`).join('')}</select></label>
      <label class="check">Returns <select class="filter-select small-select" data-action="set-frequency" data-tenant="${id}" data-index="${i}" aria-label="How often the return for ${esc(countryName(c.country))} is filed">
        <option value="" ${c.filing_frequency ? '' : 'selected'}>Not set</option>${FREQUENCIES.map(([k, label]) => `<option value="${k}" ${c.filing_frequency === k ? 'selected' : ''}>${label}</option>`).join('')}</select></label>
      <label class="check" title="The date this registration takes effect. The first return period starts here.">Registered from <input class="filter-select" type="date" data-action="set-since" data-tenant="${id}" data-index="${i}" value="${esc(c.registered_from ?? '')}" aria-label="${esc(countryName(c.country))} registered from"></label>
      ${c.split_by_region ? `<label class="check" title="Only these states are listed one by one in the report; sales elsewhere are added up in one row. Leave empty to list every state.">Registered in <input class="filter-select regions-input" type="text" maxlength="400" placeholder="all states, or e.g. CA, NY, TX" data-action="set-regions" data-tenant="${id}" data-index="${i}" value="${esc((c.registered_regions ?? []).join(', '))}" aria-label="States ${esc(countryName(c.country))} is registered in"></label>` : ''}
      <label class="check" title="Use when the client's prices include VAT but Shopify charges none. VAT is then worked out of the price on orders with no tax.">Prices include VAT <input class="filter-select small-select rate-input" type="text" inputmode="decimal" maxlength="6" placeholder="no" data-action="set-included" data-tenant="${id}" data-index="${i}" value="${esc(c.vat_included_rate ? String(Number(c.vat_included_rate)) : '')}" aria-label="VAT rate included in prices for ${esc(countryName(c.country))}, in percent"> %</label>
      <button class="link-btn" data-action="remove-country" data-tenant="${id}" data-index="${i}">Remove</button></div>`).join('');
  const taken = new Set(draft.countries.map((c) => c.country));
  const select = `<select class="filter-select" id="add-country-${id}" aria-label="Country to add"><option value="">Choose a country…</option>${EU27.some((c) => !taken.has(c)) ? '<option value="EU27">All 27 EU countries (IOSS / OSS, in EUR)</option>' : ''}${options.filter((o) => !taken.has(o.code)).map((o) => `<option value="${esc(o.code)}">${esc(o.name)}</option>`).join('')}</select>`;
  const users = t.users.map((u) => `<div class="user-row"><span class="user-email">${esc(u.email)}</span>${userStatus(u)}
      <span class="user-actions"><button class="link-btn" data-action="reset-user" data-user="${esc(u.id)}" data-email="${esc(u.email)}">Reset password</button>
      <button class="link-btn" data-action="toggle-user" data-user="${esc(u.id)}" data-disabled="${u.disabled ? '1' : '0'}">${u.disabled ? 'Enable' : 'Disable'}</button>
      <button class="link-btn danger" data-action="remove-user" data-tenant="${id}" data-user="${esc(u.id)}">Remove</button></span></div>`).join('');
  const msg = notice?.tenant === t.id && notice.text ? `<div class="${notice.error ? 'form-error' : 'form-info'}" role="status">${esc(notice.text)}</div>` : '';
  const temp = notice?.tenant === t.id && notice.password ? tempPasswordNotice(notice) : '';
  return `<section class="card list-card client-card" data-tenant-card="${id}">
    ${cardHead(ICONS.clients, t.name, `${t.countries.length} ${t.countries.length === 1 ? 'country' : 'countries'} · ${t.users.length} ${t.users.length === 1 ? 'login' : 'logins'}${t.shop_domain ? '' : ' · no sales data connected'}`)}
    <div class="client-body">${msg}${temp}
      <div class="form-grid">
        <div><label class="field-label" for="name-${id}">Company name</label><input class="text-input" id="name-${id}" value="${esc(draft.name)}" maxlength="120"></div>
        <div><label class="field-label" for="shop-${id}">Shopify store</label><input class="text-input" id="shop-${id}" value="${esc(draft.shop_domain)}" placeholder="store-name.myshopify.com" autocomplete="off"></div>
        <div><label class="field-label" for="crm-${id}">CRM account</label><input class="text-input" id="crm-${id}" value="${esc(draft.crm_account ?? '')}" placeholder="Paste the link to their CRM account" autocomplete="off"></div>
        ${draft.countries.some((c) => EU_SET.has(c.country)) ? `<div><label class="field-label" for="scheme-${id}">EU scheme</label><select class="filter-select" id="scheme-${id}"><option value="" ${draft.eu_scheme ? '' : 'selected'}>Not set</option>${EU_SCHEMES.map(([k, label]) => `<option value="${k}" ${draft.eu_scheme === k ? 'selected' : ''}>${label}</option>`).join('')}</select></div>` : ''}
      </div>
      ${t.crm_differences?.length ? `<div class="crm-diff" role="note"><strong>The CRM and the portal don't match</strong><ul>${t.crm_differences.map((x) => `<li>${esc(x)}</li>`).join('')}</ul><span class="muted">Checked ${esc(formatDate(String(t.crm_seen_at).slice(0, 10)))}. Correct whichever side is wrong.</span></div>` : ''}
      <div class="field-label">Countries in this client's report</div>
      <div class="country-list">${countries || '<div class="muted">No countries chosen yet.</div>'}</div>
      <div class="inline-form">${select}<button class="btn-inline" data-action="add-country" data-tenant="${id}">Add country</button></div>
      <div class="save-row"><button class="btn btn-primary btn-fit" data-action="save-tenant" data-tenant="${id}">Save changes</button></div>
      <div class="field-label logins-label">Logins</div>
      <div class="user-list">${users || '<div class="muted">No one can sign in for this client yet.</div>'}</div>
      <form class="inline-form" data-form="add-user" data-tenant="${id}" novalidate><input class="text-input" name="email" type="email" placeholder="person@company.com" aria-label="Email for a new login" autocomplete="off"><button class="btn-inline" type="submit">Add login</button></form>
    </div></section>`;
}

/* ---------------------------------------------------------------- filed returns */
const EU_CODES = new Set(EU27);
export const returnCountryName = (code, scheme) => (code === 'EU' ? euLabel(scheme) : countryName(code));

/** "June 2026" for a whole calendar month, otherwise "1 Jul 2026 to 30 Sep 2026". */
export function periodText(from, to) {
  const [fy, fm, fd] = from.split('-').map(Number), [ty, tm, td2] = to.split('-').map(Number);
  const lastDay = new Date(Date.UTC(ty, tm, 0)).getUTCDate();
  const FULL = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  if (fy === ty && fm === tm && fd === 1 && td2 === lastDay) return `${FULL[fm - 1]} ${fy}`;
  return `${formatDate(from)} to ${formatDate(to)}`;
}

/** The countries a return can be filed for: each configured country, with EU member states as one EU entry. */
export function returnCountries(schedule, scheme = null) {
  const eu = schedule.filter((c) => EU_CODES.has(c.country));
  const rest = schedule.filter((c) => !EU_CODES.has(c.country) || eu.length < 2);
  const out = rest.map((c) => ({ code: c.country, name: countryName(c.country), currency: c.filing_currency, frequency: frequencyLabel(c.filing_frequency) }));
  if (eu.length >= 2) out.push({ code: 'EU', name: returnCountryName('EU', scheme), currency: 'EUR', frequency: euFrequency(scheme, eu) });
  return out;
}

export const DOC_KINDS = [['return', 'Filed return', true], ['payment', 'Payment confirmation', true], ['calculation', 'Calculation for approval', true], ['report', 'Order report', true], ['registration', 'Registration document', true],
  ['working', 'Working papers', false], ['correspondence', 'Correspondence', false], ['other', 'Other', false]];
const kindLabel = (k) => DOC_KINDS.find(([key]) => key === k)?.[1] ?? 'Other';
export const kindVisibleByDefault = (k) => DOC_KINDS.find(([key]) => key === k)?.[2] ?? false;

/** Guess a file's kind, country and period from its name, for staff to check before uploading. */
export function guessFromFileName(name) {
  const n = name.replace(/[_.]/g, ' ');
  const ext = (/\.([a-z0-9]+)$/i.exec(name)?.[1] ?? '').toLowerCase();
  const pad = (v) => String(v).padStart(2, '0');
  const monthEnd = (y, m) => `${y}-${pad(m)}-${pad(new Date(Date.UTC(y, m, 0)).getUTCDate())}`;
  let kind = /calculation|\bcalc\b/i.test(n) ? 'calculation'
    : ['xlsx', 'xls', 'csv'].includes(ext) || /working/i.test(n) ? 'working'
    : ['eml', 'msg'].includes(ext) ? 'correspondence'
      : /payment|receipt|remittance/i.test(n) ? 'payment'
        : /certificate|registration|confirmation of reg/i.test(n) ? 'registration'
          : /return|IOSS|\bOSS\b|VAT|GST/i.test(n) && ext === 'pdf' ? 'return' : 'other';
  const country = /IOSS|\bOSS\b/i.test(n) ? 'EU' : /\bNZ\b|New Zealand/i.test(n) ? 'NZ' : /\bUK\b|\bGB\b|United Kingdom/i.test(n) ? 'GB'
    : /\bUS\b|United States|sales tax/i.test(n) ? 'US' : /\bNL\b|Netherlands/i.test(n) ? 'NL' : /\bDE\b|Germany/i.test(n) ? 'DE' : '';
  let m = /(20\d\d)-(\d{2})-(\d{2})\s*(?:to|-|–)?\s*(20\d\d)-(\d{2})-(\d{2})/i.exec(name);   // 2026-08-01 to 2026-09-30
  if (m) return { kind, country, from: `${m[1]}-${m[2]}-${m[3]}`, to: `${m[4]}-${m[5]}-${m[6]}` };
  m = /(20\d\d)\D{1,3}(\d{1,2})\D{1,6}(20\d\d)\D{1,3}(\d{1,2})\b/.exec(n);           // 2026 08 - 2026 09
  if (m && +m[2] <= 12 && +m[4] <= 12) return { kind, country, from: `${m[1]}-${pad(m[2])}-01`, to: monthEnd(+m[3], +m[4]) };
  m = /(20\d\d)\s*Q([1-4])/i.exec(n);
  if (m) return { kind, country, from: `${m[1]}-${pad(+m[2] * 3 - 2)}-01`, to: monthEnd(+m[1], +m[2] * 3) };
  m = /(20\d\d)\D{1,3}(\d{1,2})\b/.exec(n);
  if (m && +m[2] >= 1 && +m[2] <= 12) return { kind, country, from: `${m[1]}-${pad(m[2])}-01`, to: monthEnd(+m[1], +m[2]) };
  return { kind, country, from: '', to: '' };
}

const fileSize = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

function uploadCard(countries, pending, busy, notice, client = '') {
  // A file named for another client is the easiest mistake to make here, so flag it on the row.
  const word = (client.toLowerCase().match(/[a-z0-9]{3,}/) ?? [''])[0];
  const mismatch = (name) => word && !name.toLowerCase().replace(/[^a-z0-9]/g, '').includes(client.toLowerCase().replace(/[^a-z0-9]/g, '')) && !name.toLowerCase().includes(word);
  const msg = notice?.text ? `<div class="${notice.error ? 'form-error' : 'form-info'} spaced" role="status">${esc(notice.text)}</div>` : '';
  const opt = (list, value) => list.map(([k, label]) => `<option value="${esc(k)}" ${k === value ? 'selected' : ''}>${esc(label)}</option>`).join('');
  const countryList = [['', 'No country'], ...countries.map((c) => [c.code, c.name])];
  const rows = pending.map((p, i) => `<tr>
    ${td('File', `<strong>${esc(p.name)}</strong> <span class="muted">${esc(fileSize(p.size))}</span>${p.error ? `<div class="form-error">${esc(p.error)}</div>` : ''}${mismatch(p.name) ? `<div class="form-error">This file name doesn't mention ${esc(client)}. Check the client picked at the top left.</div>` : ''}`)}
    ${td('Type', `<select class="filter-select" data-pending="${i}" data-field="kind" aria-label="Type of ${esc(p.name)}">${opt(DOC_KINDS, p.kind)}</select>`)}
    ${td('Country', `<select class="filter-select" data-pending="${i}" data-field="country" aria-label="Country for ${esc(p.name)}">${opt(countryList, p.country)}</select>`)}
    ${td('Period', `<input class="filter-select" type="date" data-pending="${i}" data-field="from" value="${esc(p.from)}" aria-label="Period start"> <input class="filter-select" type="date" data-pending="${i}" data-field="to" value="${esc(p.to)}" aria-label="Period end">`)}
    ${td('Client sees it', `<input type="checkbox" data-pending="${i}" data-field="visible" ${p.visible ? 'checked' : ''} aria-label="Client can see ${esc(p.name)}">`)}
    ${td('', `<button class="link-btn" data-action="drop-pending" data-index="${i}">Remove</button>`, 'right')}</tr>`).join('');
  const table = pending.length
    ? `<div class="table-card review-table"><table class="data"><thead><tr><th>File</th><th>Type</th><th>Country</th><th>Period</th><th>Client sees it</th><th class="right"></th></tr></thead><tbody>${rows}</tbody></table></div>
       <div class="inline-form spaced"><button class="btn-inline" data-action="upload-pending" ${busy ? 'disabled' : ''}>${busy ? 'Uploading…' : `Upload ${pending.length} ${pending.length === 1 ? 'file' : 'files'}`}</button><button class="link-btn" data-action="clear-pending" ${busy ? 'disabled' : ''}>Clear</button></div>`
    : '';
  return `<section class="card add-client"><div class="field-label">Add files for <span class="client-name">${esc(client || 'this client')}</span></div>
    <div class="muted">Pick as many files as you like: filed returns, payment confirmations, working papers, emails. We fill in the type, country and period from each file name, so check them before uploading. Filed returns, payments and registration documents are shared with the client; everything else stays with the team unless you tick "Client sees it".</div>
    <div class="inline-form spaced"><input class="text-input" type="file" id="doc-files" multiple accept=".pdf,.xlsx,.xls,.csv,.docx,.doc,.png,.jpg,.jpeg,.eml,.msg,.txt,.zip" aria-label="Choose files"></div>
    ${table}${msg}</section>`;
}

export function returnsPage(data, { staff = false, notice = null, busy = false, pending = [], tab = null, editing = null } = {}) {
  const scheme = data.tenant?.eu_scheme;
  const countries = returnCountries(data.schedule, scheme);
  const visible = data.returns.filter((r) => staff || r.visible_to_client);
  const returns = visible.filter((r) => r.kind === 'return');
  const lastFiled = (code) => returns.find((r) => r.country === code);
  const schedule = countries.length
    ? `<div class="table-card"><table class="data"><thead><tr><th>Country</th><th>How often</th><th>Filed in</th><th>Last return filed</th></tr></thead><tbody>${countries.map((c) => {
      const last = lastFiled(c.code);
      return `<tr>${td('Country', `<strong>${esc(c.name)}</strong>`)}${td('How often', c.frequency ? esc(c.frequency) : '<span class="muted">Not set yet</span>')}${td('Filed in', esc(c.currency ?? 'Store currency'))}${td('Last return filed', last ? `${esc(periodText(last.period_from, last.period_to))}` : '<span class="muted">None yet</span>')}</tr>`;
    }).join('')}</tbody></table></div>`
    : '<div class="card-body-note">No countries have been set up yet.</div>';
  const scheduleCard = `<section class="card list-card">${cardHead(ICONS.flag, 'Filing schedule', 'How often each return is filed, and the most recent one on this page')}${schedule}</section>`;

  // One tab per return, then the periods newest first, each with its documents.
  const codeOf = (r) => r.country || '';
  const codes = [...countries.map((c) => c.code).filter((c) => visible.some((r) => codeOf(r) === c)),
    ...[...new Set(visible.map(codeOf))].filter((c) => c && !countries.some((x) => x.code === c))];
  if (visible.some((r) => !r.country)) codes.push('');
  const current = codes.includes(tab) ? tab : codes[0];
  const tabName = (c) => (c === '' ? 'General' : countries.find((x) => x.code === c)?.name ?? returnCountryName(c, scheme));
  const tabs = codes.length > 1 ? `<div class="tabs" role="tablist">${codes.map((c) => `<button role="tab" class="tab ${c === current ? 'active' : ''}" aria-selected="${c === current}" data-action="returns-tab" data-code="${esc(c)}">${esc(tabName(c))}</button>`).join('')}</div>` : '';
  const inTab = visible.filter((r) => codeOf(r) === current);
  const groups = new Map();
  for (const r of inTab) {
    const key = r.period_from ? `${r.period_from}|${r.period_to}` : '';
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(r);
  }
  const order = [...groups.keys()].sort((a, b) => (b || '0').localeCompare(a || '0'));
  const opt = (list, value) => list.map(([k, label]) => `<option value="${esc(k)}" ${k === value ? 'selected' : ''}>${esc(label)}</option>`).join('');
  const docLine = (r) => {
    if (staff && editing === r.id) {
      return `<div class="doc-line editing" data-edit="${esc(r.id)}">
        <select class="filter-select" data-edit-field="kind" aria-label="Type">${opt(DOC_KINDS, r.kind)}</select>
        <select class="filter-select" data-edit-field="country" aria-label="Country">${opt([['', 'No country'], ...countries.map((c) => [c.code, c.name])], r.country ?? '')}</select>
        <input class="filter-select" type="date" data-edit-field="period_from" value="${esc(r.period_from ?? '')}" aria-label="Period start">
        <input class="filter-select" type="date" data-edit-field="period_to" value="${esc(r.period_to ?? '')}" aria-label="Period end">
        <input class="filter-select doc-name-input" type="text" data-edit-field="filename" value="${esc(r.filename)}" aria-label="File name">
        <button class="btn-inline" data-action="save-doc" data-return="${esc(r.id)}">Save</button><button class="link-btn" data-action="cancel-doc">Cancel</button></div>`;
    }
    const share = staff ? ` <span class="status-chip ${r.visible_to_client ? 'registered' : 'approaching'}">${r.visible_to_client ? 'Shared' : 'Team only'}</span>` : '';
    const tools = staff ? ` <button class="link-btn" data-action="edit-doc" data-return="${esc(r.id)}">Edit</button>
      <button class="link-btn" data-action="toggle-share" data-return="${esc(r.id)}" data-visible="${r.visible_to_client ? '1' : '0'}">${r.visible_to_client ? 'Make team only' : 'Share'}</button>
      <button class="link-btn danger" data-action="delete-return" data-return="${esc(r.id)}">Delete</button>` : '';
    return `<div class="doc-line"><a class="doc-link" href="/api/returns/${esc(r.id)}/download" download><strong>${esc(kindLabel(r.kind))}</strong> <span class="muted">${esc(r.filename)} · ${esc(fileSize(r.size))}</span></a>${share}${tools}</div>`;
  };
  const kindOrder = Object.fromEntries(DOC_KINDS.map(([k], i) => [k, i]));
  const rows = order.map((key) => {
    const [from, to] = key.split('|');
    const docs = groups.get(key).sort((a, b) => (kindOrder[a.kind] ?? 9) - (kindOrder[b.kind] ?? 9));
    return `<tr>${td('Period', key ? `<strong>${esc(periodText(from, to))}</strong>` : '<strong>No period</strong>')}${td('Documents', docs.map(docLine).join(''))}</tr>`;
  }).join('');
  const listCard = `<section class="card list-card">${cardHead(ICONS.sales, 'Returns and documents', staff ? 'Pick a return, then the period. "Team only" files are never shown to the client.' : 'Pick a return, then download the period you need')}
    ${tabs}${rows ? `<div class="table-card"><table class="data doc-table"><thead><tr><th>Period</th><th>Documents</th></tr></thead><tbody>${rows}</tbody></table></div>`
      : `<div class="card-body-note">${staff ? 'No files uploaded for this client yet.' : 'Your filed returns will appear here once they are lodged.'}</div>`}</section>`;
  return scheduleCard + (staff ? uploadCard(countries, pending, busy, notice, data.tenant?.name ?? '') : '') + listCard;
}

/* ---------------------------------------------------------------- staff review: order by order */
// Values above which the seller does not charge VAT or GST at checkout; tax is paid at import instead.
// Judged on what the customer was charged (excluding tax, including shipping), so it is approximate.
const THRESHOLDS = { GB: ['GBP', 135], NZ: ['NZD', 1000], ...Object.fromEntries(EU27.map((c) => [c, ['EUR', 150]])) };
const SYMBOL = { GBP: '£', NZD: 'NZ$', EUR: '€' };

/** A plain-English reading of an order with no tax, for the team to act on. */
export function untaxedNote(o) {
  const t = THRESHOLDS[o.country];
  if (!t) return 'No tax charged. Check whether the client is registered there.';
  const [cur, limit] = t;
  const label = `${SYMBOL[cur] ?? `${cur} `}${limit.toLocaleString('en-AU')}`;
  if (o.charged_currency !== cur) return `Charged in ${o.charged_currency}, so check the value against ${label}.`;
  return Number(o.charged_net_sales) > limit
    ? `Over ${label}: no tax at checkout is expected, it is paid at import. Leave off the return.`
    : `${label} or less: tax should have been charged. Due on the return even though not collected.`;
}
const isOver = (o) => { const t = THRESHOLDS[o.country]; return !!t && o.charged_currency === t[0] && Number(o.charged_net_sales) > t[1]; };
const channelName = (s) => ({ pos: 'In store (POS)', web: 'Online store', shopify_draft_order: 'Draft order', iphone: 'Shopify app', android: 'Shopify app' }[s] ?? (s ? `App ${s}` : 'Unknown'));
const orderDate = (iso) => (iso ? formatDate(String(iso).slice(0, 10)) : '');
const orderLink = (shop, o) => (shop && o.order_id
  ? `<a href="https://${esc(shop)}/admin/orders/${esc(o.order_id)}" target="_blank" rel="noopener noreferrer">${esc(o.name ?? o.order_id)}</a>`
  : esc(o.name ?? o.order_id));
const destination = (o) => (o.country ? `${esc(countryName(o.country))}${o.province ? ` <span class="muted">${esc(o.province)}</span>` : ''}` : '<span class="muted">None</span>');
const charged = (o) => (o.charged_currency ? formatMoney(o.charged_net_sales, o.charged_currency) : formatMoney(o.net_sales, o.currency));

function orderTable(shop, rows, columns) {
  const head = columns.map(([label]) => `<th>${esc(label)}</th>`).join('');
  const body = rows.map((o) => `<tr>${columns.map(([label, fn]) => td(label, fn(o))).join('')}</tr>`).join('');
  return `<div class="table-card review-table"><table class="data"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

/** The review lists the card shows, each with its rows, for the table and the CSV download. */
export function reviewLists(review) {
  const ex = review.exceptions;
  const pos = ex.missing_destination.filter((o) => o.source_name === 'pos');
  const noAddress = ex.missing_destination.filter((o) => o.source_name !== 'pos');
  const untaxed = [...ex.untaxed].sort((a, b) => Number(isOver(a)) - Number(isOver(b)));
  return { pos, noAddress, untaxed, refunds: ex.refund_mismatch };
}

export function reviewCard(review) {
  const shop = review.shop;
  const { pos, noAddress, untaxed, refunds } = reviewLists(review);
  const chip = (n) => `<span class="status-chip ${n ? 'approaching' : 'registered'}">${n}</span>`;
  const download = (list, n) => (n ? `<button class="btn-inline" data-action="download-review" data-list="${list}">Download CSV</button>` : '');
  const block = (title, help, n, list, table) => `<div class="review-block"><div class="review-head"><div><div class="review-title">${esc(title)} ${chip(n)}</div><div class="muted">${esc(help)}</div></div>${download(list, n)}</div>${n ? table : ''}</div>`;

  const due = untaxed.filter((o) => THRESHOLDS[o.country] && !isOver(o) && o.charged_currency === THRESHOLDS[o.country][0]).length;
  const posLine = pos.length
    ? `<div class="review-block"><div class="review-title">In-store sales with no shipping address <span class="status-chip registered">${pos.length}</span></div><div class="muted">Sold over the counter, so they belong to the store's own country. Nothing to do for overseas returns.</div></div>`
    : '';
  const outside = review.outside_selection.length
    ? `<div class="review-block"><div class="review-title">Sales outside the selected countries</div><div class="muted">Not in this client's report. Add the country if it should be.</div><div class="review-items">${review.outside_selection.map((o) => `<span class="order-chip">${esc(countryName(o.country))}: ${esc(o.orders)} ${o.orders === 1 ? 'order' : 'orders'}, ${esc(formatMoney(o.net_sales, o.currency))}</span>`).join('')}</div></div>`
    : '';
  return `<section class="card list-card review-card">${cardHead(ICONS.shield, 'For review', 'Visible to Taxcart staff only. Order numbers open the order in Shopify.',
    '<div class="card-head-right"><button class="btn-inline" data-action="download-orders">Download every order (CSV)</button></div>')}
    ${block('No tax charged', `Full destination and not exempt, but no tax.${due ? ` ${due} look due on the return even though nothing was collected.` : ''}`, untaxed.length, 'untaxed',
      orderTable(shop, untaxed, [['Order', (o) => orderLink(shop, o)], ['Date', (o) => esc(orderDate(o.processed_at))], ['Destination', destination],
        ['Charged (excl. tax)', (o) => esc(charged(o))], ['What it means', (o) => `<span class="${isOver(o) ? 'muted' : ''}">${esc(untaxedNote(o))}</span>`]]))}
    ${block('Online orders with no usable destination', 'No country, or no state where one is needed, so the sale cannot be put on a return. Fix the address in Shopify or decide where it belongs.', noAddress.length, 'no_address',
      orderTable(shop, noAddress, [['Order', (o) => orderLink(shop, o)], ['Date', (o) => esc(orderDate(o.processed_at))], ['Channel', (o) => esc(channelName(o.source_name))],
        ['Destination', destination], ['Charged (excl. tax)', (o) => esc(charged(o))], ['Tax', (o) => esc(formatMoney(o.charged_tax ?? o.tax_charged, o.charged_currency ?? o.currency))]]))}
    ${block('Refund does not add up', 'The tax reduction Shopify reports is not explained by the refunds on file. Usually a refund detail we did not receive.', refunds.length, 'refunds',
      orderTable(shop, refunds, [['Order', (o) => orderLink(shop, o)], ['Date', (o) => esc(orderDate(o.processed_at))],
        ['Tax reduced per Shopify', (o) => esc(amount(o.tax_reduction_per_shopify))], ['Refunded tax on file', (o) => esc(amount(o.refunded_tax_captured))]]))}
    ${posLine}${outside}</section>`;
}

const ORDER_CSV = ['Order', 'Order ID', 'Date (UTC)', 'Country', 'State / region', 'City', 'Channel', 'Charged currency', 'Net sales charged', 'Tax charged', 'Store currency', 'Net sales (store currency)', 'Tax (store currency)', 'Note', 'Shopify link'];
function orderCsvRow(shop, o, note = '') {
  return [safeText(o.name), o.order_id, String(o.processed_at ?? '').slice(0, 10), o.country ?? '', safeText(o.province ?? ''), safeText(o.city ?? ''), channelName(o.source_name),
    o.charged_currency ?? '', amount(o.charged_net_sales), amount(o.charged_tax), o.currency ?? '', amount(o.net_sales), amount(o.tax_charged), note,
    shop && o.order_id ? `https://${shop}/admin/orders/${o.order_id}` : ''];
}
const toCsv = (rows) => rows.map((r) => r.map(cell).join(',')).join('\r\n') + '\r\n';

/** One review list as CSV: untaxed, no_address or refunds. */
export function reviewCsv(review, list) {
  const lists = reviewLists(review), shop = review.shop;
  if (list === 'refunds') {
    return toCsv([['Order', 'Order ID', 'Date (UTC)', 'Tax reduced per Shopify', 'Refunded tax on file', 'Shopify link'],
      ...lists.refunds.map((o) => [safeText(o.name), o.order_id, String(o.processed_at ?? '').slice(0, 10), amount(o.tax_reduction_per_shopify), amount(o.refunded_tax_captured), shop ? `https://${shop}/admin/orders/${o.order_id}` : ''])]);
  }
  const rows = list === 'untaxed' ? lists.untaxed : lists.noAddress;
  return toCsv([ORDER_CSV, ...rows.map((o) => orderCsvRow(shop, o, list === 'untaxed' ? untaxedNote(o) : ''))]);
}

/** Every order in the period as CSV, with a note on untaxed ones. */
export function ordersCsv(data, shop) {
  return toCsv([ORDER_CSV, ...data.orders.map((o) => orderCsvRow(shop, o,
    Number(o.charged_tax ?? o.tax_charged) === 0 && !o.tax_exempt && o.country ? untaxedNote(o) : ''))]);
}
