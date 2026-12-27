"""Portal tests. Need a Postgres to run against:

    TEST_DATABASE_URL=postgresql://user@host/dbname pytest

The database is wiped at the start of each test. The tax engine is replaced by a fake.
"""
from decimal import Decimal
import os
from datetime import date

import psycopg
import pytest
from fastapi.testclient import TestClient

from portal import config, engine, security
from portal.app import create_app

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL is not set")

ADMIN = ("admin@taxcart.test", "first-admin-password-1")
H = {"X-Requested-With": "taxcart", "Origin": "http://localhost"}

def _j(country, province, currency, filing, orders, net_sales, tax, refunded="0.0000", channel="0.0000", refunds=0):
    net = format(__import__("decimal").Decimal(tax) - __import__("decimal").Decimal(refunded), "f")
    return {"country": country, "province": province, "currency": currency, "filing_currency": filing,
            "in_filing_currency": currency == filing, "orders": orders, "net_sales": net_sales,
            "tax_charged": tax, "refunds": refunds, "refunded_tax": refunded,
            "refund_tax_adjustments": "0.0000", "net_tax": net, "channel_liable_tax": channel}


SUMMARY = {
    "shop": "shop-a.myshopify.com", "date_from": "2026-10-01", "date_to": "2026-10-31", "timezone": "UTC",
    "countries": ["US", "GB"], "split": ["US"], "filing": {"GB": "GBP"}, "currencies": ["USD"],
    "totals_by_currency": [
        {"currency": "GBP", "orders": 2, "net_sales": "160.0000", "tax_charged": "32.0000", "refunded_tax": "16.0000",
         "refund_tax_adjustments": "0.0000", "net_tax": "16.0000", "channel_liable_tax": "0.0000"},
        {"currency": "USD", "orders": 7, "net_sales": "8829.8000", "tax_charged": "758.3600", "refunded_tax": "0.0000",
         "refund_tax_adjustments": "0.0000", "net_tax": "758.3600", "channel_liable_tax": "7.2500"},
    ],
    "totals": None,
    "by_jurisdiction": [
        _j("GB", None, "GBP", "GBP", 2, "160.0000", "32.0000", refunded="16.0000", refunds=1),
        _j("GB", None, "USD", "GBP", 1, "100.0000", "60.0000"),
        _j("US", "CA", "USD", "USD", 1, "100.0000", "0.0000", channel="7.2500"),
        _j("US", "TX", "USD", "USD", 5, "8629.8000", "698.3600"),
    ],
    "by_component": [
        {"country": "GB", "province": None, "currency": "GBP", "title": "GB VAT", "rate": "0.200000", "orders": 2,
         "implied_taxable_sales": "160.00", "tax_collected": "32.0000"},
        {"country": "GB", "province": None, "currency": "USD", "title": "GB VAT", "rate": "0.200000", "orders": 1,
         "implied_taxable_sales": "300.00", "tax_collected": "60.0000"},
        {"country": "US", "province": "TX", "currency": "USD", "title": "Santa Rosa City Tax", "rate": "0.017500", "orders": 5,
         "implied_taxable_sales": "8729.14", "tax_collected": "152.7600"},
        {"country": "US", "province": "TX", "currency": "USD", "title": "Texas State Tax", "rate": "0.062500", "orders": 5,
         "implied_taxable_sales": "8729.60", "tax_collected": "545.6000"},
    ],
    "outside_selection": [{"country": "CA", "currency": "USD", "orders": 3, "net_sales": "500.0000", "tax_charged": "0.0000"}],
    "exceptions": {"missing_destination": [], "refund_mismatch": [],
                   "untaxed": [{"name": "#1002", "order_id": 1, "country": "US", "province": "CA", "currency": "USD"}]},
}


class Portal:
    def __init__(self, resend_api_key="", crm_sync_key=""):
        with psycopg.connect(DB) as conn:
            conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        self.engine_calls = []
        self.engine_error = None
        settings = config.Settings(
            database_url=DB, engine_url="http://engine.invalid", engine_key="k", origins=("http://localhost",),
            session_days=7, cookie_secure=False, bootstrap_email=ADMIN[0], bootstrap_password=ADMIN[1],
            resend_api_key=resend_api_key, crm_sync_key=crm_sync_key, team_email="team@taxcart.test")

        def fake_fetch(_settings, shop, date_from, date_to, countries, split, filing=None, included=None):
            self.engine_calls.append((shop, date_from, date_to, countries, split, filing))
            self.included_calls = getattr(self, "included_calls", []) + [included]
            if self.engine_error:
                raise self.engine_error
            return SUMMARY

        def fake_orders(_settings, shop, date_from, date_to, countries):
            self.order_calls = getattr(self, "order_calls", []) + [(shop, countries)]
            return {"truncated": False, "orders": [
                {"name": "#1", "order_id": 1, "country": "GB", "local_date": "2026-08-05", "source_name": "web",
                 "charged_currency": "GBP", "charged_net_sales": "100.0000", "charged_tax": "20.0000"},
                {"name": "=2+3", "order_id": 2, "country": "GB", "local_date": "2026-08-06", "source_name": "pos",
                 "charged_currency": "GBP", "charged_net_sales": "120.0000", "charged_tax": "0"}],
                "refunds": [{"name": "#0", "order_id": 9, "country": "GB", "local_date": "2026-08-07", "order_date": "2026-07-30",
                             "order_untaxed": False, "charged_currency": "GBP", "charged_net_sales": "10.0000", "charged_tax": "2.0000"}]}

        self.app = create_app(settings, fetch_summary=fake_fetch, fetch_orders=fake_orders)

    def client(self):
        return TestClient(self.app, base_url="http://localhost")

    def staff(self):
        """A signed-in staff client that has already replaced the bootstrap password."""
        c = self.client()
        assert c.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}, headers=H).status_code == 200
        r = c.post("/api/auth/change-password", headers=H,
                   json={"current_password": ADMIN[1], "new_password": "a-much-better-password"})
        assert r.status_code == 200, r.text
        return c

    def client_login(self, staff, tenant_id, email):
        """Staff adds a login; the person signs in and chooses a password. Returns their client."""
        r = staff.post(f"/api/admin/tenants/{tenant_id}/users", json={"email": email}, headers=H).json()
        c = self.client()
        assert c.post("/api/auth/login", json={"email": email, "password": r["temporary_password"]}, headers=H).status_code == 200
        assert c.post("/api/auth/change-password", headers=H,
                      json={"current_password": r["temporary_password"], "new_password": "client-own-password-9"}).status_code == 200
        return c


@pytest.fixture()
def portal():
    return Portal()


def make_tenant(staff, name="Acme Pty Ltd", shop="shop-a.myshopify.com",
                countries=(("US", True, None), ("GB", False, "GBP"))):
    tid = staff.post("/api/admin/tenants", json={"name": name}, headers=H).json()["tenant"]["id"]
    r = staff.put(f"/api/admin/tenants/{tid}", headers=H, json={
        "shop_domain": shop,
        "countries": [{"country": c, "split_by_region": s, "filing_currency": f} for c, s, f in countries]})
    assert r.status_code == 200, r.text
    return tid


REPORT = "/api/reports/sales-tax?tenant={}&date_from=2026-10-01&date_to=2026-10-31"


# ---------------------------------------------------------------- sign-in
def test_signed_out_requests_are_refused(portal):
    c = portal.client()
    for path in ("/api/session", "/api/admin/tenants", REPORT.format("x")):
        assert c.get(path).status_code == 401


def test_wrong_password_and_unknown_email_look_the_same(portal):
    c = portal.client()
    a = c.post("/api/auth/login", json={"email": ADMIN[0], "password": "nope-nope-nope"}, headers=H)
    b = c.post("/api/auth/login", json={"email": "nobody@taxcart.test", "password": "nope-nope-nope"}, headers=H)
    assert a.status_code == b.status_code == 401 and a.json() == b.json()
    assert "tc_session" not in c.cookies


