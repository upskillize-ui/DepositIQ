"""DepositIQ web service: puts the parts together.

    config.py       fixed settings and wording
    schemas.py      the shape of every request
    security.py     request limit, response headers, admin check
    catalog.py      bank data from the database, in the engine's form
    services.py     search, bank details, what is loaded, feedback
    agent.py        talks to the AI service
    agent_tools.py  what the assistant may do
    routes/         the API addresses

The engine (../engine) decides and ranks. This service validates input, calls the engine, and returns
its result with sources and dates. Guests can search without logging in, and nothing about a guest search is saved.
"""
import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles

from collector import run as collector

from . import security
from .config import WEB_DIR
from .db import SessionLocal
from .routes import admin, chat, public
from .seed import init_db


def _collect_once() -> list[dict]:
    with SessionLocal() as session:
        return collector.collect(session)


async def _collect_forever(hours: float) -> None:
    """Reads the rate pages at a fixed interval. Every difference waits for a person's approval."""
    await asyncio.sleep(60)                     # let the site start first
    while True:
        try:
            await asyncio.to_thread(_collect_once)
        except Exception:                       # the site keeps running even if a collection fails
            pass
        await asyncio.sleep(hours * 3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    hours = float(os.environ.get("COLLECT_EVERY_HOURS", "24") or 0)
    task = asyncio.create_task(_collect_forever(hours)) if hours > 0 else None
    yield
    if task:
        task.cancel()


# The interactive API pages (/docs, /openapi.json) list every address, the admin ones included.
# They stay off unless DEPOSITIQ_DOCS=1 is set, which is for a developer's own computer only.
_DOCS = os.environ.get("DEPOSITIQ_DOCS") == "1"
app = FastAPI(title="DepositIQ", version="0.1.0", lifespan=lifespan,
              docs_url="/docs" if _DOCS else None, redoc_url=None, openapi_url="/openapi.json" if _DOCS else None)
app.middleware("http")(security.protect)
app.add_exception_handler(RequestValidationError, security.bad_input)
app.include_router(public.router)
app.include_router(chat.router)
app.include_router(admin.router)
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")      # the website; must come last
