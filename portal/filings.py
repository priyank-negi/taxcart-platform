"""Filing calendar: which returns a client owes, when each is due, and the steps to get there.

Periods follow the calendar (months, quarters, two-month periods ending in even months, halves,
years), starting from the date the client is registered from. The deadline is the tax office's
own; the steps before it are our team's working targets.
"""
import calendar
from datetime import date, timedelta

EU27 = {"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV",
        "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"}
MONTHS = {"monthly": 1, "two_monthly": 2, "quarterly": 3, "six_monthly": 6, "annual": 12}

# The team's timeline for each kind of return, from the "Returns Timeline - Ops" sheet. Each step falls
# on a day of a month counted from the period end (month 1 = the month after the period ends).
# who: client or team. client_sees: shown on the client's screen (team-only steps may name vendors,
# so their wording never reaches the client). auto: done by itself when a file of that kind is uploaded.
def _vat(filed_month, tax="VAT"):
    return [
        {"key": "reports_shared", "label": "Sales reports shared for your review", "who": "team", "client_sees": True, "at": (1, 3), "auto": "report"},
        {"key": "orders", "label": "Review the reports and confirm, with any supporting invoices", "who": "client", "client_sees": True, "at": (1, 5)},
        {"key": "to_vendor", "label": "Sales data and invoices sent to the tax preparation team for calculation", "who": "team", "client_sees": False, "at": (1, 5)},
        {"key": "calc_shared", "label": f"Final {tax} calculation and payment amount shared", "who": "team", "client_sees": True, "at": (1, 7), "auto": "calculation"},
        {"key": "calc_approved", "label": "Check and approve the calculation", "who": "client", "client_sees": True, "at": (1, 8)},
        {"key": "funds", "label": f"Pay the {tax} and send us the payment receipt", "who": "client", "client_sees": True, "at": (1, 10), "auto": "payment"},
        {"key": "instruct", "label": "Payment receipt checked and filing instructed", "who": "team", "client_sees": False, "at": (1, 11)},
        {"key": "followup", "label": "Filing confirmation and receipt requested", "who": "team", "client_sees": False, "at": (filed_month, 1)},
        {"key": "filed", "label": "Filed return shared with you", "who": "team", "client_sees": True, "at": (filed_month, 5), "auto": "return"},
    ]


US_STEPS = [
    {"key": "fetch", "label": "Gross sales, net sales and tax due fetched for each registered state", "who": "team", "client_sees": False, "at": (1, 2)},
    {"key": "reports_shared", "label": "Sales reports and tax calculations shared for your review", "who": "team", "client_sees": True, "at": (1, 2), "auto": "calculation"},
    {"key": "calc_approved", "label": "Check and approve the calculation", "who": "client", "client_sees": True, "at": (1, 4)},
    {"key": "approved", "label": "Filings approved for submission", "who": "team", "client_sees": True, "at": (1, 5),
     "note": "If there is no reply, we follow up and file on the data we have, as agreed in the filing authorisation."},
    {"key": "filed", "label": "Filed returns and transaction files shared with you", "who": "team", "client_sees": True, "at": (1, 15), "auto": "return"},
]

TEMPLATES = {
    "IOSS": {"steps": _vat(2), "note": "Monthly returns and payments are due by the last day of the following month. Nil returns are also required."},
    "OSS": {"steps": _vat(2), "note": "Quarterly returns are due on 30 April, 31 July, 31 October and 31 January. Payment is due by the same date."},
    "GB": {"steps": _vat(2), "note": "UK VAT returns and payments are due one calendar month and seven days after the period ends."},
    "NZ": {"steps": _vat(2, "GST"), "note": "NZ GST returns and payments are due on the 28th of the month after the period (15 January for periods ending 30 November, 7 May for periods ending 31 March). Nil returns are also required."},
    "NL": {"steps": _vat(3), "note": "Dutch VAT returns and payments for foreign businesses are due by the last day of the second month after the period."},
    "US": {"steps": US_STEPS, "note": "US sales tax deadlines depend on each state and the frequency it has set; monthly returns are commonly due on the 20th of the following month."},
}
DEFAULT_TEMPLATE = {"steps": _vat(2), "note": ""}
STEPS = [s for t in TEMPLATES.values() for s in t["steps"]]
STEP_KEYS = {s["key"] for s in STEPS}
CLIENT_STEPS = {s["key"] for s in STEPS if s["who"] == "client"}


def template(code, name):
    return TEMPLATES.get(name if code == "EU" else code, DEFAULT_TEMPLATE)


NAMES = {"GB": "UK VAT", "NZ": "NZ GST", "US": "US sales tax", "NL": "NL VAT", "DE": "DE VAT", "AU": "AU GST",
         "CA": "Canada GST/HST"}


def _month_end(y, m):
    return date(y, m, calendar.monthrange(y, m)[1])


def _add_months(d, n):
    m = d.month - 1 + n
    y = d.year + m // 12
    return date(y, m % 12 + 1, min(d.day, calendar.monthrange(y, m % 12 + 1)[1]))