def test_first_sign_in_forces_a_password_change(portal):
    c = portal.client()
    r = c.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}, headers=H)
    assert r.json()["must_change_password"] is True
    assert c.get("/api/session").json()["tenants"] == []
    assert c.get("/api/admin/tenants").status_code == 403
    assert c.get("/api/admin/tenants").json()["error"]["code"] == "password_change_required"
    weak = c.post("/api/auth/change-password", json={"current_password": ADMIN[1], "new_password": "short"}, headers=H)
    assert weak.status_code == 400
    wrong = c.post("/api/auth/change-password", json={"current_password": "x", "new_password": "a-much-better-password"}, headers=H)
    assert wrong.status_code == 400
    ok = c.post("/api/auth/change-password", json={"current_password": ADMIN[1], "new_password": "a-much-better-password"}, headers=H)
    assert ok.status_code == 200
    assert c.get("/api/admin/tenants").status_code == 200
    # the old password no longer works
    assert portal.client().post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}, headers=H).status_code == 401


def test_session_cookie_is_http_only_and_logout_ends_it(portal):
    c = portal.client()
    r = c.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}, headers=H)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    token = c.cookies["tc_session"]
    assert c.post("/api/auth/logout", headers=H).status_code == 200
    stale = portal.client()
    stale.cookies.set("tc_session", token)
    assert stale.get("/api/session").status_code == 401


def test_changing_password_signs_out_other_devices(portal):
    first = portal.client()
    first.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}, headers=H)
    second = portal.client()
    second.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}, headers=H)
    second.post("/api/auth/change-password", json={"current_password": ADMIN[1], "new_password": "a-much-better-password"}, headers=H)
    assert first.get("/api/session").status_code == 401
    assert second.get("/api/session").status_code == 200


