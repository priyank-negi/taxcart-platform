"""Taxcart client portal: sign-in, client setup for staff, and the sales and tax report."""
import base64
from html import escape
import hashlib
import hmac
import json
import logging
import re
from decimal import Decimal, InvalidOperation
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from fastapi import BackgroundTasks, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from psycopg.errors import UniqueViolation

from . import config, crm, db, engine, filings, mailer, orderreport, security

logger = logging.getLogger("portal")
COOKIE = "tc_session"
PUBLIC_DIR = Path(__file__).resolve().parent.parent / "public"
SHOP_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\.myshopify\.com$")
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_REPORT_DAYS = 400
EU27 = ("AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV",
        "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE")
FREQUENCIES = ("monthly", "two_monthly", "quarterly", "six_monthly", "annual")
MAX_RETURN_BYTES = 10 * 1024 * 1024
# File types a filed return may be uploaded as, recognised by their first bytes.
RETURN_TYPES = {".pdf": ("application/pdf", b"%PDF-"),
                ".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"PK\x03\x04"),
                ".xls": ("application/vnd.ms-excel", b"\xd0\xcf\x11\xe0"),
                ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"PK\x03\x04"),
                ".doc": ("application/msword", b"\xd0\xcf\x11\xe0"),
                ".msg": ("application/vnd.ms-outlook", b"\xd0\xcf\x11\xe0"),
                ".zip": ("application/zip", b"PK\x03\x04"),
                ".png": ("image/png", b"\x89PNG"),
                ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
                ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
                ".csv": ("text/csv", None),
                ".txt": ("text/plain", None),
                ".eml": ("message/rfc822", None)}
