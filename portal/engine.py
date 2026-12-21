"""Client for the tax engine, and the shaping of its report into what the portal shows.

The browser never talks to the engine. The portal calls it server-side with the
internal key, then returns only what the signed-in person is allowed to see.
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal

# The engine may be asleep (free hosting). Give it time to wake before giving up.
TIMEOUT_SECONDS = 75


class EngineError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def fetch_summary(settings, shop, date_from, date_to, countries, split, filing=None, included=None):
    """filing: {country: currency its return is filed in}; countries left out use the store's currency.
    included: {country: percent}: prices include VAT at that rate where Shopify charged none."""
    query = urllib.parse.urlencode({
        "shop": shop, "date_from": date_from.isoformat(), "date_to": date_to.isoformat(),
        "countries": ",".join(countries), "split": ",".join(split),
        "filing": ",".join(f"{c}:{cur}" for c, cur in (filing or {}).items()),
        "included": ",".join(f"{c}:{format(Decimal(str(r)).normalize(), 'f')}" for c, r in (included or {}).items()),
    })
    req = urllib.request.Request(f"{settings.engine_url}/reports/summary?{query}",
                                 headers={"X-Internal-Key": settings.engine_key})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        if e.code in (429, 502, 503, 504):
            raise EngineError("The reporting service is starting up. Please try again in a minute.", 503)
        raise EngineError("The reporting service returned an error.")
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise EngineError("The reporting service could not be reached. Please try again in a minute.", 503)


def fetch_orders(settings, shop, date_from, date_to, countries):
    """Every order in the period for these countries, one row each (staff checks)."""
    query = urllib.parse.urlencode({"shop": shop, "date_from": date_from.isoformat(),
                                    "date_to": date_to.isoformat(), "countries": ",".join(countries)})
    req = urllib.request.Request(f"{settings.engine_url}/reports/orders?{query}",
                                 headers={"X-Internal-Key": settings.engine_key})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        if e.code in (429, 502, 503, 504):
            raise EngineError("The reporting service is starting up. Please try again in a minute.", 503)
        raise EngineError("The reporting service returned an error.")
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise EngineError("The reporting service could not be reached. Please try again in a minute.", 503)


def _d(value):
    return Decimal(value or "0")


def _s(value):
    return format(value, "f")


_MONEY = ("net_sales", "tax_charged", "refunded_tax", "net_tax")


def _component(row):
    return {"title": row["title"], "rate": row["rate"],
            "taxable_sales": row["implied_taxable_sales"], "tax": row["tax_collected"]}


def _money_block(rows):
    out = {"orders": sum(r["orders"] for r in rows)}
    for key in _MONEY:
        out[key] = _s(sum((_d(r[key]) for r in rows), Decimal(0)))
    # Tax a marketplace collected and remits itself. It is part of tax_charged.
    out["marketplace_tax"] = _s(sum((_d(r.get("channel_liable_tax")) for r in rows), Decimal(0)))
    return out


def _converted(rows):
    """The engine's conversion of these rows into the filing currency, summed.
    None when there is nothing to convert; {"unavailable": reason} when any row lacks a rate."""
    convs = [r.get("converted") for r in rows if r.get("orders") or any(_d(r.get(k)) for k in _MONEY)]
    if not convs:
        return None
    missing = [c for c in convs if not c or c.get("unavailable")]
    if missing:
        reason = next((c["unavailable"] for c in missing if c), "No exchange rate was available.")
        return {"currency": (convs[0] or {}).get("currency"), "unavailable": reason}
    rates = []
    for c in convs:
        rates += [x for x in c.get("rates", []) if x not in rates]
    out = {"currency": convs[0]["currency"], "rates": rates}
    for key in _MONEY:
        out[key] = _s(sum((_d(c.get(key)) for c in convs), Decimal(0)))
    out["marketplace_tax"] = _s(sum((_d(c.get("channel_liable_tax")) for c in convs), Decimal(0)))
    return out


def _filing_total(filing, parts):
    """Everything the country files, in its filing currency: the part already in it plus
    converted parts. complete is False when some part could not be converted."""
    total = {"currency": filing, "orders": 0, "complete": True, "converted_parts": 0,
             **{k: Decimal(0) for k in _MONEY}, "marketplace_tax": Decimal(0)}
    for part in parts:
        src = part if part["in_filing_currency"] else part.get("converted")
        if not part["in_filing_currency"]:
            if not src or src.get("unavailable"):
                total["complete"] = False
                continue
            total["converted_parts"] += 1
        total["orders"] += part["orders"]
        for k in (*_MONEY, "marketplace_tax"):
            total[k] += _d(src.get(k))
    return {**total, **{k: _s(total[k]) for k in (*_MONEY, "marketplace_tax")}}


def shape(summary, configured, staff):
    """Turn the engine's flat rows into one block per configured country.

    configured: [{"country": "US", "split_by_region": True, "filing_currency": "USD" or None}, ...]
    in display order. Every configured country appears, even with no sales, so an empty period
    reads as "nothing sold" and not as "missing".

    Each country is split into parts, one per currency. The part in the filing currency comes
    first. Any other part holds orders charged in a different currency, shown as charged and
    not converted. Amounts in different currencies are never added together.
    """
    store_currency = (summary.get("currencies") or [None])[0]
    components = {}
    for row in summary["by_component"]:
        components.setdefault((row["country"], row["province"], row["currency"]), []).append(_component(row))

    countries = []
    for entry in configured:
        code, split = entry["country"], entry["split_by_region"]
        filing = entry.get("filing_currency") or store_currency
        rows = [r for r in summary["by_jurisdiction"] if r["country"] == code]
        currencies = sorted({r["currency"] for r in rows} | {filing}, key=lambda c: (c != filing, c or ""))
        parts = []
        for cur in currencies:
            mine = [r for r in rows if r["currency"] == cur]
            if not mine and cur != filing:
                continue
            part = {"currency": cur, "in_filing_currency": cur == filing, **_money_block(mine)}
            worked = sum((_d(r.get("worked_out_tax")) for r in mine), Decimal(0))
            if worked or sum((_d(r.get("worked_out_refunded_tax")) for r in mine), Decimal(0)):
                part["worked_out"] = {
                    "rate": entry.get("vat_included_rate"),
                    "tax": _s(worked),
                    "taxable_sales": _s(sum((_d(r.get("worked_out_taxable")) for r in mine), Decimal(0))),
                    "refunded_tax": _s(sum((_d(r.get("worked_out_refunded_tax")) for r in mine), Decimal(0))),
                }
            if cur != filing:
                part["converted"] = _converted(mine)
            if split:
                part["regions"] = [{
                    "region": r["province"], "orders": r["orders"],
                    **{key: r[key] for key in _MONEY},
                    "marketplace_tax": r.get("channel_liable_tax", "0"),
                    "components": components.get((code, r["province"], cur), []),
                    **({"converted": _converted([r])} if cur != filing else {}),
                } for r in mine]
            else:
                part["components"] = list(components.get((code, None, cur), []))
                if part.get("worked_out") and _d(part["worked_out"]["tax"]):
                    rate = part["worked_out"]["rate"]
                    part["components"].append({
                        "title": "VAT included in prices (worked out)",
                        "rate": format(_d(rate) / 100, "f") if rate else None,
                        "taxable_sales": part["worked_out"]["taxable_sales"],
                        "tax": part["worked_out"]["tax"], "worked_out": True})
            parts.append(part)
        countries.append({"country": code, "split_by_region": split, "filing_currency": filing,
                          "filing_frequency": entry.get("filing_frequency"),
                          "registered_regions": entry.get("registered_regions") or [],
                          "parts": parts, "filing_total": _filing_total(filing, parts)})

    # Headline totals in the currencies the returns are filed in: converted parts count in
    # their filing currency; a part that could not be converted stays in its own currency.
    buckets = {}
    def add(cur, src, orders):
        b = buckets.setdefault(cur, {"currency": cur, "orders": 0, **{k: Decimal(0) for k in (*_MONEY, "marketplace_tax")}})
        b["orders"] += orders
        for k in (*_MONEY, "marketplace_tax"):
            b[k] += _d(src.get(k))
    for c in countries:
        for part in c["parts"]:
            conv = part.get("converted")
            if part["in_filing_currency"]:
                add(part["currency"], part, part["orders"])
            elif conv and not conv.get("unavailable"):
                add(conv["currency"], conv, part["orders"])
            else:
                add(part["currency"], part, part["orders"])
    totals = [{**b, **{k: _s(b[k]) for k in (*_MONEY, "marketplace_tax")}}
              for b in sorted(buckets.values(), key=lambda b: b["currency"] or "")
              if b["orders"] or len(buckets) == 1]
    out = {
        "period": {"date_from": summary["date_from"], "date_to": summary["date_to"],
                   "timezone": summary.get("timezone", "UTC")},
        "store_currency": store_currency,
        "totals_by_currency": totals,
        "countries": countries,
    }
    if staff:
        # Review items for the tax team. Clients never receive these.
        out["review"] = {"exceptions": summary["exceptions"],
                         "outside_selection": summary.get("outside_selection", [])}
    return out
