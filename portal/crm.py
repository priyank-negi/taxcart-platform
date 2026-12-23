"""The link with the CRM. The CRM calls us, never the other way round, so no CRM login is kept here.

Each fact has one home. The CRM owns clients, services and registration dates; we compare those and
show staff what differs, and never overwrite either side. The portal owns where each filing is up to,
which the CRM copies onto its own filing records.
"""
import re
from datetime import date

from . import filings

# How the CRM names each return. US filings are left out: the CRM keeps one record per state.
JURISDICTIONS = {"GB": "UK", "NZ": "New Zealand", "NL": "Netherlands", "DE": "Germany"}
FREQUENCIES = {"Monthly": 1, "Quarterly": 3, "Semi-Annual": 6, "Annual": 12}
FREQUENCY_NAMES = {1: "monthly", 2: "two-monthly", 3: "quarterly", 6: "six-monthly", 12: "annual"}
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December"]


def account_id(value):
    """The CRM account number, from the number itself or a pasted link to the account. None if neither."""
    value = str(value or "").strip()
    found = re.search(r"/Accounts/(\d{10,25})(?:[/?#]|$)", value)
    if found:
        return found.group(1)
    return value if re.fullmatch(r"\d{10,25}", value) else None


def jurisdiction(code, name):
    return name if code == "EU" else JURISDICTIONS.get(code)


def period_end(iso):
    """The month a period ends in, the way CRM period names end: 'October - December 2026' -> 'December 2026'."""
    d = date.fromisoformat(iso)
    return f"{MONTH_NAMES[d.month - 1]} {d.year}"


def export(account, schedule):
    """What the CRM needs to know about each of a client's finished periods."""
    out = []
    for f in schedule:
        where = jurisdiction(f["code"], f["name"])
        if not where or f["status"] == "open":
            continue
        steps = {s["key"]: s for s in f["steps"]}
        filed = f["status"] == "filed"
        approved = steps.get("calc_approved")
        out.append({"account": account, "jurisdiction": where, "period_end": period_end(f["period_to"]),
                    "filed": filed,
                    # Nothing recorded here yet: the CRM keeps whatever it already says.
                    "tracked": any(s["done"] for s in f["steps"]),
                    "stage": "Filed" if filed else "Issue raised by client" if f.get("decision") == "issue"
                             else f["next"]["label"] if f["next"] else "Being filed",
                    "waiting_on": "" if filed or not f["next"] else "Client" if f["next"]["who"] == "client" else "Our team",
                    "approved_on": (approved["done_at"] or "")[:10] if approved and approved["done"] else "",
                    "receipt_received": bool(steps.get("funds", {}).get("done")),
                    "tax_deadline": f["deadline"]})
    return out


def differences(countries, scheme, services):
    """Where the CRM's services and the portal's set-up disagree, in plain words for staff."""
    ours = {jurisdiction(o["code"], o["name"]): o for o in filings.obligations(countries, scheme)}
    ours.pop(None, None)
    out, seen = [], set()
    for s in services:
        where = s["jurisdiction"]
        if where not in {*JURISDICTIONS.values(), "IOSS", "OSS"}:
            continue
        seen.add(where)
        o = ours.get(where)
        if not o:
            out.append(f"{where}: in the CRM, but no filing is set up in the portal.")
            continue
        months = FREQUENCIES.get(s["frequency"])
        if months and months != o["months"]:
            out.append(f"{where}: filed {FREQUENCY_NAMES[months]} in the CRM, {FREQUENCY_NAMES[o['months']]} in the portal.")
        theirs, since = s["registration_date"], o["since"]
        if theirs and since and (theirs.year, theirs.month) != (since.year, since.month):
            out.append(f"{where}: registered {theirs:%d %b %Y} in the CRM, first period starts {since:%d %b %Y} in the portal.")
        elif not theirs:
            out.append(f"{where}: no registration date in the CRM.")
    out += [f"{where}: set up in the portal, but not an active service in the CRM." for where in ours if where not in seen]
    return out


def clean_services(value):
    """The CRM's list of services, keeping only what we understand."""
    out = []
    for s in value if isinstance(value, list) else []:
        if not isinstance(s, dict) or not account_id(s.get("account")):
            continue
        try:
            registered = date.fromisoformat(str(s.get("registration_date") or "")[:10])
        except ValueError:
            registered = None
        out.append({"account": account_id(s["account"]), "jurisdiction": str(s.get("jurisdiction") or "")[:60],
                    "frequency": str(s.get("frequency") or "")[:30], "registration_date": registered})
    return out
