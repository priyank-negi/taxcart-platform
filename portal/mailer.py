"""Sends the portal's few emails through Resend's HTTPS API.

Render's free plan blocks outbound SMTP, so mail goes over HTTPS instead. With no RESEND_API_KEY
set, nothing is sent and a warning is logged, so the portal still runs without email.
"""
import json
import logging
import urllib.error
import urllib.request

logger = logging.getLogger("portal.mail")
RESEND_URL = "https://api.resend.com/emails"


def send(settings, to, subject, text, html):
    if not settings.resend_api_key:
        logger.warning("Email not sent: RESEND_API_KEY is not set")
        return False
    payload = json.dumps({"from": settings.mail_from, "to": [to], "subject": subject, "text": text, "html": html}).encode()
    request = urllib.request.Request(RESEND_URL, data=payload, method="POST", headers={
        "Authorization": f"Bearer {settings.resend_api_key}", "Content-Type": "application/json",
        "User-Agent": "taxcart-portal"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return 200 <= response.status < 300
    except urllib.error.HTTPError as exc:
        # The body names the problem (unverified domain, bad key) without echoing the key.
        logger.error("Email not sent: Resend answered %s: %s", exc.code, exc.read()[:300].decode(errors="replace"))
    except Exception as exc:
        logger.error("Email not sent: %s", exc.__class__.__name__)
    return False
