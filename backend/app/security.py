"""Protection for the web service: the request limit, response headers, safe error messages and the admin check."""
import hmac
import logging
import os
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import config

log = logging.getLogger("depositiq")


def visitor(request: Request) -> str:
    """The address the request limit counts against.

    Behind a host's own web server every request seems to come from that server, so the host must say how to
    find the real visitor. Set ONE of these where the app is hosted, and neither on your own computer:
      CLIENT_IP_HEADER    a header the host's server always sets itself, for example cf-connecting-ip
      TRUSTED_PROXY_HOPS  how many of the host's servers add to X-Forwarded-For; the address that many
                          places from the right is used, because a visitor can fake only the ones to its left
    """
    header = os.environ.get("CLIENT_IP_HEADER", "").strip().lower()
    if header:
        value = request.headers.get(header, "").strip()
        if value:
            return value[:64]
    hops = os.environ.get("TRUSTED_PROXY_HOPS", "").strip()
    if hops.isdigit() and int(hops) > 0:
        chain = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
        if len(chain) >= int(hops):
            return chain[-int(hops)][:64]
    return request.client.host if request.client else "unknown"


def _refuse(request: Request, key: str, message: str) -> JSONResponse:
    log.warning("request limit reached for %s on %s (forwarded-for: %s)", key, request.url.path,
                request.headers.get("x-forwarded-for", "-")[:200])
    return JSONResponse({"detail": message}, status_code=429)

_hits: dict[str, deque] = defaultdict(deque)
_chat_hits: dict[str, deque] = defaultdict(deque)


def _allow(store: dict, key: str, now: float, limit: int) -> bool:
    """One visitor's count for the last minute. Idle visitors are forgotten so the memory used stays small."""
    if len(store) > config.MAX_TRACKED:
        for name in [k for k, w in store.items() if not w or now - w[-1] > config.RATE_WINDOW]:
            del store[name]
    window = store[key]
    while window and now - window[0] > config.RATE_WINDOW:
        window.popleft()
    if len(window) >= limit:
        return False
    window.append(now)
    return True


async def protect(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        now, key = time.monotonic(), visitor(request)
        if not _allow(_hits, key, now, config.RATE_LIMIT):
            return _refuse(request, key, "Too many requests. Please wait a minute.")
        if request.url.path == "/api/chat" and not _allow(_chat_hits, key, now, config.CHAT_LIMIT):
            return _refuse(request, key, "Too many questions in a minute. Please wait a little.")
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > config.MAX_BODY:
            return JSONResponse({"detail": "That request is too large."}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    if request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https":
        # tells the browser to use https only, once the site is served over https
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    else:   # the browser must check for a newer page each time, so an update is never hidden by an old copy
        response.headers["Cache-Control"] = "no-cache"
    return response


async def bad_input(request: Request, error: RequestValidationError):
    """Say what was wrong without sending the person's input back. (Echoing it also crashed on values like NaN.)"""
    return JSONResponse({"detail": [{"type": e.get("type"), "loc": list(e.get("loc", ())), "msg": e.get("msg")}
                                    for e in error.errors()]}, status_code=422)


def require_admin(request: Request) -> None:
    token = os.environ.get("ADMIN_TOKEN", "")
    if len(token) < 16:
        raise HTTPException(status_code=503, detail="The admin page is off. Set ADMIN_TOKEN (16 characters or more) in .env.")
    given = request.headers.get("x-admin-token", "")
    if not hmac.compare_digest(given.encode("utf-8", "replace"), token.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Wrong admin token.")