def test_too_many_wrong_passwords_locks_the_address_for_a_while(portal):
    c = portal.client()
    for _ in range(security.MAX_FAILS_PER_EMAIL):
        assert c.post("/api/auth/login", json={"email": ADMIN[0], "password": "wrong-wrong-wrong"}, headers=H).status_code == 401
    # even the right password is refused while locked
    assert c.post("/api/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}, headers=H).status_code == 429


def test_changes_need_our_header_and_origin(portal):
    c = portal.client()
    creds = {"email": ADMIN[0], "password": ADMIN[1]}
    assert c.post("/api/auth/login", json=creds).status_code == 403
    assert c.post("/api/auth/login", json=creds, headers={"X-Requested-With": "taxcart", "Origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/auth/login", json=creds, headers=H).status_code == 200


def test_passwords_are_stored_hashed(portal):
    with psycopg.connect(DB) as conn:
        stored = conn.execute("SELECT password_hash FROM users").fetchone()[0]
    assert stored.startswith("scrypt$") and ADMIN[1] not in stored


def test_bootstrap_runs_only_when_there_are_no_logins(portal):
    staff = portal.staff()
    settings = config.Settings(database_url=DB, engine_url="http://e", engine_key="k", origins=("http://localhost",),
                               session_days=7, cookie_secure=False, bootstrap_email="second@taxcart.test",
                               bootstrap_password="another-long-password-2")
    create_app(settings)
    with psycopg.connect(DB) as conn:
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 1
    assert staff.get("/api/session").status_code == 200


# ---------------------------------------------------------------- staff setup
def test_staff_sets_up_a_client(portal):
    staff = portal.staff()
    tid = make_tenant(staff)
    t = staff.get("/api/admin/tenants").json()["tenants"][0]
    assert t["id"] == tid and t["shop_domain"] == "shop-a.myshopify.com"
    assert t["countries"] == [{"country": "US", "split_by_region": True, "filing_currency": None, "vat_included_rate": None, "filing_frequency": None, "registered_regions": None, "registered_from": None},
                              {"country": "GB", "split_by_region": False, "filing_currency": "GBP", "vat_included_rate": None, "filing_frequency": None, "registered_regions": None, "registered_from": None}]
    added = staff.post(f"/api/admin/tenants/{tid}/users", json={"email": "Owner@Acme.test"}, headers=H).json()
    assert added["email"] == "owner@acme.test" and len(added["temporary_password"]) >= 12
    assert [u["email"] for u in added["tenant"]["users"]] == ["owner@acme.test"]
    # adding the same person to a second client does not issue a new password
    other = make_tenant(staff, name="Beta Ltd", shop="shop-b.myshopify.com")
    again = staff.post(f"/api/admin/tenants/{other}/users", json={"email": "owner@acme.test"}, headers=H).json()
    assert again["temporary_password"] is None


@pytest.mark.parametrize("payload", [
    {"shop_domain": "evil.example.com"}, {"shop_domain": "a b.myshopify.com"},
    {"countries": [{"country": "USA"}]}, {"countries": [{"country": "US"}, {"country": "us"}]},
    {"countries": "US"}, {"name": ""}, {"countries": [{"country": "GB", "filing_currency": "POUND"}]},
    {"countries": [{"country": "NL", "vat_included_rate": "abc"}]}, {"countries": [{"country": "NL", "vat_included_rate": 0}]},
    {"countries": [{"country": "NL", "vat_included_rate": 120}]}, {"countries": [{"country": "NL", "vat_included_rate": "21.123"}]},
    {"countries": [{"country": "GB", "filing_frequency": "weekly"}]},
])
def test_bad_setup_values_are_rejected(portal, payload):
    staff = portal.staff()
    tid = make_tenant(staff)
    assert staff.put(f"/api/admin/tenants/{tid}", json=payload, headers=H).status_code == 400
    # and nothing was changed
    t = staff.get("/api/admin/tenants").json()["tenants"][0]
    assert t["shop_domain"] == "shop-a.myshopify.com" and len(t["countries"]) == 2


def test_clients_cannot_use_staff_endpoints(portal):
    staff = portal.staff()
    tid = make_tenant(staff)
    c = portal.client_login(staff, tid, "owner@acme.test")
    assert c.get("/api/admin/tenants").status_code == 403
    assert c.post("/api/admin/tenants", json={"name": "X"}, headers=H).status_code == 403
    assert c.put(f"/api/admin/tenants/{tid}", json={"countries": []}, headers=H).status_code == 403
    assert c.post(f"/api/admin/tenants/{tid}/users", json={"email": "x@y.test"}, headers=H).status_code == 403


def test_reset_and_disable(portal):
    staff = portal.staff()
    tid = make_tenant(staff)
    c = portal.client_login(staff, tid, "owner@acme.test")
    uid = staff.get("/api/admin/tenants").json()["tenants"][0]["users"][0]["id"]
    reset = staff.post(f"/api/admin/users/{uid}/reset-password", headers=H).json()
    assert c.get("/api/session").status_code == 401            # signed out everywhere
    fresh = portal.client()
    assert fresh.post("/api/auth/login", json={"email": "owner@acme.test", "password": reset["temporary_password"]}, headers=H).json()["must_change_password"] is True
    assert staff.put(f"/api/admin/users/{uid}", json={"disabled": True}, headers=H).status_code == 200
    assert fresh.get("/api/session").status_code == 401
    assert portal.client().post("/api/auth/login", json={"email": "owner@acme.test", "password": reset["temporary_password"]}, headers=H).status_code == 401


def test_staff_logins_cannot_be_reset_or_disabled_here(portal):
    staff = portal.staff()
    with psycopg.connect(DB) as conn:
        admin_id = str(conn.execute("SELECT id FROM users").fetchone()[0])
    assert staff.post(f"/api/admin/users/{admin_id}/reset-password", headers=H).status_code == 404
    assert staff.put(f"/api/admin/users/{admin_id}", json={"disabled": True}, headers=H).status_code == 404


# ---------------------------------------------------------------- report
def test_client_sees_their_report_without_review_items(portal):
    staff = portal.staff()
    tid = make_tenant(staff)
    c = portal.client_login(staff, tid, "owner@acme.test")
    r = c.get(REPORT.format(tid))
    assert r.status_code == 200, r.text
    body = r.json()
    assert portal.engine_calls[-1] == ("shop-a.myshopify.com", date(2026, 10, 1), date(2026, 10, 31), ["US", "GB"], ["US"], {"GB": "GBP"})
    assert body["status"] == "ready" and body["store_currency"] == "USD" and body["tenant"]["name"] == "Acme Pty Ltd"
    assert "review" not in body and "shop" not in body and "exceptions" not in str(body)
    assert [(t["currency"], t["net_tax"]) for t in body["totals_by_currency"]] == [("GBP", "16.0000"), ("USD", "758.3600")]
    us, gb = body["countries"]
    # US files in the store currency: one part, by state
    assert us["filing_currency"] == "USD" and len(us["parts"]) == 1
    usp = us["parts"][0]
    assert usp["currency"] == "USD" and usp["in_filing_currency"] and usp["orders"] == 6 and usp["net_tax"] == "698.3600"
    assert [x["region"] for x in usp["regions"]] == ["CA", "TX"]
    tx = usp["regions"][1]
    assert [(k["title"], k["tax"]) for k in tx["components"]] == [("Santa Rosa City Tax", "152.7600"), ("Texas State Tax", "545.6000")]
    assert usp["regions"][0]["marketplace_tax"] == "7.2500" and usp["marketplace_tax"] == "7.2500"
    # GB files in GBP: the GBP part comes first, the order charged in USD is a separate, unconverted part
    assert gb["filing_currency"] == "GBP" and [(p["currency"], p["in_filing_currency"]) for p in gb["parts"]] == [("GBP", True), ("USD", False)]
    gbp, usd = gb["parts"]
    assert gbp["net_tax"] == "16.0000" and gbp["refunded_tax"] == "16.0000" and "regions" not in gbp
    assert gbp["components"] == [{"title": "GB VAT", "rate": "0.200000", "taxable_sales": "160.00", "tax": "32.0000"}]
    assert usd["net_tax"] == "60.0000" and [k["tax"] for k in usd["components"]] == ["60.0000"]


def test_staff_also_get_review_items(portal):
    staff = portal.staff()
    tid = make_tenant(staff)
    body = staff.get(REPORT.format(tid)).json()
    assert body["review"]["exceptions"]["untaxed"][0]["name"] == "#1002"
    assert body["review"]["outside_selection"][0]["country"] == "CA"


def test_a_configured_country_with_no_sales_still_appears(portal):
    staff = portal.staff()
    tid = make_tenant(staff, countries=(("US", True, None), ("GB", False, "GBP"), ("DE", False, "EUR")))
    de = staff.get(REPORT.format(tid)).json()["countries"][1]
    assert de["country"] == "DE" and de["filing_currency"] == "EUR"
    assert de["parts"] == [{"currency": "EUR", "in_filing_currency": True, "orders": 0, "net_sales": "0", "tax_charged": "0",
                            "refunded_tax": "0", "net_tax": "0", "marketplace_tax": "0", "components": []}]


def test_clients_cannot_see_another_clients_report(portal):
    staff = portal.staff()
    mine = make_tenant(staff)
    theirs = make_tenant(staff, name="Beta Ltd", shop="shop-b.myshopify.com")
    c = portal.client_login(staff, mine, "owner@acme.test")
    calls = len(portal.engine_calls)
    for other in (theirs, "00000000-0000-0000-0000-000000000000", "not-an-id"):
        r = c.get(REPORT.format(other))
        assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert len(portal.engine_calls) == calls                   # the engine was never asked
    assert [t["name"] for t in c.get("/api/session").json()["tenants"]] == ["Acme Pty Ltd"]
    assert len(staff.get("/api/session").json()["tenants"]) == 2


def test_report_explains_unfinished_setup(portal):
    staff = portal.staff()
    tid = staff.post("/api/admin/tenants", json={"name": "New Co"}, headers=H).json()["tenant"]["id"]
    body = staff.get(REPORT.format(tid)).json()
    assert body["status"] == "not_set_up" and body["missing"] == ["data_source", "countries"]
    assert portal.engine_calls == []


def test_report_rejects_bad_periods(portal):
    staff = portal.staff()
    tid = make_tenant(staff)
    assert staff.get(f"/api/reports/sales-tax?tenant={tid}&date_from=2026-11-01&date_to=2026-10-01").status_code == 400
    assert staff.get(f"/api/reports/sales-tax?tenant={tid}&date_from=2024-01-01&date_to=2026-10-01").status_code == 400
    r = staff.get(f"/api/reports/sales-tax?tenant={tid}&date_from=yesterday&date_to=2026-10-01")
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_request"


def test_engine_trouble_is_reported_plainly(portal):
    staff = portal.staff()
    tid = make_tenant(staff)
    portal.engine_error = engine.EngineError("The reporting service is starting up. Please try again in a minute.", 503)
    r = staff.get(REPORT.format(tid))
    assert r.status_code == 503 and "starting up" in r.json()["error"]["message"]


# ---------------------------------------------------------------- pages
def test_pages_are_served_with_security_headers(portal):
    r = portal.client().get("/")
    assert r.status_code == 200 and "Taxcart" in r.text
    assert "script-src 'self'" in r.headers["content-security-policy"] and r.headers["x-frame-options"] == "DENY"
    api = portal.client().get("/api/session")
    assert api.headers["cache-control"] == "no-store"
    assert portal.client().get("/js/app.js").headers["cache-control"] == "no-cache"
    assert portal.client().get("/api/nope").status_code == 404


def test_shape_includes_converted_amounts_and_filing_total():
    import copy
    from portal.engine import shape
    s = copy.deepcopy(SUMMARY)
    gb_usd = next(r for r in s["by_jurisdiction"] if r["country"] == "GB" and r["currency"] == "USD")
    gb_usd["converted"] = {"currency": "GBP", "net_sales": "80.00", "tax_charged": "48.00", "refunded_tax": "0.00",
                           "refund_tax_adjustments": "0.00", "net_tax": "48.00", "channel_liable_tax": "0.00",
                           "rates": [{"source": "HMRC monthly rate", "period": "2026-10", "rate": "1.25", "quote": "USD per GBP 1"}]}
    configured = [{"country": "US", "split_by_region": True, "filing_currency": "USD"},
                  {"country": "GB", "split_by_region": False, "filing_currency": "GBP"}]
    out = shape(s, configured, staff=False)
    gb = next(c for c in out["countries"] if c["country"] == "GB")
    other = gb["parts"][1]
    assert other["currency"] == "USD" and Decimal(other["converted"]["net_tax"]) == Decimal("48.0000") and other["converted"]["rates"][0]["period"] == "2026-10"
    ft = gb["filing_total"]
    assert ft["currency"] == "GBP" and ft["complete"] and ft["converted_parts"] == 1 and ft["orders"] == 3
    assert Decimal(ft["net_tax"]) == Decimal("64.0000") and Decimal(ft["net_sales"]) == Decimal("240.0000")
    # Headline: GB counted once, in GBP; the USD bucket holds US only.
    T = {t["currency"]: t for t in out["totals_by_currency"]}
    assert Decimal(T["GBP"]["net_tax"]) == Decimal("64.0000") and T["GBP"]["orders"] == 3 and Decimal(T["USD"]["net_tax"]) == Decimal("698.3600")

    # No rate: the part stays unconverted, the filing total says it is incomplete, nothing is guessed.
    gb_usd["converted"] = {"currency": "GBP", "unavailable": "HMRC rates for October 2026 could not be fetched"}
    out = shape(s, configured, staff=False)
    gb = next(c for c in out["countries"] if c["country"] == "GB")
    assert gb["parts"][1]["converted"]["unavailable"] and not gb["filing_total"]["complete"]
    assert Decimal(gb["filing_total"]["net_tax"]) == Decimal("16.0000")
    T = {t["currency"]: t for t in out["totals_by_currency"]}
    assert Decimal(T["GBP"]["net_tax"]) == Decimal("16.0000") and Decimal(T["USD"]["net_tax"]) == Decimal("758.3600")


def test_vat_included_rate_is_saved_and_sent_to_the_engine(portal):
    staff = portal.staff()
    tid = make_tenant(staff)
    r = staff.put(f"/api/admin/tenants/{tid}", headers=H, json={"countries": [
        {"country": "NL", "split_by_region": False, "filing_currency": "EUR", "vat_included_rate": "21%"}]})
    assert r.status_code == 200, r.text
    assert r.json()["tenant"]["countries"] == [{"country": "NL", "split_by_region": False, "filing_currency": "EUR", "vat_included_rate": "21.00", "filing_frequency": None, "registered_regions": None, "registered_from": None}]
    assert staff.get(f"/api/reports/sales-tax?tenant={tid}&date_from=2026-10-01&date_to=2026-10-31", headers=H).status_code == 200
    assert portal.included_calls[-1] == {"NL": "21.00"}


def test_shape_shows_vat_worked_out_of_prices():
    from portal.engine import shape
    s = {"date_from": "2026-10-01", "date_to": "2026-10-31", "currencies": ["EUR"], "by_component": [], "totals_by_currency": [],
         "exceptions": {"missing_destination": [], "untaxed": [], "refund_mismatch": []}, "outside_selection": [],
         "by_jurisdiction": [{"country": "NL", "province": None, "currency": "EUR", "filing_currency": "EUR",
                              "in_filing_currency": True, "orders": 2, "net_sales": "150.00", "tax_charged": "31.50",
                              "refunds": 1, "refunded_tax": "10.50", "refund_tax_adjustments": "0", "net_tax": "21.00",
                              "channel_liable_tax": "0", "worked_out_tax": "31.50", "worked_out_taxable": "150.00",
                              "worked_out_refunded_tax": "10.50"}]}
    out = shape(s, [{"country": "NL", "split_by_region": False, "filing_currency": "EUR", "vat_included_rate": "21.00"}], staff=False)
    part = out["countries"][0]["parts"][0]
    assert part["worked_out"] == {"rate": "21.00", "tax": "31.50", "taxable_sales": "150.00", "refunded_tax": "10.50"}
    comp = part["components"][-1]
    assert comp["worked_out"] and Decimal(comp["rate"]) == Decimal("0.21") and comp["tax"] == "31.50"


def test_staff_password_reset_from_environment(portal):
    staff = portal.staff()                      # password now "a-much-better-password"
    c = portal.client()
    for _ in range(6):                          # lock the account out
        c.post("/api/auth/login", json={"email": ADMIN[0], "password": "wrong-password-xx"}, headers=H)
    def boot(email, password):
        return create_app(config.Settings(
            database_url=DB, engine_url="http://e", engine_key="k", origins=("http://localhost",),
            session_days=7, cookie_secure=False, bootstrap_email="", bootstrap_password="",
            reset_email=email, reset_password=password))
    boot(ADMIN[0].upper(), "recovery-password-123")
    assert staff.get("/api/session").status_code == 401           # old sessions signed out
    app = TestClient(portal.app, base_url="http://localhost")
    r = app.post("/api/auth/login", json={"email": ADMIN[0], "password": "recovery-password-123"}, headers=H)
    assert r.status_code == 200 and r.json()["must_change_password"], r.text
    assert app.post("/api/auth/change-password", headers=H, json={
        "current_password": "recovery-password-123", "new_password": "my-new-staff-password"}).status_code == 200
    boot(ADMIN[0], "recovery-password-123")                       # restart: applied once only
    assert app.post("/api/auth/login", json={"email": ADMIN[0], "password": "my-new-staff-password"},
                    headers=H).status_code == 200
    with pytest.raises(RuntimeError):                             # weak reset password refused
        boot(ADMIN[0], "short")
    tid = make_tenant(app)
    portal.client_login(app, tid, "client@acme.test")
    with pytest.raises(RuntimeError):                             # never turns a client login into staff
        boot("client@acme.test", "recovery-password-456")


def test_forgot_password_emails_a_one_time_link(portal, monkeypatch):
    from portal import mailer
    sent = []
    monkeypatch.setattr(mailer, "send", lambda _s, to, subject, text, html: sent.append((to, text)) or True)
    staff = portal.staff()
    tid = make_tenant(staff)
    client = portal.client_login(staff, tid, "client@acme.test")
    c = portal.client()
    for _ in range(6):                                            # locked out by wrong passwords
        c.post("/api/auth/login", json={"email": "client@acme.test", "password": "wrong-password-xx"}, headers=H)

    unknown = c.post("/api/auth/forgot", json={"email": "nobody@acme.test"}, headers=H)
    r = c.post("/api/auth/forgot", json={"email": "Client@Acme.test"}, headers=H)
    assert r.status_code == unknown.status_code == 200
    assert r.json() == unknown.json()                             # same answer either way
    assert [to for to, _ in sent] == ["client@acme.test"]
    token = sent[0][1].split("#reset=")[1].split()[0]
    assert "http://localhost/#reset=" in sent[0][1]

    assert c.post("/api/auth/reset", json={"token": token, "new_password": "short"}, headers=H).json()["error"]["code"] == "weak_password"
    r = c.post("/api/auth/reset", json={"token": token, "new_password": "reset-by-email-password"}, headers=H)
    assert r.status_code == 200, r.text
    s = c.get("/api/session").json()
    assert s["user"]["email"] == "client@acme.test" and not s["user"]["must_change_password"]
    assert client.get("/api/session").status_code == 401         # other devices signed out
    again = c.post("/api/auth/reset", json={"token": token, "new_password": "another-password-here"}, headers=H)
    assert again.json()["error"]["code"] == "invalid_link"        # one use only
    fresh = portal.client()
    assert fresh.post("/api/auth/login", json={"email": "client@acme.test", "password": "reset-by-email-password"},
                      headers=H).status_code == 200               # lockout cleared

    # A newer link replaces an older one; at most three emails an hour per address.
    for _ in range(4):
        c.post("/api/auth/forgot", json={"email": "client@acme.test"}, headers=H)
    assert len(sent) == 3
    older, newest = sent[1][1].split("#reset=")[1].split()[0], sent[2][1].split("#reset=")[1].split()[0]
    assert c.post("/api/auth/reset", json={"token": older, "new_password": "older-link-password"}, headers=H).status_code == 400
    assert c.post("/api/auth/reset", json={"token": newest, "new_password": "newest-link-password"}, headers=H).status_code == 200

    # Disabled logins get no email, and a link from another site is refused.
    assert c.post("/api/auth/forgot", json={"email": "x@y.z"}, headers={"Origin": "http://localhost"}).status_code == 403
    assert c.post("/api/auth/forgot", json={"email": "not-an-email"}, headers=H).status_code == 400


def test_mailer_without_a_key_sends_nothing():
    from portal import mailer
    s = config.Settings(database_url="", engine_url="", engine_key="", origins=("http://localhost",), session_days=7,
                        cookie_secure=False, bootstrap_email="", bootstrap_password="")
    assert mailer.send(s, "a@b.c", "x", "y", "<p>y</p>") is False


def test_team_staff_logins(portal):
    staff = portal.staff()
    me = staff.get("/api/admin/staff").json()
    assert len(me["staff"]) == 1 and me["staff"][0]["id"] == me["me"]

    r = staff.post("/api/admin/staff", json={"email": "Stef@Taxcart.test"}, headers=H)
    assert r.status_code == 200, r.text
    temp = r.json()["temporary_password"]
    stef = next(u for u in r.json()["staff"] if u["email"] == "stef@taxcart.test")
    assert stef["must_change_password"] and not stef["disabled"]
    assert staff.post("/api/admin/staff", json={"email": "stef@taxcart.test"}, headers=H).status_code == 409

    # A client login cannot be turned into staff.
    tid = make_tenant(staff)
    portal.client_login(staff, tid, "client@acme.test")
    assert staff.post("/api/admin/staff", json={"email": "client@acme.test"}, headers=H).json()["error"]["code"] == "client_login"

    # The new staff member can sign in and sees every client.
    c = portal.client()
    assert c.post("/api/auth/login", json={"email": "stef@taxcart.test", "password": temp}, headers=H).status_code == 200
    c.post("/api/auth/change-password", json={"current_password": temp, "new_password": "stef-own-password-1"}, headers=H)
    assert c.get("/api/admin/tenants").status_code == 200

    # Disabling signs her out; you cannot disable or reset yourself here.
    assert staff.put(f"/api/admin/staff/{stef['id']}", json={"disabled": True}, headers=H).status_code == 200
    assert c.get("/api/session").status_code == 401
    assert staff.put(f"/api/admin/staff/{me['me']}", json={"disabled": True}, headers=H).json()["error"]["code"] == "own_login"
    assert staff.post(f"/api/admin/staff/{me['me']}/reset-password", headers=H).status_code == 400
    r = staff.post(f"/api/admin/staff/{stef['id']}/reset-password", headers=H)
    assert r.status_code == 200 and r.json()["temporary_password"]

    # Clients cannot reach the team endpoints.
    client = portal.client()
    client.post("/api/auth/login", json={"email": "client@acme.test", "password": "wrong"}, headers=H)
    assert portal.client().get("/api/admin/staff").status_code == 401


# ---------------------------------------------------------------- filing frequency and filed returns
import base64 as _b64

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def test_filing_frequency_is_saved_and_shown_in_the_report(portal):
    staff = portal.staff()
    tid = make_tenant(staff)
    r = staff.put(f"/api/admin/tenants/{tid}", headers=H, json={"countries": [
        {"country": "GB", "filing_currency": "GBP", "filing_frequency": "quarterly"},
        {"country": "FR", "filing_currency": "EUR", "filing_frequency": "monthly"},
        {"country": "DE", "filing_currency": "EUR", "filing_frequency": "monthly"}]})
    assert r.status_code == 200, r.text
    freq = {c["country"]: c["filing_frequency"] for c in r.json()["tenant"]["countries"]}
    assert freq == {"GB": "quarterly", "FR": "monthly", "DE": "monthly"}
    client = portal.client_login(staff, tid, "owner@acme.test")
    data = client.get(f"/api/returns?tenant={tid}").json()
    assert {c["country"]: c["filing_frequency"] for c in data["schedule"]} == freq
    report = client.get(REPORT.format(tid)).json()
    assert {c["country"]: c["filing_frequency"] for c in report["countries"]} == freq


def test_staff_upload_returns_and_only_the_client_can_download(portal):
    staff = portal.staff()
    tid = make_tenant(staff, countries=(("GB", False, "GBP"), ("FR", False, "EUR"), ("DE", False, "EUR")))
    other = make_tenant(staff, name="Beta Ltd", shop="shop-b.myshopify.com")
    url = f"/api/admin/tenants/{tid}/returns"
    good = {"country": "EU", "period_from": "2026-06-01", "period_to": "2026-06-30",
            "filename": "EAU BAGS IOSS 2026 06.pdf", "content": _b64.b64encode(PDF).decode()}
    r = staff.post(url, json=good, headers=H)
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    assert r.json()["returns"][0]["filename"] == "EAU BAGS IOSS 2026 06.pdf"
    assert "data" not in r.json()["returns"][0]

    # Wrong type, fake PDF, country not set up, bad period, too big: all refused.
    for bad in ({"filename": "x.exe"}, {"content": _b64.b64encode(b"MZ not a pdf").decode()},
                {"country": "NZ"}, {"period_to": "2026-05-01"}, {"content": "!!!"},
                {"content": _b64.b64encode(b"%PDF-" + b"0" * (10 * 1024 * 1024)).decode()}):
        assert staff.post(url, json={**good, **bad}, headers=H).status_code == 400, bad

    owner = portal.client_login(staff, tid, "owner@acme.test")
    listed = owner.get(f"/api/returns?tenant={tid}").json()["returns"]
    assert [x["id"] for x in listed] == [rid]
    d = owner.get(f"/api/returns/{rid}/download")
    assert d.status_code == 200 and d.content == PDF
    assert d.headers["content-type"] == "application/pdf"
    assert d.headers["content-disposition"].startswith("attachment;")
    assert d.headers["cache-control"] == "no-store"

    # Another client's login cannot list or download it, and clients cannot upload or delete.
    stranger = portal.client_login(staff, other, "someone@beta.test")
    assert stranger.get(f"/api/returns?tenant={tid}").status_code == 404
    assert stranger.get(f"/api/returns/{rid}/download").status_code == 404
    assert owner.post(url, json=good, headers=H).status_code == 403
    assert owner.delete(f"/api/admin/returns/{rid}", headers=H).status_code == 403
    assert portal.client().get(f"/api/returns/{rid}/download").status_code == 401

    # Staff can delete it.
    assert staff.delete(f"/api/admin/returns/{rid}", headers=H).json()["returns"] == []
    assert owner.get(f"/api/returns/{rid}/download").status_code == 404


def test_new_logins_get_an_email_to_choose_their_password(monkeypatch):
    from portal import mailer
    sent = []
    monkeypatch.setattr(mailer, "send", lambda _s, to, subject, text, html: sent.append((to, subject, text)) or True)
    portal = Portal(resend_api_key="test-key")
    staff = portal.staff()
    tid = make_tenant(staff, name="EAU Bags")

    r = staff.post(f"/api/admin/tenants/{tid}/users", json={"email": "claudine@eau.test"}, headers=H).json()
    assert r["emailed"] and r["temporary_password"] is None
    to, subject, text = sent[-1]
    assert to == "claudine@eau.test" and subject == "Your Taxcart login" and "for EAU Bags" in text
    assert "\u2014" not in text
    token = text.split("#reset=")[1].split()[0]
    c = portal.client()
    assert c.post("/api/auth/reset", json={"token": token, "new_password": "claudine-own-password"}, headers=H).status_code == 200
    assert c.get(REPORT.format(tid)).status_code == 200          # signed in, no forced change

    r = staff.post("/api/admin/staff", json={"email": "stef@taxcart.test"}, headers=H).json()
    assert r["emailed"] and r["temporary_password"] is None and sent[-1][0] == "stef@taxcart.test"
    stef = next(u for u in r["staff"] if u["email"] == "stef@taxcart.test")
    r = staff.post(f"/api/admin/staff/{stef['id']}/reset-password", headers=H).json()
    assert r["emailed"] and sent[-1][1] == "Choose a new Taxcart password"


def test_staff_can_list_every_order_and_clients_cannot(portal):
    staff = portal.staff()
    tid = make_tenant(staff)
    url = f"/api/reports/orders?tenant={tid}&date_from=2026-08-01&date_to=2026-09-30"
    r = staff.get(url)
    assert r.status_code == 200 and r.json()["shop"] == "shop-a.myshopify.com" and r.json()["orders"][0]["name"] == "#1"
    assert portal.order_calls[-1] == ("shop-a.myshopify.com", ["GB", "US"])
    assert staff.get(REPORT.format(tid)).json()["review"]["shop"] == "shop-a.myshopify.com"
    client = portal.client_login(staff, tid, "owner@acme.test")
    assert client.get(url).status_code == 403


def test_eu_scheme_is_saved_and_shown(portal):
    staff = portal.staff()
    tid = make_tenant(staff, countries=(("FR", False, "EUR"), ("DE", False, "EUR")))
    assert staff.put(f"/api/admin/tenants/{tid}", json={"eu_scheme": "both-ish"}, headers=H).status_code == 400
    r = staff.put(f"/api/admin/tenants/{tid}", json={"eu_scheme": "ioss"}, headers=H)
    assert r.status_code == 200 and r.json()["tenant"]["eu_scheme"] == "ioss"
    assert staff.get(f"/api/returns?tenant={tid}").json()["tenant"]["eu_scheme"] == "ioss"
    assert staff.get(f"/api/admin/tenants/{tid}", headers=H).json().get("tenant", {}).get("eu_scheme", "ioss") == "ioss"


def test_internal_files_stay_with_staff_until_shared(portal):
    staff = portal.staff()
    tid = make_tenant(staff, countries=(("GB", False, "GBP"),))
    url = f"/api/admin/tenants/{tid}/returns"
    xlsx = _b64.b64encode(b"PK\x03\x04 working").decode()
    r = staff.post(url, json={"kind": "working", "country": "GB", "period_from": "2026-08-01", "period_to": "2026-09-30",
                              "filename": "UK VAT working.xlsx", "content": xlsx}, headers=H)
    assert r.status_code == 200, r.text
    wid = r.json()["id"]
    assert r.json()["returns"][0]["visible_to_client"] is False
    # A note with no country or period is fine for anything but a filed return.
    assert staff.post(url, json={"kind": "correspondence", "filename": "email.eml", "content": _b64.b64encode(b"From: x").decode()}, headers=H).status_code == 200
    assert staff.post(url, json={"kind": "return", "filename": "r.pdf", "content": _b64.b64encode(PDF).decode()}, headers=H).status_code == 400
    assert staff.post(url, json={"kind": "secret", "filename": "r.pdf", "content": _b64.b64encode(PDF).decode()}, headers=H).status_code == 400

    owner = portal.client_login(staff, tid, "owner@acme.test")
    assert owner.get(f"/api/returns?tenant={tid}").json()["returns"] == []
    assert owner.get(f"/api/returns/{wid}/download").status_code == 404
    assert len(staff.get(f"/api/returns?tenant={tid}").json()["returns"]) == 2

    assert staff.put(f"/api/admin/returns/{wid}", json={"visible_to_client": True}, headers=H).status_code == 200
    assert [x["id"] for x in owner.get(f"/api/returns?tenant={tid}").json()["returns"]] == [wid]
    assert owner.get(f"/api/returns/{wid}/download").status_code == 200
    assert owner.put(f"/api/admin/returns/{wid}", json={"visible_to_client": False}, headers=H).status_code == 403


def test_registered_states_and_removing_staff(portal):
    staff = portal.staff()
    tid = make_tenant(staff)
    r = staff.put(f"/api/admin/tenants/{tid}", headers=H, json={"countries": [
        {"country": "US", "split_by_region": True, "registered_regions": "ny, ca,CA"}]})
    assert r.status_code == 200 and r.json()["tenant"]["countries"][0]["registered_regions"] == ["CA", "NY"]
    assert staff.put(f"/api/admin/tenants/{tid}", headers=H, json={"countries": [
        {"country": "US", "registered_regions": ["California!"]}]}).status_code == 400
    report = staff.get(REPORT.format(tid)).json()
    assert report["countries"][0]["registered_regions"] == ["CA", "NY"]

    r = staff.post("/api/admin/staff", json={"email": "harry@taxcart.test"}, headers=H).json()
    harry = next(u for u in r["staff"] if u["email"] == "harry@taxcart.test")
    staff.post(f"/api/admin/tenants/{tid}/users", json={"email": "harry@taxcart.test"}, headers=H)
    r = staff.delete(f"/api/admin/staff/{harry['id']}", headers=H)
    assert r.status_code == 200 and all(u["email"] != "harry@taxcart.test" for u in r.json()["staff"])
    users = staff.get("/api/admin/tenants", headers=H).json()["tenants"]
    assert any(u["email"] == "harry@taxcart.test" for t in users for u in t["users"])


def test_filing_calendar_steps_and_due_list(portal):
    staff = portal.staff()
    tid = make_tenant(staff, countries=(("GB", False, "GBP"),))
    r = staff.put(f"/api/admin/tenants/{tid}", headers=H, json={"countries": [
        {"country": "GB", "filing_currency": "GBP", "filing_frequency": "quarterly", "registered_from": "2026-08-01"}]})
    assert r.status_code == 200 and r.json()["tenant"]["countries"][0]["registered_from"] == "2026-08-01"
    fs = staff.get(f"/api/filings?tenant={tid}").json()["filings"]
    first = next(f for f in fs if f["period_from"] == "2026-08-01")
    assert first["period_to"] == "2026-09-30" and first["deadline"] == "2026-11-07"
    assert any(s["key"] == "to_vendor" for s in first["steps"])       # team-only step, staff see it
    assert [s["due"] for s in first["steps"] if s["key"] in ("orders", "funds", "filed")] == ["2026-10-05", "2026-10-10", "2026-11-05"]

    owner = portal.client_login(staff, tid, "owner@acme.test")
    cf = next(f for f in owner.get(f"/api/filings?tenant={tid}").json()["filings"] if f["period_from"] == "2026-08-01")
    assert all(s["client_sees"] for s in cf["steps"]) and not any(s["key"] == "to_vendor" for s in cf["steps"])
    # The client approves their orders, but cannot mark our team's steps.
    ok = owner.post("/api/filings/step", json={"tenant": tid, "code": "GB", "period_from": "2026-08-01", "step": "orders"}, headers=H)
    assert ok.status_code == 200
    assert owner.post("/api/filings/step", json={"tenant": tid, "code": "GB", "period_from": "2026-08-01", "step": "filed"}, headers=H).status_code == 403
    due = staff.get("/api/admin/filings/due").json()["filings"]
    assert any(d["tenant"]["id"] == tid and d["period_from"] == "2026-08-01" for d in due)
    # Uploading the filed return completes the filing.
    staff.post(f"/api/admin/tenants/{tid}/returns", json={"country": "GB", "period_from": "2026-08-01", "period_to": "2026-09-30",
               "filename": "UK.pdf.pdf", "content": _b64.b64encode(PDF).decode()}, headers=H)
    f = next(f for f in staff.get(f"/api/filings?tenant={tid}").json()["filings"] if f["period_from"] == "2026-08-01")
    assert f["status"] == "filed" and f["next"] is None
    assert staff.get(f"/api/returns?tenant={tid}").json()["returns"][0]["filename"] == "UK.pdf"
    # Filed in full, it drops off the team's queue.
    due = staff.get("/api/admin/filings/due").json()["filings"]
    assert not any(d["tenant"]["id"] == tid and d["period_from"] == "2026-08-01" for d in due)
    assert owner.get("/api/admin/filings/due").status_code == 403


def test_staff_can_correct_a_file(portal):
    staff = portal.staff()
    tid = make_tenant(staff, countries=(("NZ", False, "NZD"),))
    r = staff.post(f"/api/admin/tenants/{tid}/returns", json={"country": "NZ", "period_from": "2026-06-01", "period_to": "2026-09-30",
                   "filename": "NZ.pdf", "content": _b64.b64encode(PDF).decode()}, headers=H).json()
    r = staff.put(f"/api/admin/returns/{r['id']}", json={"period_from": "2026-07-01", "period_to": "2026-09-30", "filename": "NZ Q3.pdf.pdf"}, headers=H)
    assert r.status_code == 200
    row = r.json()["returns"][0]
    assert row["period_from"] == "2026-07-01" and row["filename"] == "NZ Q3.pdf"


def _gb(staff):
    tid = make_tenant(staff, countries=(("GB", False, "GBP"),))
    staff.put(f"/api/admin/tenants/{tid}", headers=H, json={"countries": [
        {"country": "GB", "filing_currency": "GBP", "filing_frequency": "quarterly", "registered_from": "2026-08-01"}]})
    ref = {"tenant": tid, "code": "GB", "period_from": "2026-08-01"}

    def filing(who):
        return next(f for f in who.get(f"/api/filings?tenant={tid}").json()["filings"] if f["period_from"] == "2026-08-01")

    def calc(name, content=PDF, visible=True):
        r = staff.post(f"/api/admin/tenants/{tid}/returns", headers=H, json={
            "kind": "calculation", "country": "GB", "period_from": "2026-08-01", "period_to": "2026-09-30",
            "visible_to_client": visible, "filename": name, "content": _b64.b64encode(content).decode()})
        assert r.status_code == 200, r.text
        return r.json()["id"]
    return tid, ref, filing, calc


def _step(f, key):
    return next(s for s in f["steps"] if s["key"] == key)


def test_calculation_approval_receipt_and_history(monkeypatch):
    from portal import mailer
    sent = []
    monkeypatch.setattr(mailer, "send", lambda _s, to, subject, text, html: sent.append((to, subject, text)) or True)
    portal = Portal()
    staff = portal.staff()
    tid, ref, filing, calc = _gb(staff)
    owner = portal.client_login(staff, tid, "owner@acme.test")
    other = make_tenant(staff, name="Beta", shop="shop-b.myshopify.com")
    stranger = portal.client_login(staff, other, "x@beta.test")
    post = lambda who, path, **kw: who.post(path, json={**ref, **kw}, headers=H)
    receipt = {"filename": "receipt.pdf", "content": _b64.b64encode(PDF).decode()}

    # Nothing to approve yet; ticking is not a way round it, for client or staff; nor is paying first.
    assert post(owner, "/api/filings/decision", decision="approved", file_id="x").status_code == 409
    assert post(owner, "/api/filings/step", step="calc_approved").status_code == 400
    assert post(staff, "/api/filings/step", step="calc_approved").status_code == 400
    assert post(staff, "/api/filings/step", step="calc_shared").status_code == 400
    assert post(owner, "/api/filings/step", step="funds").status_code == 403
    assert post(owner, "/api/filings/receipt", **receipt).status_code == 409

    # A team-only draft does not count as shared.
    calc("draft.pdf", visible=False)
    assert not _step(filing(staff), "calc_shared")["done"] and filing(owner)["calculation"] is None

    first = calc("calc v1.pdf")
    assert _step(filing(owner), "calc_shared")["done"]
    assert post(owner, "/api/filings/decision", decision="issue", file_id=first).status_code == 400      # must say what
    assert post(stranger, "/api/filings/decision", decision="approved", file_id=first).status_code == 404
    r = post(owner, "/api/filings/decision", decision="issue", file_id=first, comment="Order #12 was over 135")
    assert r.status_code == 200
    f = filing(staff)
    assert not _step(f, "calc_shared")["done"] and f["decision"] == "issue"
    assert f["next"]["key"] == "calc_shared"          # the correction is what our team does next
    assert sent[-1][0] == "team@taxcart.test" and "Order #12" in sent[-1][2]

    # A corrected file needs its own approval, and the old one can no longer be approved.
    second = calc("calc v2.pdf", PDF + b"2")
    f = filing(owner)
    assert _step(f, "calc_shared")["done"] and not _step(f, "calc_approved")["done"] and f["decision"] is None
    assert post(owner, "/api/filings/decision", decision="approved", file_id=first).status_code == 409
    assert post(owner, "/api/filings/decision", decision="approved", file_id=second).status_code == 200
    f = filing(staff)
    assert _step(f, "calc_approved")["done"] and _step(f, "calc_approved")["by"] == "owner@acme.test"
    assert [(h["decision"], h["filename"]) for h in f["history"]] == [("issue", "calc v1.pdf"), ("approved", "calc v2.pdf")]

    # The approved file is evidence: no deleting, hiding or renaming it.
    assert staff.delete(f"/api/admin/returns/{second}", headers=H).status_code == 409
    assert staff.put(f"/api/admin/returns/{second}", json={"visible_to_client": False}, headers=H).status_code == 409

    # Now the receipt, which our team still has to check.
    assert post(owner, "/api/filings/receipt", filename="r.exe", content="AAAA").status_code == 400
    assert post(stranger, "/api/filings/receipt", **receipt).status_code == 404
    assert post(owner, "/api/filings/receipt", **receipt).status_code == 200
    f = filing(staff)
    assert _step(f, "funds")["done"] and not _step(f, "instruct")["done"]
    assert "receipt" in sent[-1][1].lower()

    # Approving again after a third version is shared starts from nothing.
    calc("calc v3.pdf", PDF + b"3")
    assert not _step(filing(owner), "calc_approved")["done"]


def test_filed_without_approval_never_looks_approved(portal):
    staff = portal.staff()
    tid, ref, filing, calc = _gb(staff)
    staff.post(f"/api/admin/tenants/{tid}/returns", headers=H, json={"country": "GB", "period_from": "2026-08-01",
               "period_to": "2026-09-30", "filename": "UK.pdf", "content": _b64.b64encode(PDF).decode()})
    f = filing(staff)
    assert f["status"] == "filed" and f["next"] is None
    for key in ("orders", "calc_approved", "funds"):
        assert not _step(f, key)["done"] and _step(f, key)["skipped"]


def test_staff_can_record_an_approval_given_by_email(portal):
    staff = portal.staff()
    tid, ref, filing, calc = _gb(staff)
    owner = portal.client_login(staff, tid, "owner@acme.test")
    fid = calc("calc.pdf")
    assert staff.post("/api/filings/decision", json={**ref, "decision": "approved", "file_id": fid, "comment": "Email 7 Oct"}, headers=H).status_code == 200
    seen = filing(owner)["history"][0]
    assert seen["recorded_by_team"] and seen["by"] == "our team"            # never shown as the client's own click


def test_order_report_is_shared_and_frozen(portal):
    staff = portal.staff()
    tid, ref, filing, calc = _gb(staff)
    owner = portal.client_login(staff, tid, "owner@acme.test")
    url = f"/api/filings/report?tenant={tid}&code=GB&period_from=2026-08-01"
    assert owner.get(url).status_code == 404
    assert owner.post("/api/admin/filings/report", json=ref, headers=H).status_code == 403
    r = staff.post("/api/admin/filings/report", json=ref, headers=H)
    assert r.status_code == 200, r.text
    assert portal.order_calls[-1] == ("shop-a.myshopify.com", ["GB"])
    assert _step(filing(owner), "reports_shared")["done"]
    rep = owner.get(url).json()
    assert [(x["type"], x["order"], x["total"]) for x in rep["rows"]] == [
        ("Order", "#1", "120.00"), ("Order", "'=2+3", "120.00"), ("Refund", "#0", "-12.00")]
    assert rep["rows"][1]["note"] == "No tax charged in Shopify"
    t = rep["totals"][0]
    assert (t["orders"], t["refunds"], t["net"], t["tax"], t["total"]) == (2, 1, "210.00", "18.00", "228.00")
    assert owner.get(f"/api/returns/{rep['id']}/download").status_code == 200
    # Still running: nothing to share yet.
    fs = staff.get(f"/api/filings?tenant={tid}").json()["filings"]
    running = next(f for f in fs if f["status"] == "open")
    assert staff.post("/api/admin/filings/report", json={**ref, "period_from": running["period_from"]}, headers=H).status_code == 400


def test_order_report_works_vat_out_of_the_price():
    from portal import orderreport
    found = {"orders": [{"name": "#1", "order_id": 1, "country": "NL", "local_date": "2026-11-02", "charged_currency": "EUR",
                         "charged_net_sales": "121.00", "charged_tax": "0"}],
             "refunds": [{"name": "#1", "order_id": 1, "country": "NL", "local_date": "2026-11-05", "order_date": "2026-11-02", "order_untaxed": True,
                          "charged_currency": "EUR", "charged_net_sales": "60.50", "charged_tax": "0"}]}
    rep = orderreport.read(orderreport.build(found, "s.myshopify.com", {"NL": "21.00"}))
    assert [(r["net"], r["tax"], r["total"]) for r in rep["rows"]] == [("100.00", "21.00", "121.00"), ("-50.00", "-10.50", "-60.50")]


def test_client_is_emailed_only_when_staff_ask(monkeypatch):
    from portal import mailer
    sent = []
    monkeypatch.setattr(mailer, "send", lambda _s, to, subject, text, html: sent.append((to, subject, text)) or True)
    portal = Portal(resend_api_key="k")
    staff = portal.staff()
    tid, ref, filing, calc = _gb(staff)
    assert staff.post("/api/admin/filings/notify", json={**ref, "what": "calculation"}, headers=H).status_code == 409
    calc("calc.pdf")
    assert staff.post("/api/admin/filings/notify", json={**ref, "what": "calculation"}, headers=H).status_code == 400   # no logins
    staff.post(f"/api/admin/tenants/{tid}/users", json={"email": "owner@acme.test"}, headers=H)
    before = len(sent)
    r = staff.post("/api/admin/filings/notify", json={**ref, "what": "calculation"}, headers=H)
    assert r.status_code == 200 and r.json()["emailed"] == ["owner@acme.test"]
    assert len(sent) == before + 1 and "approve" in sent[-1][1] and "\u2014" not in sent[-1][2]


CRM = {**H, "X-CRM-Key": "secret"}
LINK = "https://crm.zoho.com.au/crm/org1/tab/Accounts/114152000000724058?pfrom=gsearch"


def test_crm_link_is_off_without_a_key_and_refuses_a_wrong_one(portal):
    assert portal.client().post("/api/crm/sync", json={}, headers=CRM).status_code == 404
    assert portal.client().post("/api/crm/sync", json={}, headers={**H, "X-CRM-Key": ""}).status_code == 404
    on = Portal(crm_sync_key="secret")
    assert on.client().post("/api/crm/sync", json={}, headers={**H, "X-CRM-Key": "nope"}).status_code == 404
    assert on.client().post("/api/crm/sync", json={}, headers=CRM).json() == {"filings": []}


def test_crm_gets_the_status_of_linked_clients_only():
    portal = Portal(crm_sync_key="secret")
    staff, crm = portal.staff(), portal.client()
    tid, ref, filing, calc = _gb(staff)
    owner = portal.client_login(staff, tid, "owner@acme.test")
    sync = lambda **b: crm.post("/api/crm/sync", json=b, headers=CRM).json()["filings"]
    assert sync() == []
    assert staff.put(f"/api/admin/tenants/{tid}", json={"crm_account": "not a link"}, headers=H).status_code == 400
    r = staff.put(f"/api/admin/tenants/{tid}", json={"crm_account": LINK}, headers=H)
    assert r.json()["tenant"]["crm_account_id"] == "114152000000724058"
    other = make_tenant(staff, name="Beta", shop="shop-b.myshopify.com")
    assert staff.put(f"/api/admin/tenants/{other}", json={"crm_account": LINK}, headers=H).status_code == 400
    row = lambda: next(f for f in sync() if f["period_end"] == "September 2026")
    f = row()
    assert (f["account"], f["jurisdiction"], f["tracked"], f["filed"]) == ("114152000000724058", "UK", False, False)
    fid = calc("calc.pdf")
    owner.post("/api/filings/decision", json={**ref, "decision": "issue", "file_id": fid, "comment": "x"}, headers=H)
    assert (row()["stage"], row()["waiting_on"]) == ("Issue raised by client", "Our team")
    fid = calc("calc2.pdf")
    owner.post("/api/filings/decision", json={**ref, "decision": "approved", "file_id": fid}, headers=H)
    f = row()
    assert f["tracked"] and not f["filed"] and len(f["approved_on"]) == 10 and not f["receipt_received"]
    staff.post(f"/api/admin/tenants/{tid}/returns", headers=H, json={"country": "GB", "period_from": "2026-08-01",
               "period_to": "2026-09-30", "filename": "UK.pdf", "content": _b64.b64encode(PDF).decode()})
    assert (row()["filed"], row()["stage"]) == (True, "Filed")
    # A period still running is never sent.
    running = [f for f in staff.get(f"/api/filings?tenant={tid}").json()["filings"] if f["status"] == "open"]
    assert running and len(sync()) == len(staff.get(f"/api/filings?tenant={tid}").json()["filings"]) - len(running)


def test_crm_differences_are_shown_and_never_applied():
    portal = Portal(crm_sync_key="secret")
    staff, crm = portal.staff(), portal.client()
    tid, *_ = _gb(staff)
    staff.put(f"/api/admin/tenants/{tid}", json={"crm_account": LINK}, headers=H)
    acc = "114152000000724058"
    crm.post("/api/crm/sync", headers=CRM, json={"services": [
        {"account": acc, "jurisdiction": "UK", "frequency": "Monthly", "registration_date": "2026-06-01"},
        {"account": acc, "jurisdiction": "New Zealand", "frequency": "Quarterly", "registration_date": None}]})
    detail = lambda: next(t for t in staff.get("/api/admin/tenants").json()["tenants"] if t["id"] == tid)
    d = detail()
    assert d["crm_differences"] == [
        "New Zealand: in the CRM, but no filing is set up in the portal.",
        "UK: filed monthly in the CRM, quarterly in the portal.",
        "UK: registered 01 Jun 2026 in the CRM, first period starts 01 Aug 2026 in the portal."]
    assert [c["registered_from"] for c in d["countries"]] == ["2026-08-01"]
    # An empty answer from the CRM does not wipe what we knew.
    crm.post("/api/crm/sync", headers=CRM, json={"services": []})
    assert len(detail()["crm_differences"]) == 3


def test_staff_preview_shows_exactly_what_the_client_gets(portal):
    staff = portal.staff()
    tid, ref, filing, calc = _gb(staff)
    owner = portal.client_login(staff, tid, "owner@acme.test")
    fid = calc("calc.pdf")
    staff.post("/api/filings/decision", json={**ref, "decision": "approved", "file_id": fid}, headers=H)
    preview = staff.get(f"/api/filings?tenant={tid}&as_client=true").json()
    assert preview == owner.get(f"/api/filings?tenant={tid}").json()
    assert not any(s["key"] in ("to_vendor", "instruct", "followup") for f in preview["filings"] for s in f["steps"])
    assert any(s["key"] == "to_vendor" for f in staff.get(f"/api/filings?tenant={tid}").json()["filings"] for s in f["steps"])
    # A client cannot use the switch the other way to see team steps.
    assert owner.get(f"/api/filings?tenant={tid}&as_client=false").json() == preview
