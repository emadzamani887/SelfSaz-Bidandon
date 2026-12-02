import base64
import hashlib
import json
import logging
import os
import secrets
import sqlite3
import time
from urllib.parse import urlencode

import aiohttp
import jwt
from aiohttp import web

log = logging.getLogger("selfsaz.telegram_login")
DB_PATH = os.getenv("DB_PATH", "selfsaz.sqlite3")
CLIENT_ID = os.getenv("TELEGRAM_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("TELEGRAM_CLIENT_SECRET", "")
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
ISSUER = "https://oauth.telegram.org"
AUTH_URL = f"{ISSUER}/auth"
TOKEN_URL = f"{ISSUER}/token"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"


def db():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def cleanup_login_state(state: str) -> None:
    if not state:
        return
    with db() as conn:
        row = conn.execute(
            "SELECT ticket FROM oidc_states WHERE state = ?", (state,)
        ).fetchone()
        conn.execute("DELETE FROM oidc_states WHERE state = ?", (state,))
        if row:
            conn.execute("DELETE FROM login_tickets WHERE ticket = ?", (row["ticket"],))
        conn.commit()


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def login_page(title: str, message: str, ok: bool = True) -> web.Response:
    color = "#16845b" if ok else "#b42318"
    html = f"""<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><body style="font-family:system-ui;max-width:560px;margin:12vh auto;padding:24px;line-height:2">
<h2>{title}</h2><p>{message}</p>
<p style="color:{color}">SelfSaz-Bidandon</p></body></html>"""
    return web.Response(
        text=html,
        content_type="text/html",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "Referrer-Policy": "no-referrer",
        },
    )


async def begin_login(request: web.Request) -> web.Response:
    if not CLIENT_ID or not CLIENT_SECRET or not PUBLIC_BASE_URL:
        return login_page(
            "ورود امن آماده نیست",
            "تنظیمات ورود رسمی تلگرام هنوز توسط مدیر سرویس تکمیل نشده است. هیچ کد یا رمزی را برای ربات ارسال نکن.",
            False,
        )
    ticket = request.query.get("ticket", "")
    now = int(time.time())
    with db() as conn:
        row = conn.execute(
            "SELECT user_id FROM login_tickets WHERE ticket = ? AND expires_at > ?",
            (ticket, now),
        ).fetchone()
        if not row:
            return login_page("لینک نامعتبر است", "از داخل ربات یک لینک اتصال تازه بساز.", False)

        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = b64url(hashlib.sha256(verifier.encode()).digest())
        conn.execute(
            "INSERT INTO oidc_states(state, ticket, nonce, verifier, created_at) VALUES (?, ?, ?, ?, ?)",
            (state, ticket, nonce, verifier, now),
        )
        conn.commit()

    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": f"{PUBLIC_BASE_URL}/auth/callback",
        "response_type": "code",
        "scope": "openid profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    raise web.HTTPFound(f"{AUTH_URL}?{urlencode(params)}")