def deadline(code, scheme, period_to):
    """The tax office's due date for a return covering a period ending on period_to."""
    nxt = _add_months(period_to.replace(day=1), 1)
    if code == "GB":                                   # one month and seven days after the period ends
        return _month_end(nxt.year, nxt.month) + timedelta(days=7)
    if code == "NZ":                                   # 28th of the next month, with two exceptions
        if period_to.month == 3:
            return date(period_to.year, 5, 7)
        if period_to.month == 11:
            return date(period_to.year + 1, 1, 15)
        return nxt.replace(day=28)
    if code == "US":
        return nxt.replace(day=20)                     # most states; some differ
    if code == "DE":
        return nxt.replace(day=10)
    if code == "NL":                                   # foreign businesses: end of the second month after
        second = _add_months(nxt, 1)
        return _month_end(second.year, second.month)
    return _month_end(nxt.year, nxt.month)             # IOSS, OSS, NL and most others: end of the next month


def _end_of_period(d, months):
    """Last day of the calendar period of this length containing d."""
    last_month = ((d.month - 1) // months + 1) * months
    return _month_end(d.year, last_month)


def periods(start, months, until):
    """Calendar periods from the one containing start up to the one containing until."""
    out, d = [], start
    while d <= until:
        end = _end_of_period(d, months)
        out.append((d, end))
        d = end + timedelta(days=1)
    return out


def step_date(period_to, at):
    """The day `at` = (months after the period end, day of month) falls on."""
    months, day = at
    m = _add_months(period_to.replace(day=1), months)
    return m.replace(day=min(day, calendar.monthrange(m.year, m.month)[1]))


def obligations(countries, scheme):
    """One entry per return the client files: code, name, months per period, registered from."""
    out = []
    eu = [c for c in countries if c["country"] in EU27 and (c.get("filing_currency") in (None, "EUR"))]
    grouped = len(eu) >= 2 or scheme in ("ioss", "oss", "both")
    for c in countries:
        if grouped and c in eu:
            continue
        months = MONTHS.get(c.get("filing_frequency") or "")
        if months:
            out.append({"code": c["country"], "name": NAMES.get(c["country"], f"{c['country']} return"),
                        "months": months, "since": c.get("registered_from")})
    if grouped and eu:
        since = min((c["registered_from"] for c in eu if c.get("registered_from")), default=None)
        if scheme == "oss":
            out.append({"code": "EU", "name": "OSS", "months": 3, "since": since})
        else:
            out.append({"code": "EU", "name": "IOSS", "months": 1, "since": since})
    return out


def schedule(countries, scheme, done, docs, today=None, client=False, decisions=None):
    """Every filing from each return's start date to the period open now, newest first.

    done: {(code, period_from, step): (done_at, done_by)}; docs: set of (code, period_from, kind).
    decisions: {(code, period_from): the client's latest word on the calculation shared now}."""
    decisions = decisions or {}
    today = today or date.today()
    filings = []
    for ob in obligations(countries, scheme):
        # Without a registration date, show only the last finished period and the open one.
        start = ob["since"] or _add_months(_end_of_period(today, ob["months"]).replace(day=1), -(2 * ob["months"] - 1))
        for p_from, p_to in periods(start, ob["months"], today):
            due = deadline(ob["code"], scheme, p_to)
            tpl = template(ob["code"], ob["name"])
            decision = decisions.get((ob["code"], p_from))
            steps = []
            for s in tpl["steps"]:
                if client and not s["client_sees"]:
                    continue
                mark = done.get((ob["code"], p_from, s["key"]))
                auto = s.get("auto") and (ob["code"], p_from, s["auto"]) in docs
                if s["key"] == "calc_approved":        # only a recorded decision counts, never a tick
                    mark = (decision["at"], decision["by"]) if decision and decision["decision"] == "approved" else None
                if s.get("auto") == "calculation" and decision and decision["decision"] == "issue":
                    mark = auto = None                 # back with our team until a new file is shared
                steps.append({"key": s["key"], "label": s["label"], "who": s["who"], "client_sees": s["client_sees"],
                              "due": step_date(p_to, s["at"]).isoformat(), "done": bool(mark or auto), "note": s.get("note"),
                              "done_at": mark[0].isoformat() if mark and mark[0] else None, "auto": bool(auto and not mark),
                              "by": mark[1] if mark else None, "needs_file": s.get("auto") == "calculation"})
            filed = any(s["key"] == "filed" and s["done"] for s in steps)
            for s in steps:                            # filed anyway: say the step has no record, never that it was done
                s["skipped"] = filed and not s["done"]
            open_steps = [s for s in steps if not s["done"]]
            if decision and decision["decision"] == "issue":   # a corrected calculation comes before anything else
                open_steps.sort(key=lambda s: not s["needs_file"])
            if p_to >= today:
                status = "open"                        # period still running
            elif filed:
                status = "filed"
            elif today > due:
                status = "overdue"
            else:
                status = "due"
            filings.append({"code": ob["code"], "name": ob["name"], "period_from": p_from.isoformat(),
                            "period_to": p_to.isoformat(), "deadline": due.isoformat(), "deadline_note": tpl["note"], "status": status,
                            "next": open_steps[0] if open_steps and status not in ("open", "filed") else None, "steps": steps})
    filings.sort(key=lambda f: (f["period_to"], f["code"]), reverse=True)
    return filings
