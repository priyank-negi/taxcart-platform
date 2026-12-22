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

# Steps of every filing. who: the client or our team. client_sees: shown on the client's screen.
# auto: done by itself when a file of that kind is uploaded for the period.
STEPS = [
    {"key": "orders", "label": "Review and approve the orders", "who": "client", "client_sees": True},
    {"key": "data", "label": "Data pulled from the store and checked", "who": "team", "client_sees": False},
    {"key": "calc_shared", "label": "Calculation shared", "who": "team", "client_sees": True, "auto": "calculation"},
    {"key": "calc_approved", "label": "Approve the calculation", "who": "client", "client_sees": True},
    {"key": "funds", "label": "Tax amount paid to us", "who": "client", "client_sees": True},
    {"key": "filed", "label": "Return filed", "who": "team", "client_sees": True, "auto": "return"},
    {"key": "paid", "label": "Payment to the tax office confirmed", "who": "team", "client_sees": True, "auto": "payment"},
]
STEP_KEYS = {s["key"] for s in STEPS}
CLIENT_STEPS = {s["key"] for s in STEPS if s["who"] == "client"}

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


def step_dates(code, period_to, due):
    """Our working target for each step, before the tax office's deadline."""
    tenth = _add_months(period_to.replace(day=1), 1).replace(day=10)
    orders = min(tenth, due - timedelta(days=10))
    return {"orders": orders, "data": orders, "calc_shared": orders + timedelta(days=3),
            "calc_approved": due - timedelta(days=7), "funds": due - timedelta(days=5),
            "filed": due - timedelta(days=2), "paid": due}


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


def schedule(countries, scheme, done, docs, today=None, client=False):
    """Every filing from each return's start date to the period open now, newest first.

    done: {(code, period_from, step): (done_at, done_by)}; docs: set of (code, period_from, kind)."""
    today = today or date.today()
    filings = []
    for ob in obligations(countries, scheme):
        # Without a registration date, show only the last finished period and the open one.
        start = ob["since"] or _add_months(_end_of_period(today, ob["months"]).replace(day=1), -(2 * ob["months"] - 1))
        for p_from, p_to in periods(start, ob["months"], today):
            due = deadline(ob["code"], scheme, p_to)
            targets = step_dates(ob["code"], p_to, due)
            steps = []
            for s in STEPS:
                if client and not s["client_sees"]:
                    continue
                mark = done.get((ob["code"], p_from, s["key"]))
                auto = s.get("auto") and (ob["code"], p_from, s["auto"]) in docs
                steps.append({"key": s["key"], "label": s["label"], "who": s["who"], "client_sees": s["client_sees"],
                              "due": targets[s["key"]].isoformat(), "done": bool(mark or auto),
                              "done_at": mark[0].isoformat() if mark and mark[0] else None, "auto": bool(auto and not mark)})
            filed = any(s["key"] == "filed" and s["done"] for s in steps)
            if filed:                                  # a filed return settles every step before it
                for s in steps:
                    if s["key"] == "filed":
                        break
                    s["done"] = True
            open_steps = [s for s in steps if not s["done"]]
            if p_to >= today:
                status = "open"                        # period still running
            elif filed:
                status = "filed"
            elif today > due:
                status = "overdue"
            else:
                status = "due"
            filings.append({"code": ob["code"], "name": ob["name"], "period_from": p_from.isoformat(),
                            "period_to": p_to.isoformat(), "deadline": due.isoformat(), "status": status,
                            "next": open_steps[0] if open_steps and status != "open" else None, "steps": steps})
    filings.sort(key=lambda f: (f["period_to"], f["code"]), reverse=True)
    return filings