# Kinds of file, and whether the client sees each by default.
DOC_KINDS = {"return": True, "payment": True, "calculation": True, "report": True, "registration": True, "working": False, "correspondence": False, "other": False}
RESET_MINUTES = 30            # how long an emailed reset link works
INVITE_DAYS = 7               # how long a "set your password" link for a new login works
RESET_PER_EMAIL_HOUR = 3      # reset emails one address can be sent per hour
RESET_PER_IP_HOUR = 20        # reset requests one network can make per hour
FORGOT_MESSAGE = ("If that email has a Taxcart login, we have sent it a link to choose a new password. "
                  "The link works for 30 minutes. Check your spam folder if it does not arrive.")

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def create_app(settings=None, fetch_summary=engine.fetch_summary, fetch_orders=engine.fetch_orders):
    settings = settings or config.load()
    db.migrate(settings.database_url)
    _bootstrap_admin(settings)
    _staff_reset(settings)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def connect():
        return db.connect(settings.database_url)

    def audit(conn, actor, action, **detail):
        conn.execute("INSERT INTO audit_log (actor_user_id, action, detail) VALUES (%s, %s, %s)",
                     (actor, action, json.dumps(detail)))

    # ------------------------------------------------------------ plumbing
    @app.exception_handler(ApiError)
    async def api_error(_request, exc):
        return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _exc):
        return JSONResponse({"error": {"code": "bad_request", "message": "Some of the details sent were not valid."}}, status_code=400)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        is_api = request.url.path.startswith("/api/")
        if is_api and request.method not in ("GET", "HEAD", "OPTIONS"):
            # Changes must come from our own pages: a custom header a foreign form
            # cannot send, and an Origin that matches when the browser supplies one.
            origin = request.headers.get("origin")
            if request.headers.get("x-requested-with") != "taxcart" or (origin and origin.rstrip("/") not in settings.origins):
                return JSONResponse({"error": {"code": "forbidden", "message": "Request not allowed."}}, status_code=403)
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("unhandled error on %s", request.url.path)
            response = JSONResponse({"error": {"code": "server_error", "message": "Something went wrong. Please try again."}}, status_code=500)
        for key, value in SECURITY_HEADERS.items():
            response.headers[key] = value
        # API answers are never stored. Pages and scripts may be kept by the browser but must be
        # checked against the server each time, so a new release shows up on the next visit.
        response.headers["Cache-Control"] = "no-store" if is_api else "no-cache"
        return response

    def client_ip(request):
        forwarded = request.headers.get("x-forwarded-for", "")
        return forwarded.split(",")[0].strip() or (request.client.host if request.client else "")

    async def body(request):
        try:
            data = await request.json()
        except Exception:
            data = None
        if not isinstance(data, dict):
            raise ApiError(400, "bad_request", "The request could not be read.")
        return data

    def set_cookie(response, token):
        response.set_cookie(COOKIE, token, max_age=settings.session_days * 86400, httponly=True,
                            secure=settings.cookie_secure, samesite="lax", path="/")

    # ------------------------------------------------------------ who is asking
    def current_user(request: Request, allow_pending_password=False):
        token = request.cookies.get(COOKIE)
        if not token:
            raise ApiError(401, "signed_out", "Please sign in.")
        with connect() as conn:
            user = conn.execute(
                """SELECT u.id, u.email, u.is_staff, u.must_change_password
                   FROM sessions s JOIN users u ON u.id = s.user_id
                   WHERE s.token_hash = %s AND s.expires_at > now() AND NOT u.disabled""",
                (security.token_hash(token),)).fetchone()
        if not user:
            raise ApiError(401, "signed_out", "Your session has ended. Please sign in again.")
        if user["must_change_password"] and not allow_pending_password:
            raise ApiError(403, "password_change_required", "Choose a new password to continue.")
        return user

    def user_or_pending(request: Request):
        return current_user(request, allow_pending_password=True)

    def staff_user(request: Request):
        user = current_user(request)
        if not user["is_staff"]:
            raise ApiError(403, "forbidden", "You do not have access to that.")
        return user

    def tenant_for(conn, user, tenant_id):
        """The tenant row if this person may see it. Same answer for 'missing' and 'not yours'."""
        row = None
        if UUID_RE.fullmatch(str(tenant_id)):
            row = conn.execute(
                """SELECT t.id, t.name, t.eu_scheme FROM tenants t
                   WHERE t.id = %(t)s AND (%(staff)s OR EXISTS (
                     SELECT 1 FROM tenant_members m WHERE m.tenant_id = t.id AND m.user_id = %(u)s))""",
                {"t": tenant_id, "u": user["id"], "staff": user["is_staff"]}).fetchone()
        if not row:
            raise ApiError(404, "not_found", "We could not find that company.")
        return row

    # ------------------------------------------------------------ sign-in
    @app.post("/api/auth/login")
    async def login(request: Request):
        data = await body(request)
        email = str(data.get("email", "")).strip().lower()
        password = data.get("password")
        if not email or not isinstance(password, str) or not password:
            raise ApiError(400, "bad_request", "Enter your email and password.")
        ip = client_ip(request)
        with connect() as conn:
            if security.is_throttled(conn, email, ip):
                raise ApiError(429, "too_many_attempts", "Too many attempts. Please wait a few minutes and try again.")
            user = conn.execute("SELECT id, password_hash, disabled, must_change_password FROM users WHERE email = %s",
                                (email,)).fetchone()
            if user:
                ok = security.verify_password(password[:security.MAX_PASSWORD], user["password_hash"]) and not user["disabled"]
            else:
                security.burn_time(password[:security.MAX_PASSWORD])
                ok = False
            security.record_attempt(conn, email, ip, ok)
            if not ok:
                audit(conn, None, "login.failed", email_key=security.email_key(email))
                conn.commit()
                # One message for every failure, so it never reveals which addresses have accounts.
                raise ApiError(401, "invalid_login", "Email or password is incorrect.")
            token = security.new_session_token()
            conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
                         (security.token_hash(token), user["id"],
                          datetime.now(timezone.utc) + timedelta(days=settings.session_days)))
            conn.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (user["id"],))
            conn.execute("DELETE FROM sessions WHERE expires_at < now()")
            audit(conn, user["id"], "login.ok")
        response = JSONResponse({"ok": True, "must_change_password": user["must_change_password"]})
        set_cookie(response, token)
        return response

    @app.post("/api/auth/logout")
    async def logout(request: Request):
        token = request.cookies.get(COOKIE)
        if token:
            with connect() as conn:
                conn.execute("DELETE FROM sessions WHERE token_hash = %s", (security.token_hash(token),))
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, path="/")
        return response

    @app.post("/api/auth/change-password")
    async def change_password(request: Request, user=Depends(user_or_pending)):
        data = await body(request)
        current, new = data.get("current_password"), data.get("new_password")
        problem = security.password_problem(new, user["email"])
        if problem:
            raise ApiError(400, "weak_password", problem)
        with connect() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id = %s", (user["id"],)).fetchone()
            if not isinstance(current, str) or not security.verify_password(current, row["password_hash"]):
                raise ApiError(400, "wrong_password", "Your current password is incorrect.")
            if current == new:
                raise ApiError(400, "weak_password", "Choose a password you have not used here before.")
            conn.execute("UPDATE users SET password_hash = %s, must_change_password = false WHERE id = %s",
                         (security.hash_password(new), user["id"]))
            # Every other device is signed out; this one gets a fresh session.
            conn.execute("DELETE FROM sessions WHERE user_id = %s", (user["id"],))
            token = security.new_session_token()
            conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
                         (security.token_hash(token), user["id"],
                          datetime.now(timezone.utc) + timedelta(days=settings.session_days)))
            audit(conn, user["id"], "password.changed")
        response = JSONResponse({"ok": True})
        set_cookie(response, token)
        return response

    # ------------------------------------------------------------ forgot password
    def reset_email(link):
        text = ("Hi,\n\nSomeone asked to reset the password for your Taxcart login. If that was you, "
                f"open this link to choose a new password:\n\n{link}\n\n"
                f"The link works for {RESET_MINUTES} minutes and can be used once.\n\n"
                "If you did not ask for this, you can ignore this email. Your password stays the same.\n\n"
                "The Taxcart team")
        html = ("<p>Hi,</p><p>Someone asked to reset the password for your Taxcart login. "
                "If that was you, use the button below to choose a new password.</p>"
                f'<p><a href="{link}" style="display:inline-block;background:#111;color:#fff;padding:10px 18px;'
                'border-radius:6px;text-decoration:none">Choose a new password</a></p>'
                f"<p>The link works for {RESET_MINUTES} minutes and can be used once.</p>"
                "<p>If you did not ask for this, you can ignore this email. Your password stays the same.</p>"
                "<p>The Taxcart team</p>")
        return text, html

    def invite_email(link, email, company, reset=False):
        where = f" for {company}" if company else ""
        if reset:
            opening = f"We have reset the password for your Taxcart login{where}. Use the link below to choose a new one."
            subject = "Choose a new Taxcart password"
        else:
            opening = f"You now have a login to the Taxcart portal{where}. Use the link below to choose your password and sign in."
            subject = "Your Taxcart login"
        days = f"{INVITE_DAYS} days"
        text = (f"Hi,\n\n{opening}\n\n{link}\n\nYou sign in with this email address: {email}\n\n"
                f"The link works for {days} and can be used once. After that, use \"Forgot your password?\" "
                "on the sign-in page to get a new one.\n\nThe Taxcart team")
        html = (f"<p>Hi,</p><p>{escape(opening)}</p>"
                f'<p><a href="{link}" style="display:inline-block;background:#111;color:#fff;padding:10px 18px;'
                'border-radius:6px;text-decoration:none">Choose your password</a></p>'
                f"<p>You sign in with this email address: <strong>{escape(email)}</strong></p>"
                f"<p>The link works for {days} and can be used once. After that, use \"Forgot your password?\" "
                "on the sign-in page to get a new one.</p><p>The Taxcart team</p>")
        return subject, text, html

    def send_invite(conn, request, background, user_id, email, company=None, reset=False):
        """Email a one-time link to choose a password. False when email is not set up, so the caller
        falls back to showing a temporary password."""
        if not settings.resend_api_key:
            return False
        origin = (request.headers.get("origin") or "").rstrip("/")
        base = origin if origin in settings.origins else settings.origins[0]
        token = security.new_session_token()
        conn.execute("DELETE FROM password_resets WHERE user_id = %s AND used_at IS NULL", (user_id,))
        conn.execute("INSERT INTO password_resets (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
                     (security.token_hash(token), user_id, datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS)))
        subject, text, html = invite_email(f"{base}/#reset={token}", email, company, reset)
        background.add_task(mailer.send, settings, email, subject, text, html)
        return True

    @app.post("/api/auth/forgot")
    async def forgot_password(request: Request, background: BackgroundTasks):
        data = await body(request)
        email = str(data.get("email", "")).strip().lower()
        if not EMAIL_RE.match(email) or len(email) > 254:
            raise ApiError(400, "bad_request", "Enter the email address you sign in with.")
        ip = client_ip(request)
        key = security.email_key(email)
        origin = (request.headers.get("origin") or "").rstrip("/")
        base = origin if origin in settings.origins else settings.origins[0]
        with connect() as conn:
            counts = conn.execute(
                """SELECT count(*) FILTER (WHERE email_key = %(k)s) AS by_email,
                          count(*) FILTER (WHERE ip = %(ip)s) AS by_ip
                   FROM reset_requests WHERE at > now() - interval '1 hour' AND (email_key = %(k)s OR ip = %(ip)s)""",
                {"k": key, "ip": ip}).fetchone()
            if counts["by_ip"] >= RESET_PER_IP_HOUR:
                raise ApiError(429, "too_many_attempts", "Too many requests. Please wait a while and try again.")
            conn.execute("INSERT INTO reset_requests (email_key, ip) VALUES (%s, %s)", (key, ip))
            conn.execute("DELETE FROM reset_requests WHERE at < now() - interval '1 day'")
            user = conn.execute("SELECT id, disabled FROM users WHERE email = %s", (email,)).fetchone()
            link = None
            # The same answer is given whether or not the address has a login.
            if user and not user["disabled"] and counts["by_email"] < RESET_PER_EMAIL_HOUR:
                token = security.new_session_token()
                conn.execute("DELETE FROM password_resets WHERE user_id = %s AND used_at IS NULL", (user["id"],))
                conn.execute("INSERT INTO password_resets (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
                             (security.token_hash(token), user["id"],
                              datetime.now(timezone.utc) + timedelta(minutes=RESET_MINUTES)))
                audit(conn, user["id"], "password.reset_requested")
                link = f"{base}/#reset={token}"
        if link:
            text, html = reset_email(link)
            # Sent after the answer goes out, so the timing does not reveal which addresses have logins.
            background.add_task(mailer.send, settings, email, "Reset your Taxcart password", text, html)
        return {"ok": True, "message": FORGOT_MESSAGE}

    @app.post("/api/auth/reset")
    async def reset_password(request: Request):
        data = await body(request)
        token, new = data.get("token"), data.get("new_password")
        if not isinstance(token, str) or not token or len(token) > 200:
            raise ApiError(400, "invalid_link", "This reset link is not valid. Ask for a new one.")
        with connect() as conn:
            row = conn.execute(
                """SELECT r.user_id, u.email, u.disabled FROM password_resets r JOIN users u ON u.id = r.user_id
                   WHERE r.token_hash = %s AND r.used_at IS NULL AND r.expires_at > now()""",
                (security.token_hash(token),)).fetchone()
            if not row or row["disabled"]:
                raise ApiError(400, "invalid_link", "This reset link has expired or was already used. Ask for a new one.")
            problem = security.password_problem(new, row["email"])
            if problem:
                raise ApiError(400, "weak_password", problem)
            uid = row["user_id"]
            conn.execute("UPDATE users SET password_hash = %s, must_change_password = false WHERE id = %s",
                         (security.hash_password(new), uid))
            conn.execute("UPDATE password_resets SET used_at = now() WHERE token_hash = %s", (security.token_hash(token),))
            conn.execute("DELETE FROM password_resets WHERE user_id = %s AND used_at IS NULL", (uid,))
            # Every device is signed out and the lockout is cleared; this browser gets a fresh session.
            conn.execute("DELETE FROM sessions WHERE user_id = %s", (uid,))
            conn.execute("DELETE FROM login_attempts WHERE email_key = %s", (security.email_key(row["email"]),))
            session_token = security.new_session_token()
            conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
                         (security.token_hash(session_token), uid,
                          datetime.now(timezone.utc) + timedelta(days=settings.session_days)))
            conn.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (uid,))
            audit(conn, uid, "password.reset_by_email")
        response = JSONResponse({"ok": True})
        set_cookie(response, session_token)
        return response

    @app.get("/api/session")
    def session(user=Depends(user_or_pending)):
        tenants = []
        if not user["must_change_password"]:
            with connect() as conn:
                tenants = conn.execute(
                    """SELECT t.id::text AS id, t.name,
                              EXISTS (SELECT 1 FROM tenant_sources s WHERE s.tenant_id = t.id) AS has_data_source,
                              (SELECT count(*) FROM tenant_countries c WHERE c.tenant_id = t.id) AS countries
                       FROM tenants t
                       WHERE %(staff)s OR EXISTS (
                         SELECT 1 FROM tenant_members m WHERE m.tenant_id = t.id AND m.user_id = %(u)s)
                       ORDER BY lower(t.name)""",
                    {"u": user["id"], "staff": user["is_staff"]}).fetchall()
        return {"user": {"email": user["email"], "is_staff": user["is_staff"],
                         "must_change_password": user["must_change_password"]},
                "tenants": tenants}

    # ------------------------------------------------------------ report
    @app.get("/api/reports/sales-tax")
    def sales_tax(tenant: str, date_from: date, date_to: date, user=Depends(current_user)):
        if date_to < date_from:
            raise ApiError(400, "bad_request", "The end date is before the start date.")
        if (date_to - date_from).days > MAX_REPORT_DAYS:
            raise ApiError(400, "bad_request", "Choose a period of 13 months or less.")
        with connect() as conn:
            row = tenant_for(conn, user, tenant)
            source = conn.execute("SELECT ref FROM tenant_sources WHERE tenant_id = %s AND kind = 'shopify'",
                                  (row["id"],)).fetchone()
            configured = conn.execute(
                "SELECT country, split_by_region, filing_currency, vat_included_rate::text AS vat_included_rate, filing_frequency, registered_regions, registered_from "
                "FROM tenant_countries WHERE tenant_id = %s ORDER BY (country <> 'US'), country", (row["id"],)).fetchall()
        base = {"tenant": {"id": str(row["id"]), "name": row["name"], "eu_scheme": row["eu_scheme"]}}
        if not source or not configured:
            # Not an error: the page explains that setup is not finished.
            return {**base, "status": "not_set_up",
                    "missing": [m for m, absent in (("data_source", not source), ("countries", not configured)) if absent]}
        try:
            summary = fetch_summary(settings, source["ref"], date_from, date_to,
                                    [c["country"] for c in configured],
                                    [c["country"] for c in configured if c["split_by_region"]],
                                    {c["country"]: c["filing_currency"] for c in configured if c["filing_currency"]},
                                    {c["country"]: c["vat_included_rate"] for c in configured if c["vat_included_rate"]})
        except engine.EngineError as e:
            raise ApiError(e.status, "report_unavailable", str(e))
        shaped = engine.shape(summary, configured, user["is_staff"])
        if "review" in shaped:
            shaped["review"]["shop"] = source["ref"]   # for links to each order in Shopify admin
        return {**base, "status": "ready", **shaped}

    @app.get("/api/reports/orders")
    def report_orders(tenant: str, date_from: date, date_to: date, user=Depends(staff_user)):
        if date_to < date_from or (date_to - date_from).days > MAX_REPORT_DAYS:
            raise ApiError(400, "bad_request", "Choose a period of 13 months or less.")
        with connect() as conn:
            row = tenant_for(conn, user, tenant)
            source = conn.execute("SELECT ref FROM tenant_sources WHERE tenant_id = %s AND kind = 'shopify'", (row["id"],)).fetchone()
            countries = [r["country"] for r in conn.execute("SELECT country FROM tenant_countries WHERE tenant_id = %s ORDER BY country", (row["id"],))]
        if not source or not countries:
            raise ApiError(400, "not_set_up", "Connect the store and choose countries first.")
        try:
            data = fetch_orders(settings, source["ref"], date_from, date_to, countries)
        except engine.EngineError as e:
            raise ApiError(e.status, "report_unavailable", str(e))
        return {"shop": source["ref"], "truncated": data.get("truncated", False), "orders": data["orders"]}

    # ------------------------------------------------------------ filing calendar
    def filing_schedule(conn, tenant_id, scheme, client):
        countries = conn.execute(
            "SELECT country, filing_currency, filing_frequency, registered_from FROM tenant_countries WHERE tenant_id = %s",
            (tenant_id,)).fetchall()
        def named(email, by_staff):
            # Clients see their own people by name and ours as the team.
            return None if not email else "our team" if by_staff and client else email
        done = {(r["code"], r["period_from"], r["step"]): (r["done_at"], named(r["email"], r["is_staff"])) for r in conn.execute(
            "SELECT f.code, f.period_from, f.step, f.done_at, u.email, u.is_staff FROM filing_steps f "
            "LEFT JOIN users u ON u.id = f.done_by WHERE f.tenant_id = %s", (tenant_id,))}
        docs, latest = set(), {}
        for r in conn.execute(
                "SELECT id::text AS id, country, period_from, kind, filename, uploaded_at, visible_to_client FROM tenant_returns "
                "WHERE tenant_id = %s AND period_from IS NOT NULL AND kind IN ('return', 'payment', 'calculation', 'report') "
                "AND (%s OR visible_to_client) ORDER BY uploaded_at", (tenant_id, not client)):
            shared = r["kind"] not in ("calculation", "report")
            if shared or r["visible_to_client"]:       # a calculation or report counts once the client can see it
                docs.add((r["country"], r["period_from"], r["kind"]))
                latest[(r["country"], r["period_from"], r["kind"])] = {"id": r["id"], "filename": r["filename"], "uploaded_at": r["uploaded_at"].isoformat()}
        history, decisions = {}, {}
        for r in conn.execute("SELECT code, period_from, file_id::text AS file_id, filename, decision, comment, by_email, by_staff, at "
                              "FROM filing_decisions WHERE tenant_id = %s ORDER BY id", (tenant_id,)):
            key = (r["code"], r["period_from"])
            entry = {"decision": r["decision"], "comment": r["comment"], "filename": r["filename"], "by": named(r["by_email"], r["by_staff"]),
                     "recorded_by_team": r["by_staff"], "at": r["at"]}
            history.setdefault(key, []).append(entry)
            if latest.get((*key, "calculation"), {}).get("id") == r["file_id"]:
                decisions[key] = entry
        out = filings.schedule(countries, scheme, done, docs, today=datetime.now(timezone.utc).date(), client=client, decisions=decisions)
        for f in out:
            key = (f["code"], date.fromisoformat(f["period_from"]))
            f["calculation"], f["report"] = latest.get((*key, "calculation")), latest.get((*key, "report"))
            f["decision"] = decisions.get(key) and decisions[key]["decision"]
            f["history"] = [{**h, "at": h["at"].isoformat()} for h in history.get(key, [])]
        return out

    @app.get("/api/filings")
    def list_filings(tenant: str, as_client: bool = False, user=Depends(current_user)):
        # as_client: staff previewing the client's screen get exactly what the client would.
        with connect() as conn:
            row = tenant_for(conn, user, tenant)
            return {"tenant": {"id": str(row["id"]), "name": row["name"], "eu_scheme": row["eu_scheme"]},
                    "filings": filing_schedule(conn, row["id"], row["eu_scheme"], as_client or not user["is_staff"])}

    @app.post("/api/filings/step")
    async def mark_filing_step(request: Request, user=Depends(current_user)):
        data = await body(request)
        step = str(data.get("step", ""))
        code = str(data.get("code", "")).upper()
        if step not in filings.STEP_KEYS or not re.fullmatch(r"[A-Z]{2}", code):
            raise ApiError(400, "bad_request", "That step is not one we know.")
        if not user["is_staff"] and step not in filings.CLIENT_STEPS:
            raise ApiError(403, "forbidden", "Our team marks that step.")
        if step == "calc_approved":
            raise ApiError(400, "bad_request", "Approve the calculation itself, so the approval is kept with the file.")
        if not user["is_staff"] and (step == "funds" or not data.get("done", True)):
            raise ApiError(403, "forbidden", "Upload the payment receipt instead." if step == "funds" else "Please ask our team to change that.")
        try:
            period_from = date.fromisoformat(str(data.get("period_from", "")))
        except ValueError:
            raise ApiError(400, "bad_request", "Which period is this for?")
        with connect() as conn:
            row, f = filing_from(conn, user, data)
            if data.get("done", True) and any(x["key"] == step and x["needs_file"] for x in f["steps"]):
                raise ApiError(400, "bad_request", "Upload the calculation on the Returns page. That ticks this step.")
            if data.get("done", True):
                conn.execute("INSERT INTO filing_steps (tenant_id, code, period_from, step, done_by) VALUES (%s, %s, %s, %s, %s) "
                             "ON CONFLICT (tenant_id, code, period_from, step) DO NOTHING",
                             (row["id"], code, period_from, step, user["id"]))
            else:
                conn.execute("DELETE FROM filing_steps WHERE tenant_id = %s AND code = %s AND period_from = %s AND step = %s",
                             (row["id"], code, period_from, step))
            audit(conn, user["id"], "filing.step_done" if data.get("done", True) else "filing.step_undone",
                  tenant=str(row["id"]), code=code, period_from=period_from.isoformat(), step=step)
            return {"filings": filing_schedule(conn, row["id"], row["eu_scheme"], not user["is_staff"])}

    # ------------------------------------------------------------ order report, approval, receipt
    def filing_from(conn, user, data):
        """The client and the filing a request is about, checked against the client's own calendar."""
        row = tenant_for(conn, user, str(data.get("tenant", "")))
        key = (str(data.get("code", "")).upper(), str(data.get("period_from", "")))
        for f in filing_schedule(conn, row["id"], row["eu_scheme"], not user["is_staff"]):
            if (f["code"], f["period_from"]) == key:
                return row, f
        raise ApiError(404, "not_found", "We could not find that filing.")

    def filings_reply(conn, user, row, **extra):
        return {"filings": filing_schedule(conn, row["id"], row["eu_scheme"], not user["is_staff"]), **extra}

    def filing_title(row, f):
        return f"{row['name']} {f['name']}, {f['period_from']} to {f['period_to']}"

    def tell_team(background, subject, text):
        if settings.team_email:
            background.add_task(mailer.send, settings, settings.team_email, subject, text,
                                "".join(f"<p>{escape(line)}</p>" for line in text.split("\n") if line))

    def read_file(data):
        """Name, type and bytes of an uploaded file, refused unless it is a kind we accept."""
        filename = clean_filename(str(data.get("filename", "")))
        ext = Path(filename).suffix.lower()
        if not filename or len(filename) > 200 or ext not in RETURN_TYPES:
            raise ApiError(400, "bad_request", "That file type is not accepted. Use PDF, Excel, Word, CSV, an image, an email or a zip file.")
        try:
            content = base64.b64decode(str(data.get("content", "")), validate=True)
        except ValueError:
            raise ApiError(400, "bad_request", "The file could not be read.")
        if not content:
            raise ApiError(400, "bad_request", "The file is empty.")
        if len(content) > MAX_RETURN_BYTES:
            raise ApiError(400, "bad_request", "The file is larger than 10 MB.")
        content_type, magic = RETURN_TYPES[ext]
        if magic and not content.startswith(magic):
            raise ApiError(400, "bad_request", f"That file does not look like a {ext[1:].upper()} file.")
        return filename, content_type, content

    def store_file(conn, user, tenant_id, f, kind, filename, content_type, content):
        new_id = conn.execute(
            """INSERT INTO tenant_returns (tenant_id, kind, visible_to_client, country, period_from, period_to, label,
                                           filename, content_type, size, data, uploaded_by)
               VALUES (%s, %s, true, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id::text AS id""",
            (tenant_id, kind, f["code"], f["period_from"], f["period_to"], filename[:120], filename, content_type,
             len(content), content, user["id"])).fetchone()["id"]
        audit(conn, user["id"], "return.uploaded", tenant=str(tenant_id), return_id=new_id, kind=kind, country=f["code"],
              visible=True, period_from=f["period_from"], period_to=f["period_to"])
        return new_id

    @app.post("/api/admin/filings/report")
    async def share_order_report(request: Request, user=Depends(staff_user)):
        """Freeze the period's orders and refunds into a file and share it, so what the client checked stays as it was."""
        data = await body(request)
        with connect() as conn:
            row, f = filing_from(conn, user, data)
            if f["status"] == "open":
                raise ApiError(400, "bad_request", "The period is still running. Share the report once it has ended.")
            if f["status"] == "filed":
                raise ApiError(409, "filed", "This return is already filed.")
            source = conn.execute("SELECT ref FROM tenant_sources WHERE tenant_id = %s AND kind = 'shopify'", (row["id"],)).fetchone()
            countries = conn.execute("SELECT country, vat_included_rate FROM tenant_countries WHERE tenant_id = %s", (row["id"],)).fetchall()
        if not source:
            raise ApiError(400, "not_set_up", "This client's Shopify store is not connected. Upload their sales report as a file instead.")
        wanted = [c for c in countries if c["country"] == f["code"] or (f["code"] == "EU" and c["country"] in EU27)]
        try:
            found = fetch_orders(settings, source["ref"], date.fromisoformat(f["period_from"]), date.fromisoformat(f["period_to"]),
                                 sorted(c["country"] for c in wanted))
        except engine.EngineError as e:
            raise ApiError(e.status, "report_unavailable", str(e))
        if found.get("truncated"):
            raise ApiError(400, "too_many", "There are more than 20,000 orders in this period, too many for one report.")
        if "refunds" not in found:
            raise ApiError(503, "report_unavailable", "The reporting service is still updating. Please try again in a few minutes.")
        content = orderreport.build(found, source["ref"], {c["country"]: c["vat_included_rate"] for c in wanted if c["vat_included_rate"]})
        with connect() as conn:
            name = clean_filename(f"{row['name']} - {f['name']} - Order report - {f['period_from'][:7]} to {f['period_to'][:7]}.csv")
            store_file(conn, user, row["id"], f, "report", name, "text/csv", content)
            return filings_reply(conn, user, row)

    @app.get("/api/filings/report")
    def view_order_report(tenant: str, code: str, period_from: str, user=Depends(current_user)):
        with connect() as conn:
            row, f = filing_from(conn, user, {"tenant": tenant, "code": code, "period_from": period_from})
            if not f["report"]:
                raise ApiError(404, "not_found", "No order report has been shared for this period yet.")
            data = conn.execute("SELECT data FROM tenant_returns WHERE id = %s", (f["report"]["id"],)).fetchone()["data"]
        try:
            found = orderreport.read(bytes(data))
        except ValueError:                             # a sales report our team uploaded in its own format
            raise ApiError(415, "download_only", "This report can only be downloaded.")
        return {"id": f["report"]["id"], "shared_at": f["report"]["uploaded_at"], **found}

    @app.post("/api/filings/decision")
    async def decide_calculation(request: Request, background: BackgroundTasks, user=Depends(current_user)):
        """Approve a calculation or report an issue with it. Kept for good, against the exact file."""
        data = await body(request)
        decision, comment = str(data.get("decision", "")), str(data.get("comment") or "").strip()[:2000]
        if decision not in ("approved", "issue"):
            raise ApiError(400, "bad_request", "Approve the calculation or tell us what looks wrong.")
        if decision == "issue" and not comment:
            raise ApiError(400, "bad_request", "Tell us what looks wrong, so our team can check it.")
        with connect() as conn:
            row, f = filing_from(conn, user, data)
            conn.execute("SELECT 1 FROM tenants WHERE id = %s FOR UPDATE", (row["id"],))
            row, f = filing_from(conn, user, data)
            calc = f["calculation"]
            if f["status"] == "filed":
                raise ApiError(409, "filed", "This return is already filed. Please contact our team about it.")
            if not calc:
                raise ApiError(409, "no_calculation", "No calculation has been shared for this period yet.")
            if str(data.get("file_id", "")) != calc["id"]:
                raise ApiError(409, "newer_file", "A newer calculation has been shared. Open that one first.")
            digest = conn.execute("SELECT encode(sha256(data), 'hex') AS h FROM tenant_returns WHERE id = %s", (calc["id"],)).fetchone()["h"]
            conn.execute(
                """INSERT INTO filing_decisions (tenant_id, code, period_from, file_id, filename, file_sha256, decision, comment, by_user, by_email, by_staff)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (row["id"], f["code"], f["period_from"], calc["id"], calc["filename"], digest, decision, comment or None,
                 user["id"], user["email"], user["is_staff"]))
            audit(conn, user["id"], f"filing.calculation_{decision}", tenant=str(row["id"]), code=f["code"],
                  period_from=f["period_from"], file_id=calc["id"])
            if not user["is_staff"]:
                what = "Calculation approved" if decision == "approved" else "Issue with a calculation"
                tell_team(background, f"{what}: {filing_title(row, f)}",
                          f"{what} by {user['email']}.\n{filing_title(row, f)}\nFile: {calc['filename']}" + (f"\nComment: {comment}" if comment else ""))
            return filings_reply(conn, user, row)

    @app.post("/api/filings/receipt")
    async def upload_receipt(request: Request, background: BackgroundTasks, user=Depends(current_user)):
        """The client's proof of payment. Our team still checks it before filing is instructed."""
        data = await body(request)
        filename, content_type, content = read_file(data)
        with connect() as conn:
            row, f = filing_from(conn, user, data)
            steps = {s["key"]: s for s in f["steps"]}
            if f["status"] == "filed" or "funds" not in steps:
                raise ApiError(409, "filed", "This return does not need a payment receipt now.")
            if not steps["calc_approved"]["done"]:
                raise ApiError(409, "not_approved", "Approve the calculation before sending the payment receipt.")
            if not user["is_staff"]:
                sent = conn.execute("SELECT count(*) AS n FROM tenant_returns WHERE tenant_id = %s AND uploaded_by = %s "
                                    "AND uploaded_at > now() - interval '1 day'", (row["id"], user["id"])).fetchone()["n"]
                if sent >= 30:
                    raise ApiError(429, "too_many", "That is a lot of files for one day. Please contact our team.")
            store_file(conn, user, row["id"], f, "payment", filename, content_type, content)
            if not user["is_staff"]:
                tell_team(background, f"Payment receipt uploaded: {filing_title(row, f)}",
                          f"{user['email']} uploaded a payment receipt.\n{filing_title(row, f)}\nFile: {filename}\nPlease check it before filing is instructed.")
            return filings_reply(conn, user, row)

    @app.post("/api/admin/filings/notify")
    async def notify_client(request: Request, background: BackgroundTasks, user=Depends(staff_user)):
        """Email the client's logins that something is waiting for them. Only ever sent when staff ask for it."""
        data = await body(request)
        what = str(data.get("what", ""))
        if what not in ("report", "calculation"):
            raise ApiError(400, "bad_request", "Choose what to tell the client about.")
        if not settings.resend_api_key:
            raise ApiError(400, "no_email", "Email is not set up on this portal.")
        with connect() as conn:
            row, f = filing_from(conn, user, data)
            if not f[what] or f["status"] == "filed":
                raise ApiError(409, "nothing_shared", "There is nothing waiting for the client on this filing.")
            people = [r["email"] for r in conn.execute(
                "SELECT u.email FROM tenant_members m JOIN users u ON u.id = m.user_id "
                "WHERE m.tenant_id = %s AND NOT u.disabled AND NOT u.is_staff ORDER BY u.email", (row["id"],))]
            if not people:
                raise ApiError(400, "no_logins", "This client has no logins to email yet.")
            origin = (request.headers.get("origin") or "").rstrip("/")
            link = origin if origin in settings.origins else settings.origins[0]
            period = f"{f['name']}, {date.fromisoformat(f['period_from']):%d %b %Y} to {date.fromisoformat(f['period_to']):%d %b %Y}"
            if what == "report":
                subject, line = f"Your order report is ready: {f['name']}", "The order report is ready for you to check against Shopify."
            else:
                subject, line = f"Your calculation is ready to approve: {f['name']}", "The tax calculation is ready. Please download it, then approve it or tell us what looks wrong."
            text = f"Hi,\n\n{line}\n\nReturn: {period}\n\nSign in and open Filings: {link}\n\nThe Taxcart team"
            html = (f"<p>Hi,</p><p>{escape(line)}</p><p>Return: <strong>{escape(period)}</strong></p>"
                    f'<p><a href="{link}">Sign in and open Filings</a></p><p>The Taxcart team</p>')
            for email in people:
                background.add_task(mailer.send, settings, email, subject, text, html)
            audit(conn, user["id"], "filing.client_emailed", tenant=str(row["id"]), code=f["code"], period_from=f["period_from"], what=what, to=len(people))
            return filings_reply(conn, user, row, emailed=people)

    # ------------------------------------------------------------ the CRM
    @app.post("/api/crm/sync")
    async def crm_sync(request: Request):
        """Called by the CRM with its services; answers with where each linked client's filings are up to."""
        key = request.headers.get("x-crm-key", "")
        if not settings.crm_sync_key or not hmac.compare_digest(key.encode(), settings.crm_sync_key.encode()):
            raise ApiError(404, "not_found", "Not found.")
        data = await body(request)
        with connect() as conn:
            if "services" in data:
                services = crm.clean_services(data["services"])
                if services:                           # an empty list is more likely a fault than no clients at all
                    conn.execute("DELETE FROM crm_services")
                    for x in services[:5000]:
                        conn.execute("INSERT INTO crm_services (account_id, jurisdiction, frequency, registration_date) VALUES (%s, %s, %s, %s)",
                                     (x["account"], x["jurisdiction"], x["frequency"], x["registration_date"]))
            out = []
            for t in conn.execute("SELECT id, eu_scheme, crm_account_id FROM tenants WHERE crm_account_id IS NOT NULL ORDER BY name").fetchall():
                out += crm.export(t["crm_account_id"], filing_schedule(conn, t["id"], t["eu_scheme"], False))
            audit(conn, None, "crm.synced", filings=len(out))
        return {"filings": out}

    @app.get("/api/admin/filings/due")
    def filings_due(user=Depends(staff_user)):
        """Every client's returns that are waiting on something, or due this month, for the team."""
        today = datetime.now(timezone.utc).date()
        month = today.strftime("%Y-%m")
        out = []
        with connect() as conn:
            for t in conn.execute("SELECT id, name, eu_scheme FROM tenants ORDER BY lower(name)").fetchall():
                for f in filing_schedule(conn, t["id"], t["eu_scheme"], False):
                    waiting = f["status"] in ("due", "overdue") or (f["status"] == "filed" and f["next"])
                    if waiting or (f["deadline"][:7] == month and f["status"] != "filed"):
                        out.append({"tenant": {"id": str(t["id"]), "name": t["name"], "eu_scheme": t["eu_scheme"]}, **f})
        out.sort(key=lambda f: f["deadline"])
        return {"today": today.isoformat(), "filings": out}


    # ------------------------------------------------------------ filed returns and other documents
    def clean_filename(raw):
        """The file's own name, without folders, and with a doubled extension (x.pdf.pdf) made single."""
        name = Path(raw.replace("\\", "/")).name.strip()
        return re.sub(r"(\.[A-Za-z0-9]{2,4})\1+$", r"\1", name, flags=re.I)

    def return_rows(conn, tenant_id, staff):
        # Clients see only what has been shared with them; staff see internal files as well.
        return conn.execute(
            """SELECT id::text AS id, kind, visible_to_client, country, period_from, period_to, label, filename,
                      content_type, size, uploaded_at
               FROM tenant_returns WHERE tenant_id = %s AND (%s OR visible_to_client)
               ORDER BY period_to DESC NULLS LAST, country, uploaded_at DESC""",
            (tenant_id, bool(staff))).fetchall()

    @app.get("/api/returns")
    def list_returns(tenant: str, user=Depends(current_user)):
        with connect() as conn:
            row = tenant_for(conn, user, tenant)
            schedule = conn.execute(
                "SELECT country, filing_currency, filing_frequency FROM tenant_countries "
                "WHERE tenant_id = %s ORDER BY (country <> 'US'), country", (row["id"],)).fetchall()
            return {"tenant": {"id": str(row["id"]), "name": row["name"], "eu_scheme": row["eu_scheme"]},
                    "schedule": schedule, "returns": return_rows(conn, row["id"], user["is_staff"])}

    @app.get("/api/returns/{return_id}/download")
    def download_return(return_id: str, user=Depends(current_user)):
        if not UUID_RE.fullmatch(return_id):
            raise ApiError(404, "not_found", "We could not find that file.")
        with connect() as conn:
            row = conn.execute(
                """SELECT r.filename, r.content_type, r.data, r.tenant_id FROM tenant_returns r
                   WHERE r.id = %(r)s AND (%(staff)s OR (r.visible_to_client AND EXISTS (
                     SELECT 1 FROM tenant_members m WHERE m.tenant_id = r.tenant_id AND m.user_id = %(u)s)))""",
                {"r": return_id, "u": user["id"], "staff": user["is_staff"]}).fetchone()
            if not row:
                raise ApiError(404, "not_found", "We could not find that file.")
            audit(conn, user["id"], "return.downloaded", tenant=str(row["tenant_id"]), return_id=return_id)
        # Always a download, never shown inline. A plain name for old browsers, the real one encoded for the rest.
        ascii_name = re.sub(r"[^A-Za-z0-9._ -]", "_", row["filename"]) or "file"
        disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(row['filename'])}"
        return Response(bytes(row["data"]), media_type=row["content_type"], headers={"Content-Disposition": disposition})

    @app.post("/api/admin/tenants/{tenant_id}/returns")
    async def upload_return(tenant_id: str, request: Request, user=Depends(staff_user)):
        tenant_id = valid_uuid(tenant_id)
        data = await body(request)
        kind = str(data.get("kind") or "return").strip().lower()
        if kind not in DOC_KINDS:
            raise ApiError(400, "bad_request", "Choose what kind of file this is.")
        visible = bool(data.get("visible_to_client", DOC_KINDS[kind]))
        country = str(data.get("country") or "").strip().upper() or None
        if country and not re.fullmatch(r"[A-Z]{2}", country):
            raise ApiError(400, "bad_request", "Choose the country the file is for.")
        period_from = period_to = None
        if data.get("period_from") or data.get("period_to"):
            try:
                period_from = date.fromisoformat(str(data.get("period_from", "")))
                period_to = date.fromisoformat(str(data.get("period_to", "")))
            except ValueError:
                raise ApiError(400, "bad_request", "Enter the first and last day of the period.")
            if period_to < period_from or (period_to - period_from).days > 400:
                raise ApiError(400, "bad_request", "The period must end after it starts and be a year or less.")
        if kind == "return" and not (country and period_from):
            raise ApiError(400, "bad_request", "A filed return needs its country and period.")
        filename, content_type, content = read_file(data)
        label = str(data.get("label") or "").strip()[:120] or filename
        with connect() as conn:
            tenant_detail(conn, tenant_id)
            if country:
                # EU stands for the IOSS / OSS return, which covers the client's EU member states.
                ok = conn.execute(
                    "SELECT 1 FROM tenant_countries WHERE tenant_id = %s AND (country = %s OR (%s = 'EU' AND country = ANY(%s))) LIMIT 1",
                    (tenant_id, country, country, list(EU27))).fetchone()
                if not ok:
                    raise ApiError(400, "bad_request", "That country is not in this client's report. Add it under Clients first.")
            new_id = conn.execute(
                """INSERT INTO tenant_returns (tenant_id, kind, visible_to_client, country, period_from, period_to, label,
                                               filename, content_type, size, data, uploaded_by)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id::text AS id""",
                (tenant_id, kind, visible, country, period_from, period_to, label, filename, content_type,
                 len(content), content, user["id"])).fetchone()["id"]
            audit(conn, user["id"], "return.uploaded", tenant=tenant_id, return_id=new_id, kind=kind, country=country,
                  visible=visible, period_from=period_from and period_from.isoformat(), period_to=period_to and period_to.isoformat())
            return {"id": new_id, "returns": return_rows(conn, tenant_id, True)}

    def keep_decided(conn, return_id):
        if conn.execute("SELECT 1 FROM filing_decisions WHERE file_id = %s LIMIT 1", (return_id,)).fetchone():
            raise ApiError(409, "decided", "The client has already responded to this calculation, so it is kept as a record. Upload a corrected version instead.")

    @app.put("/api/admin/returns/{return_id}")
    async def update_return(return_id: str, request: Request, user=Depends(staff_user)):
        """Share or unshare a file, or correct its type, country, period or name."""
        return_id = valid_uuid(return_id)
        data = await body(request)
        sets, args = [], []
        if "visible_to_client" in data:
            sets.append("visible_to_client = %s"); args.append(bool(data["visible_to_client"]))
        if "kind" in data:
            if data["kind"] not in DOC_KINDS:
                raise ApiError(400, "bad_request", "Choose what kind of file this is.")
            sets.append("kind = %s"); args.append(data["kind"])
        if "country" in data:
            c = str(data["country"] or "").strip().upper() or None
            if c and not re.fullmatch(r"[A-Z]{2}", c):
                raise ApiError(400, "bad_request", "Choose the country the file is for.")
            sets.append("country = %s"); args.append(c)
        if "period_from" in data or "period_to" in data:
            try:
                pf = date.fromisoformat(str(data.get("period_from"))) if data.get("period_from") else None
                pt = date.fromisoformat(str(data.get("period_to"))) if data.get("period_to") else None
            except ValueError:
                raise ApiError(400, "bad_request", "Enter the first and last day of the period.")
            if (pf is None) != (pt is None) or (pf and pt < pf):
                raise ApiError(400, "bad_request", "The period must end after it starts.")
            sets += ["period_from = %s", "period_to = %s"]; args += [pf, pt]
        if "filename" in data:
            name = clean_filename(str(data["filename"]))
            if not name:
                raise ApiError(400, "bad_request", "Enter a file name.")
            sets.append("filename = %s"); args.append(name)
        if not sets:
            raise ApiError(400, "bad_request", "Nothing to change.")
        with connect() as conn:
            keep_decided(conn, return_id)
            row = conn.execute(f"UPDATE tenant_returns SET {', '.join(sets)} WHERE id = %s RETURNING tenant_id",
                               (*args, return_id)).fetchone()
            if not row:
                raise ApiError(404, "not_found", "We could not find that file.")
            audit(conn, user["id"], "return.updated", tenant=str(row["tenant_id"]), return_id=return_id, fields=sorted(data))
            return {"returns": return_rows(conn, row["tenant_id"], True)}

    @app.delete("/api/admin/returns/{return_id}")
    def delete_return(return_id: str, user=Depends(staff_user)):
        return_id = valid_uuid(return_id)
        with connect() as conn:
            keep_decided(conn, return_id)
            row = conn.execute("DELETE FROM tenant_returns WHERE id = %s RETURNING tenant_id", (return_id,)).fetchone()
            if not row:
                raise ApiError(404, "not_found", "We could not find that file.")
            audit(conn, user["id"], "return.deleted", tenant=str(row["tenant_id"]), return_id=return_id)
            return {"returns": return_rows(conn, row["tenant_id"], True)}

    # ------------------------------------------------------------ staff: clients
    def tenant_detail(conn, tenant_id):
        t = conn.execute("SELECT id::text AS id, name, eu_scheme, crm_account_id FROM tenants WHERE id = %s", (tenant_id,)).fetchone()
        if not t:
            raise ApiError(404, "not_found", "We could not find that company.")
        source = conn.execute("SELECT ref FROM tenant_sources WHERE tenant_id = %s AND kind = 'shopify'", (tenant_id,)).fetchone()
        t["shop_domain"] = source["ref"] if source else None
        t["countries"] = conn.execute(
            "SELECT country, split_by_region, filing_currency, vat_included_rate::text AS vat_included_rate, filing_frequency, registered_regions, registered_from "
            "FROM tenant_countries WHERE tenant_id = %s ORDER BY (country <> 'US'), country",
            (tenant_id,)).fetchall()
        t["users"] = conn.execute(
            """SELECT u.id::text AS id, u.email, u.disabled, u.must_change_password, u.last_login_at
               FROM tenant_members m JOIN users u ON u.id = m.user_id
               WHERE m.tenant_id = %s ORDER BY u.email""", (tenant_id,)).fetchall()
        t["crm_differences"], t["crm_seen_at"] = [], None
        services = t["crm_account_id"] and conn.execute(
            "SELECT jurisdiction, frequency, registration_date, seen_at FROM crm_services WHERE account_id = %s ORDER BY jurisdiction",
            (t["crm_account_id"],)).fetchall()
        if services:
            t["crm_differences"], t["crm_seen_at"] = crm.differences(t["countries"], t["eu_scheme"], services), services[0]["seen_at"]
        return t

    def valid_uuid(value):
        if not UUID_RE.fullmatch(str(value)):
            raise ApiError(404, "not_found", "We could not find that.")
        return str(value)

    @app.get("/api/admin/tenants")
    def admin_tenants(_user=Depends(staff_user)):
        with connect() as conn:
            ids = conn.execute("SELECT id FROM tenants ORDER BY lower(name)").fetchall()
            return {"tenants": [tenant_detail(conn, r["id"]) for r in ids]}

    @app.post("/api/admin/tenants")
    async def admin_create_tenant(request: Request, user=Depends(staff_user)):
        name = str((await body(request)).get("name", "")).strip()
        if not 1 <= len(name) <= 120:
            raise ApiError(400, "bad_request", "Enter the company name.")
        with connect() as conn:
            tenant_id = conn.execute("INSERT INTO tenants (name) VALUES (%s) RETURNING id", (name,)).fetchone()["id"]
            audit(conn, user["id"], "tenant.created", tenant=str(tenant_id), name=name)
            return {"tenant": tenant_detail(conn, tenant_id)}

    @app.put("/api/admin/tenants/{tenant_id}")
    async def admin_update_tenant(tenant_id: str, request: Request, user=Depends(staff_user)):
        tenant_id = valid_uuid(tenant_id)
        data = await body(request)
        with connect() as conn:
            tenant_detail(conn, tenant_id)  # 404 if missing
            if "name" in data:
                name = str(data["name"]).strip()
                if not 1 <= len(name) <= 120:
                    raise ApiError(400, "bad_request", "Enter the company name.")
                conn.execute("UPDATE tenants SET name = %s WHERE id = %s", (name, tenant_id))
            if "eu_scheme" in data:
                scheme = str(data["eu_scheme"] or "").strip().lower() or None
                if scheme and scheme not in ("ioss", "oss", "both"):
                    raise ApiError(400, "bad_request", "Choose IOSS, OSS or both for the EU scheme.")
                conn.execute("UPDATE tenants SET eu_scheme = %s WHERE id = %s", (scheme, tenant_id))
            if "crm_account" in data:
                account = crm.account_id(data["crm_account"])
                if str(data["crm_account"] or "").strip() and not account:
                    raise ApiError(400, "bad_request", "Paste the link to the client's account in the CRM.")
                if account and conn.execute("SELECT 1 FROM tenants WHERE crm_account_id = %s AND id <> %s", (account, tenant_id)).fetchone():
                    raise ApiError(400, "bad_request", "That CRM account is already linked to another client here.")
                conn.execute("UPDATE tenants SET crm_account_id = %s WHERE id = %s", (account, tenant_id))
            if "shop_domain" in data:
                shop = str(data["shop_domain"] or "").strip().lower()
                shop = re.sub(r"^https?://", "", shop).strip("/")
                if shop and not SHOP_RE.match(shop):
                    raise ApiError(400, "bad_request", "Enter the store's myshopify.com address, for example my-store.myshopify.com.")
                conn.execute("DELETE FROM tenant_sources WHERE tenant_id = %s AND kind = 'shopify'", (tenant_id,))
                if shop:
                    conn.execute("INSERT INTO tenant_sources (tenant_id, kind, ref) VALUES (%s, 'shopify', %s)", (tenant_id, shop))
            if "countries" in data:
                rows, seen = [], set()
                if not isinstance(data["countries"], list) or len(data["countries"]) > 250:
                    raise ApiError(400, "bad_request", "The list of countries could not be read.")
                for item in data["countries"]:
                    code = str((item or {}).get("country", "")).strip().upper() if isinstance(item, dict) else ""
                    if not re.fullmatch(r"[A-Z]{2}", code):
                        raise ApiError(400, "bad_request", "Each country must be a two-letter code, for example US or GB.")
                    if code in seen:
                        raise ApiError(400, "bad_request", f"{code} is listed twice.")
                    seen.add(code)
                    currency = str(item.get("filing_currency") or "").strip().upper() or None
                    if currency and not re.fullmatch(r"[A-Z]{3}", currency):
                        raise ApiError(400, "bad_request", f"The filing currency for {code} must be a three-letter code, for example GBP.")
                    raw = item.get("vat_included_rate")
                    rate = None
                    if raw not in (None, ""):
                        try:
                            rate = Decimal(str(raw).strip().rstrip("%"))
                        except InvalidOperation:
                            rate = None
                        if rate is None or not (0 < rate < 100) or rate != rate.quantize(Decimal("0.01")):
                            raise ApiError(400, "bad_request", f"The VAT rate included in prices for {code} must be a percentage like 21.")
                    frequency = str(item.get("filing_frequency") or "").strip().lower() or None
                    if frequency and frequency not in FREQUENCIES:
                        raise ApiError(400, "bad_request", f"Choose how often the return for {code} is filed.")
                    regions = item.get("registered_regions") or []
                    if isinstance(regions, str):
                        regions = regions.split(",")
                    regions = sorted({str(x).strip().upper() for x in regions if str(x).strip()})
                    if len(regions) > 80 or any(not re.fullmatch(r"[A-Z0-9]{1,3}", x) for x in regions):
                        raise ApiError(400, "bad_request", f"Enter the registered states for {code} as short codes, for example CA, NY, TX.")
                    since = None
                    if item.get("registered_from"):
                        try:
                            since = date.fromisoformat(str(item["registered_from"])[:10])
                        except ValueError:
                            raise ApiError(400, "bad_request", f"Enter the date {code} registration starts from as a date.")
                    rows.append((tenant_id, code, bool(item.get("split_by_region")), currency, rate, frequency, regions or None, since))
                conn.execute("DELETE FROM tenant_countries WHERE tenant_id = %s", (tenant_id,))
                for row in rows:
                    conn.execute("INSERT INTO tenant_countries (tenant_id, country, split_by_region, filing_currency, vat_included_rate, filing_frequency, registered_regions, registered_from) "
                                 "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", row)
            audit(conn, user["id"], "tenant.updated", tenant=tenant_id, fields=sorted(k for k in data if k in ("name", "shop_domain", "countries", "crm_account")))
            return {"tenant": tenant_detail(conn, tenant_id)}

    @app.post("/api/admin/tenants/{tenant_id}/users")
    async def admin_add_user(tenant_id: str, request: Request, background: BackgroundTasks, user=Depends(staff_user)):
        tenant_id = valid_uuid(tenant_id)
        email = str((await body(request)).get("email", "")).strip().lower()
        if not EMAIL_RE.match(email) or len(email) > 254:
            raise ApiError(400, "bad_request", "Enter a valid email address.")
        with connect() as conn:
            tenant_detail(conn, tenant_id)
            existing = conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()
            temp = None
            if existing:
                user_id = existing["id"]
            else:
                temp = security.temp_password()
                user_id = conn.execute("INSERT INTO users (email, password_hash) VALUES (%s, %s) RETURNING id",
                                       (email, security.hash_password(temp))).fetchone()["id"]
            conn.execute("INSERT INTO tenant_members (tenant_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (tenant_id, user_id))
            audit(conn, user["id"], "tenant.user_added", tenant=tenant_id, user=str(user_id), created=temp is not None)
            emailed = False
            if temp:
                company = conn.execute("SELECT name FROM tenants WHERE id = %s", (tenant_id,)).fetchone()["name"]
                emailed = send_invite(conn, request, background, user_id, email, company)
            # Without email, the temporary password is returned this once and never stored in readable form.
            return {"tenant": tenant_detail(conn, tenant_id), "temporary_password": None if emailed else temp,
                    "emailed": emailed, "email": email}

    @app.delete("/api/admin/tenants/{tenant_id}/users/{user_id}")
    def admin_remove_user(tenant_id: str, user_id: str, user=Depends(staff_user)):
        tenant_id, user_id = valid_uuid(tenant_id), valid_uuid(user_id)
        with connect() as conn:
            conn.execute("DELETE FROM tenant_members WHERE tenant_id = %s AND user_id = %s", (tenant_id, user_id))
            audit(conn, user["id"], "tenant.user_removed", tenant=tenant_id, user=user_id)
            return {"tenant": tenant_detail(conn, tenant_id)}

    @app.post("/api/admin/users/{user_id}/reset-password")
    def admin_reset_password(user_id: str, request: Request, background: BackgroundTasks, user=Depends(staff_user)):
        user_id = valid_uuid(user_id)
        temp = security.temp_password()
        with connect() as conn:
            row = conn.execute(
                "UPDATE users SET password_hash = %s, must_change_password = true WHERE id = %s AND NOT is_staff RETURNING email",
                (security.hash_password(temp), user_id)).fetchone()
            if not row:
                raise ApiError(404, "not_found", "We could not find that login.")
            conn.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
            audit(conn, user["id"], "user.password_reset", user=user_id)
            emailed = send_invite(conn, request, background, user_id, row["email"], reset=True)
            return {"email": row["email"], "temporary_password": None if emailed else temp, "emailed": emailed}

    @app.put("/api/admin/users/{user_id}")
    async def admin_update_user(user_id: str, request: Request, user=Depends(staff_user)):
        user_id = valid_uuid(user_id)
        disabled = bool((await body(request)).get("disabled"))
        with connect() as conn:
            row = conn.execute("UPDATE users SET disabled = %s WHERE id = %s AND NOT is_staff RETURNING email",
                               (disabled, user_id)).fetchone()
            if not row:
                raise ApiError(404, "not_found", "We could not find that login.")
            if disabled:
                conn.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
            audit(conn, user["id"], "user.disabled" if disabled else "user.enabled", user=user_id)
            return {"ok": True, "email": row["email"], "disabled": disabled}

    # ------------------------------------------------------------ staff: team
    def staff_list(conn):
        return [{"id": str(r["id"]), "email": r["email"], "disabled": r["disabled"],
                 "must_change_password": r["must_change_password"],
                 "last_login_at": r["last_login_at"].isoformat() if r["last_login_at"] else None}
                for r in conn.execute("SELECT id, email, disabled, must_change_password, last_login_at "
                                      "FROM users WHERE is_staff ORDER BY email").fetchall()]

    @app.get("/api/admin/staff")
    def admin_staff(user=Depends(staff_user)):
        with connect() as conn:
            return {"staff": staff_list(conn), "me": str(user["id"])}

    @app.post("/api/admin/staff")
    async def admin_add_staff(request: Request, background: BackgroundTasks, user=Depends(staff_user)):
        email = str((await body(request)).get("email", "")).strip().lower()
        if not EMAIL_RE.match(email) or len(email) > 254:
            raise ApiError(400, "bad_request", "Enter a valid email address.")
        with connect() as conn:
            existing = conn.execute("SELECT is_staff FROM users WHERE email = %s", (email,)).fetchone()
            if existing and existing["is_staff"]:
                raise ApiError(409, "exists", "This email already has a staff login.")
            if existing:
                # A client login stays a client login, so a staff login never inherits a client's history.
                raise ApiError(409, "client_login", "This email is a client login. Use a different email for staff.")
            temp = security.temp_password()
            uid = conn.execute("INSERT INTO users (email, password_hash, is_staff, must_change_password) "
                               "VALUES (%s, %s, true, true) RETURNING id", (email, security.hash_password(temp))).fetchone()["id"]
            audit(conn, user["id"], "staff.added", user=str(uid))
            emailed = send_invite(conn, request, background, uid, email)
            return {"staff": staff_list(conn), "me": str(user["id"]), "email": email,
                    "temporary_password": None if emailed else temp, "emailed": emailed}

    def other_staff(conn, me, staff_id):
        if staff_id == str(me):
            raise ApiError(400, "own_login", "You cannot change your own staff login here. Use Change password.")
        row = conn.execute("SELECT email FROM users WHERE id = %s AND is_staff", (staff_id,)).fetchone()
        if not row:
            raise ApiError(404, "not_found", "We could not find that staff login.")
        return row["email"]

    @app.put("/api/admin/staff/{staff_id}")
    async def admin_update_staff(staff_id: str, request: Request, user=Depends(staff_user)):
        staff_id = valid_uuid(staff_id)
        disabled = bool((await body(request)).get("disabled"))
        with connect() as conn:
            other_staff(conn, user["id"], staff_id)
            conn.execute("UPDATE users SET disabled = %s WHERE id = %s", (disabled, staff_id))
            if disabled:
                conn.execute("DELETE FROM sessions WHERE user_id = %s", (staff_id,))
            audit(conn, user["id"], "staff.disabled" if disabled else "staff.enabled", user=staff_id)
            return {"staff": staff_list(conn), "me": str(user["id"])}

    @app.delete("/api/admin/staff/{staff_id}")
    def admin_remove_staff(staff_id: str, user=Depends(staff_user)):
        """Take someone off the team. Their login stays, with access only to the clients it is linked to."""
        staff_id = valid_uuid(staff_id)
        with connect() as conn:
            other_staff(conn, user["id"], staff_id)
            conn.execute("UPDATE users SET is_staff = false WHERE id = %s", (staff_id,))
            conn.execute("DELETE FROM sessions WHERE user_id = %s", (staff_id,))   # signed out, so the change applies now
            audit(conn, user["id"], "staff.removed", user=staff_id)
            return {"staff": staff_list(conn), "me": str(user["id"])}

    @app.post("/api/admin/staff/{staff_id}/reset-password")
    def admin_reset_staff(staff_id: str, request: Request, background: BackgroundTasks, user=Depends(staff_user)):
        staff_id = valid_uuid(staff_id)
        temp = security.temp_password()
        with connect() as conn:
            email = other_staff(conn, user["id"], staff_id)
            conn.execute("UPDATE users SET password_hash = %s, must_change_password = true WHERE id = %s",
                         (security.hash_password(temp), staff_id))
            conn.execute("DELETE FROM sessions WHERE user_id = %s", (staff_id,))
            conn.execute("DELETE FROM login_attempts WHERE email_key = %s", (security.email_key(email),))
            audit(conn, user["id"], "staff.password_reset", user=staff_id)
            emailed = send_invite(conn, request, background, staff_id, email, reset=True)
            return {"staff": staff_list(conn), "me": str(user["id"]), "email": email,
                    "temporary_password": None if emailed else temp, "emailed": emailed}

    @app.get("/api/{rest:path}")
    def api_not_found(rest: str):
        raise ApiError(404, "not_found", "Not found.")

    app.mount("/", StaticFiles(directory=PUBLIC_DIR, html=True), name="public")
    return app


def _staff_reset(settings):
    """Recover a staff login from the environment (STAFF_RESET_EMAIL + STAFF_RESET_PASSWORD).

    Sets that staff user's password (creating the staff user if the email has no login),
    forces a new password at next sign-in, clears its lockout and signs out its sessions.
    Each email + password pair is applied once, so restarts do not reset it again.
    Remove both variables after signing in.
    """
    email, password = settings.reset_email.strip().lower(), settings.reset_password
    if not email or not password:
        return
    problem = security.password_problem(password, email)
    if problem:
        raise RuntimeError(f"STAFF_RESET_PASSWORD is not acceptable: {problem}")
    fingerprint = hashlib.sha256(f"{email}\0{password}".encode()).hexdigest()
    with db.connect(settings.database_url) as conn:
        if conn.execute("SELECT 1 FROM staff_resets WHERE fingerprint = %s", (fingerprint,)).fetchone():
            return
        row = conn.execute("SELECT id, is_staff FROM users WHERE email = %s", (email,)).fetchone()
        hashed = security.hash_password(password)
        if row and not row["is_staff"]:
            raise RuntimeError("STAFF_RESET_EMAIL belongs to a client login, not a staff login")
        if row:
            uid = row["id"]
            conn.execute("UPDATE users SET password_hash = %s, must_change_password = true, disabled = false "
                         "WHERE id = %s", (hashed, uid))
            conn.execute("DELETE FROM sessions WHERE user_id = %s", (uid,))
        else:
            uid = conn.execute("INSERT INTO users (email, password_hash, is_staff, must_change_password) "
                               "VALUES (%s, %s, true, true) RETURNING id", (email, hashed)).fetchone()["id"]
        conn.execute("DELETE FROM login_attempts WHERE email_key = %s", (security.email_key(email),))
        conn.execute("INSERT INTO staff_resets (fingerprint) VALUES (%s)", (fingerprint,))
        conn.execute("INSERT INTO audit_log (actor_user_id, action, detail) VALUES (%s, 'staff.reset_from_env', '{}')",
                     (uid,))
    logger.warning(f"Staff password reset applied from the environment for user {uid}; remove STAFF_RESET_* now.")


def _bootstrap_admin(settings):
    """Create the first staff login from environment variables, only while no login exists."""
    if not settings.bootstrap_email or not settings.bootstrap_password:
        return
    problem = security.password_problem(settings.bootstrap_password, settings.bootstrap_email)
    if problem:
        raise RuntimeError(f"BOOTSTRAP_ADMIN_PASSWORD is not acceptable: {problem}")
    with db.connect(settings.database_url) as conn:
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return
        try:
            conn.execute("INSERT INTO users (email, password_hash, is_staff, must_change_password) VALUES (%s, %s, true, true)",
                         (settings.bootstrap_email, security.hash_password(settings.bootstrap_password)))
        except UniqueViolation:
            pass
