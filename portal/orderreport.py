"""The order report a client checks against Shopify: every sale and refund that belongs to one filing.

Kept as a CSV file, so the version the client looked at never changes afterwards, even though the
store's own orders can (edits, late refunds). The portal reads the same file back to show it.
"""
import csv
import io
from decimal import ROUND_HALF_UP, Decimal

COLUMNS = ["Type", "Order", "Date", "Country", "State / region", "Channel", "Currency",
           "Net sales", "Tax", "Total", "Note", "Shopify link"]
CHANNELS = {"web": "Online store", "pos": "In store (POS)", "shopify_draft_order": "Draft order",
            "iphone": "Shopify app", "android": "Shopify app"}
CENT = Decimal("0.01")


def _money(value):
    return Decimal(str(value or 0)).quantize(CENT, ROUND_HALF_UP)


def _text(value):
    """Text from the store, made safe to open in a spreadsheet."""
    value = str(value or "")
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def _inside(total, rate):
    return (total * rate / (100 + rate)).quantize(CENT, ROUND_HALF_UP)


def build(found, shop, included=None):
    """found: the engine's orders and refunds. included: {country: VAT % already inside the price}."""
    included = included or {}
    rows = []

    def add(kind, r, day, net, tax, untaxed, note):
        rate = included.get(r.get("country"))
        if rate and untaxed and not r.get("tax_exempt"):
            total = net + tax
            tax = _inside(total, Decimal(str(rate)))
            net, note = total - tax, "; ".join(x for x in (note, f"VAT worked out of the price at {Decimal(str(rate)).normalize():f}%") if x)
        sign = -1 if kind == "Refund" else 1
        source = r.get("source_name")
        rows.append([kind, _text(r.get("name")), day or "", r.get("country") or "", _text(r.get("province")),
                     CHANNELS.get(source, "Other app" if source else ""), r.get("charged_currency") or "",
                     sign * net, sign * tax, sign * (net + tax), note,
                     f"https://{shop}/admin/orders/{r['order_id']}" if r.get("order_id") else ""])

    for o in found["orders"]:
        net, tax = _money(o.get("charged_net_sales")), _money(o.get("charged_tax"))
        untaxed = tax == 0
        note = "Tax exempt" if o.get("tax_exempt") else "No tax charged in Shopify" if untaxed and net else ""
        add("Order", o, o.get("local_date"), net, tax, untaxed, note)
    for r in found["refunds"]:
        add("Refund", r, r.get("local_date"), _money(r.get("charged_net_sales")), _money(r.get("charged_tax")),
            r.get("order_untaxed"), f"Order placed {r.get('order_date')}")
    rows.sort(key=lambda r: (r[2], r[1], r[0]))
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(COLUMNS)
    writer.writerows(rows)
    return ("\ufeff" + out.getvalue()).encode("utf-8")


def read(data):
    """Rows for the screen, and totals per currency."""
    lines = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    if not lines or lines[0] != COLUMNS:
        raise ValueError("not a report made here")
    rows = [dict(zip(COLUMNS, r)) for r in lines[1:]]
    totals = {}
    for r in rows:
        t = totals.setdefault(r["Currency"], {"currency": r["Currency"], "orders": 0, "refunds": 0,
                                              "net": Decimal(0), "tax": Decimal(0), "total": Decimal(0)})
        t["orders" if r["Type"] == "Order" else "refunds"] += 1
        for key, col in (("net", "Net sales"), ("tax", "Tax"), ("total", "Total")):
            t[key] += Decimal(r[col])
    return {"rows": [{"type": r["Type"], "order": r["Order"], "date": r["Date"], "country": r["Country"], "region": r["State / region"],
                      "currency": r["Currency"], "net": r["Net sales"], "tax": r["Tax"], "total": r["Total"],
                      "note": r["Note"], "link": r["Shopify link"]} for r in rows],
            "totals": [{**t, "net": str(t["net"]), "tax": str(t["tax"]), "total": str(t["total"])} for t in totals.values()]}