async def finish_login(request: web.Request) -> web.Response:
    state = request.query.get("state", "")
    if request.query.get("error"):
        cleanup_login_state(state)
        return login_page("ورود لغو شد", "درخواست ورود از طرف کاربر لغو شد.", False)

    code = request.query.get("code", "")
    now = int(time.time())
    with db() as conn:
        row = conn.execute(
            "SELECT ticket, nonce, verifier FROM oidc_states WHERE state = ? AND created_at > ?",
            (state, now - 600),
        ).fetchone()
        if not row or not code:
            if row:
                conn.execute("DELETE FROM oidc_states WHERE state = ?", (state,))
                conn.execute("DELETE FROM login_tickets WHERE ticket = ?", (row["ticket"],))
                conn.commit()
            return login_page("درخواست منقضی یا نامعتبر", "به ربات برگرد و اتصال را دوباره شروع کن.", False)
        conn.execute("DELETE FROM oidc_states WHERE state = ?", (state,))
        ticket_row = conn.execute(
            "SELECT user_id FROM login_tickets WHERE ticket = ? AND expires_at > ?",
            (row["ticket"], now),
        ).fetchone()
        conn.execute("DELETE FROM login_tickets WHERE ticket = ?", (row["ticket"],))
        conn.commit()

    if not ticket_row:
        return login_page("لینک منقضی شد", "از داخل ربات یک لینک اتصال تازه بساز.", False)

    redirect_uri = f"{PUBLIC_BASE_URL}/auth/callback"
    try:
        auth = aiohttp.BasicAuth(CLIENT_ID, CLIENT_SECRET)
        async with aiohttp.ClientSession() as session:
            async with session.post(
                TOKEN_URL,
                auth=auth,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": CLIENT_ID,
                    "code_verifier": row["verifier"],
                },
                timeout=aiohttp.ClientTimeout(total=20),
            ) as response:
                token_data = await response.json()
                if response.status != 200:
                    log.warning("Telegram OIDC token exchange failed: HTTP %s", response.status)
                    return login_page("تأیید انجام نشد", "تلگرام نتوانست ورود را تأیید کند. دوباره تلاش کن.", False)

            id_token = token_data.get("id_token")
            if not id_token:
                return login_page("پاسخ نامعتبر", "توکن هویتی از تلگرام دریافت نشد.", False)

            header = jwt.get_unverified_header(id_token)
            async with session.get(JWKS_URL, timeout=aiohttp.ClientTimeout(total=20)) as response:
                jwks = await response.json()
            jwk = next((item for item in jwks.get("keys", []) if item.get("kid") == header.get("kid")), None)
            if not jwk:
                return login_page("تأیید امضا ناموفق", "کلید معتبر تلگرام پیدا نشد.", False)

        signing_key = jwt.PyJWK.from_dict(jwk).key
        claims = jwt.decode(
            id_token,
            signing_key,
            algorithms=["RS256"],
            audience=CLIENT_ID,
            issuer=ISSUER,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
        if not secrets.compare_digest(str(claims.get("nonce", "")), row["nonce"]):
            return login_page("تأیید امنیتی ناموفق", "شناسه امنیتی درخواست مطابقت ندارد.", False)
    except Exception:
        log.exception("Telegram OIDC validation failed")
        return login_page("خطا در تأیید", "اعتبارسنجی ورود تلگرام انجام نشد. دوباره تلاش کن.", False)

    telegram_sub = str(claims["sub"])
    user_id = int(ticket_row["user_id"])
    username = claims.get("preferred_username") or ""
    display_name = claims.get("name") or ""
    with db() as conn:
        conn.execute(
            """INSERT INTO linked_accounts(user_id, telegram_sub, username, display_name, linked_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET
                 telegram_sub=excluded.telegram_sub,
                 username=excluded.username,
                 display_name=excluded.display_name,
                 linked_at=excluded.linked_at""",
            (user_id, telegram_sub, username, display_name, now),
        )
        conn.commit()

    return login_page(
        "اتصال هویت تلگرام موفق بود",
        "حساب تلگرام با موفقیت و از طریق صفحه رسمی تلگرام تأیید شد. می‌توانی به ربات برگردی. "
        "این اتصال فقط هویت را تأیید می‌کند و به پیام‌ها یا فهرست چت‌های خصوصی دسترسی نمی‌دهد.",
    )


async def health(_: web.Request) -> web.Response:
    return web.json_response({"status": "ok", "service": "SelfSaz-Bidandon Telegram Login"})


async def start_login_server(application) -> None:
    web_app = web.Application()
    web_app.router.add_get("/health", health)
    web_app.router.add_get("/login", begin_login)
    web_app.router.add_get("/auth/callback", finish_login)
    # Do not log request URLs: the OAuth callback URL contains a short-lived code.
    # The code is exchanged immediately and is never written to the database.
    runner = web.AppRunner(web_app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "8080")))
    await site.start()
    application.bot_data["login_web_runner"] = runner
    log.info("Telegram OIDC web server started")
