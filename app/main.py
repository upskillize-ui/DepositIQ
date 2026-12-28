"""DepositIQ web API.

The API validates input, hands it to the match engine, and returns the engine's
result with sources and dates. It never computes a figure itself.

Guests can search without logging in. Nothing about a guest search is saved.
"""
import asyncio
import hmac
import math
import os
import re
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from engine import match, stability, yields

from collector import run as collector

from . import agent, explain
from . import models as m
from .db import SessionLocal, get_session
from .seed import init_db

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
STALE_AFTER_DAYS = 7
DISCLAIMER = "This is general information, not financial advice. Please confirm the rate with the bank."

DEPOSIT_TYPES = {
    "FD": "Fixed deposit", "TaxFD": "Tax-saving fixed deposit", "RD": "Recurring deposit",
    "Savings": "Savings account", "Current": "Current account", "Flexi": "Flexi or sweep-in deposit",
    "NRE": "NRE deposit", "NRO": "NRO deposit", "FCNR": "FCNR deposit",
    "Bulk": "Bulk deposit", "Company": "Company or NBFC deposit",
}
NO_TENURE = {"Savings", "Current"}
PROFILES = {
    "individual": ("Individual", "General"), "senior": ("Senior citizen", "Senior"),
    "nri": ("NRI", "NRI"), "minor": ("Minor", "General"), "joint": ("Joint holders", "General"),
    "huf": ("HUF", "General"), "business": ("Business", "General"), "trust": ("Trust", "General"),
}
NOT_LOADED = ["Early-withdrawal penalty", "Partial withdrawal", "Compounding method per bank", "Payout options",
              "Minimum deposit", "Loan against deposit terms", "Online opening", "Branch locations",
              "RBI actions on banks", "Credit-deposit ratio"]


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


@app.exception_handler(RequestValidationError)
async def bad_input(request: Request, error: RequestValidationError):
    """Say what was wrong without sending the person's input back. (Echoing it also crashed on values like NaN.)"""
    return JSONResponse({"detail": [{"type": e.get("type"), "loc": list(e.get("loc", ())), "msg": e.get("msg")}
                                    for e in error.errors()]}, status_code=422)


# ---------------------------------------------------------------- protection
_hits: dict[str, deque] = defaultdict(deque)
_chat_hits: dict[str, deque] = defaultdict(deque)
RATE_LIMIT, RATE_WINDOW = 120, 60     # requests per IP per minute, for /api
CHAT_LIMIT = 12                       # assistant messages per IP per minute; each one costs money
MAX_BODY = 200_000                    # bytes; the largest honest request is far smaller
MAX_TRACKED = 20_000                  # visitors remembered by the limiter before it clears out idle ones


def _allow(store: dict, key: str, now: float, limit: int) -> bool:
    """One visitor's count for the last minute. Idle visitors are forgotten so the memory used stays small."""
    if len(store) > MAX_TRACKED:
        for name in [k for k, w in store.items() if not w or now - w[-1] > RATE_WINDOW]:
            del store[name]
    window = store[key]
    while window and now - window[0] > RATE_WINDOW:
        window.popleft()
    if len(window) >= limit:
        return False
    window.append(now)
    return True


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        now, key = time.monotonic(), request.client.host if request.client else "unknown"
        if not _allow(_hits, key, now, RATE_LIMIT):
            return JSONResponse({"detail": "Too many requests. Please wait a minute."}, status_code=429)
        if request.url.path == "/api/chat" and not _allow(_chat_hits, key, now, CHAT_LIMIT):
            return JSONResponse({"detail": "Too many questions in a minute. Please wait a little."}, status_code=429)
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > MAX_BODY:
            return JSONResponse({"detail": "That request is too large."}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    if request.url.scheme == "https":       # tells the browser to use https only, once the site is served over https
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


# ---------------------------------------------------------------- data for the engine
def load_data(session: Session) -> dict:
    types = {t.id: t for t in session.scalars(select(m.BankType))}
    ratios: dict[int, dict] = defaultdict(dict)
    for r in session.scalars(select(m.BankRatio).where(m.BankRatio.superseded.is_(False))):
        ratios[r.bank_id][r.ratio] = r.value
        if r.ratio == "pcr":
            ratios[r.bank_id]["pcr_basis"] = r.basis
    ratings = {r.bank_id: r.rating_text for r in session.scalars(select(m.CreditRating))}
    today = date.today()
    restricted = {a.bank_id for a in session.scalars(select(m.RbiAction).where(m.RbiAction.restricts_deposits))
                  if a.end_date is None or a.end_date >= today}
    products = {p.id: p for p in session.scalars(select(m.DepositProduct))}
    slabs: dict[int, list] = defaultdict(list)
    for s in session.scalars(select(m.RateSlab).where(m.RateSlab.effective_to.is_(None),
                                                      m.RateSlab.status == "approved").order_by(m.RateSlab.id)):
        p = products[s.product_id]
        slabs[p.bank_id].append({"deposit_type": p.deposit_type, "category": s.category, "min_days": s.min_days,
                                 "max_days": s.max_days, "min_amount": s.min_amount, "max_amount": s.max_amount,
                                 "rate": s.rate, "wording": s.wording, "effective_text": s.effective_text,
                                 "effective_date": s.effective_from, "source": s.source_link})
    banks = []
    for b in session.scalars(select(m.Bank).where(m.Bank.active).order_by(m.Bank.id)):
        t = types[b.bank_type_id]
        banks.append({"id": b.id, "name": b.name, "bank_type": t.name, "tier": t.tier, "min_crar": t.min_crar,
                      "takes_term_deposits": t.takes_term_deposits, "insured": b.insured,
                      "places": [x.strip() for x in (b.places or "").split(",") if x.strip()],
                      "ratios": ratios.get(b.id, {}), "ratios_as_of": b.ratios_as_of,
                      "credit_rating": ratings.get(b.id), "rbi_restricted": b.id in restricted,
                      "slabs": slabs.get(b.id, []), "rates_effective_text": b.rates_effective_text,
                      "rates_effective_date": b.rates_effective_date, "rate_source": b.rate_source,
                      "ratio_source": b.ratio_source, "notes": b.notes})
    limits = {l.ratio: {"zero": l.scores_0_at, "hundred": l.scores_100_at, "dimension": l.dimension}
              for l in session.scalars(select(m.ScoreLimit))}
    weights: dict[str, dict] = defaultdict(dict)
    for w in session.scalars(select(m.SuitabilityWeight)):
        weights[w.risk_level][w.part] = w.weight
    return {"banks": banks, "limits": limits, "weights": dict(weights), "types": list(types.values())}


def _link(url: str | None) -> str | None:
    return url if url and re.match(r"^https?://", url) else None


def _stale(day: date | None) -> bool:
    return day is None or (date.today() - day) > timedelta(days=STALE_AFTER_DAYS)


def _r(value, places=2):
    return None if value is None else round(value, places)


def _stability_view(stab: dict) -> dict:
    return {"score": None if stab["score"] is None else round(stab["score"]), "band": stab["band"],
            "coverage": stab["coverage"], "reason": stab.get("reason"),
            "dimensions": {k: round(v) for k, v in stab["dimensions"].items()}}


def _bank_facts(bank: dict, slab: dict | None = None) -> dict:
    r = bank["ratios"]
    effective = slab["effective_text"] if slab else bank["rates_effective_text"]
    effective_day = slab["effective_date"] if slab else bank["rates_effective_date"]
    source = slab["source"] if slab else bank["rate_source"]
    return {"ratios": {**{key: r.get(key) for key, *_ in explain.METRICS}, "pcr_basis": r.get("pcr_basis")},
            "places": bank.get("places", []),
            "ratios_as_of": bank["ratios_as_of"], "ratio_source": _link(bank["ratio_source"]),
            "rates_effective": effective, "rate_source": _link(source),
            "confirm_with_bank": _stale(effective_day), "notes": bank["notes"], "credit_rating": bank["credit_rating"]}


# ---------------------------------------------------------------- request shapes
# PIN codes confirmed as Latur district from bank branch addresses. A PIN code not listed here is not matched.
PLACE_PINS = {"Latur": {"413511", "413512", "413515", "413517", "413519", "413520", "413522", "413527", "413531"}}


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deposit_type: Literal["FD", "TaxFD", "RD", "Savings", "Current", "Flexi", "NRE", "NRO", "FCNR", "Bulk", "Company"]
    profile: Literal["individual", "senior", "nri", "minor", "joint", "huf", "business", "trust"]
    place: Literal["Latur"] | None = None            # show only institutions with a branch confirmed there
    amount: float = Field(ge=1000, le=1_000_000_000, allow_inf_nan=False)
    tenure_days: int | None = Field(default=None, ge=7, le=3650)
    maturity_date: date | None = None
    need_early: Literal["no", "maybe", "yes"] = "no"
    risk: Literal["low", "medium", "high"] = "low"
    bank_types: list[Annotated[str, Field(max_length=60)]] = Field(default_factory=list, max_length=12)
    holdings: dict[str, float] = Field(default_factory=dict, max_length=30)
    channel: Literal["online", "branch"] = "online"
    pin_code: str | None = Field(default=None, pattern=r"^[1-9][0-9]{5}$")

    @field_validator("holdings")
    @classmethod
    def _real_holdings(cls, held: dict[str, float]) -> dict[str, float]:
        """Money already held at a bank: bank id -> rupees. A negative or not-a-number amount would wrongly
        enlarge the insured room, so it is refused."""
        for bank, rupees in held.items():
            if not (bank.isdigit() and len(bank) <= 9):
                raise ValueError("holdings must be listed by bank id")
            if not math.isfinite(rupees) or not 0 <= rupees <= 1_000_000_000:
                raise ValueError("each holding must be an amount from 0 to 100 crore")
        return held


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bank_id: int | None = None
    message: str = Field(min_length=3, max_length=1000)


# ---------------------------------------------------------------- endpoints
@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/meta")
def meta(session: Session = Depends(get_session)):
    data = load_data(session)
    coverage: dict[tuple, dict] = {}
    for bank in data["banks"]:
        for combo in sorted({(s["deposit_type"], s["category"]) for s in bank["slabs"]}):
            entry = coverage.setdefault(combo, {"deposit_type": combo[0], "category": combo[1],
                                                "institutions": 0, "slabs": 0})
            entry["institutions"] += 1
            entry["slabs"] += sum(1 for s in bank["slabs"] if (s["deposit_type"], s["category"]) == combo)
    days = [s["effective_date"] for b in data["banks"] for s in b["slabs"] if s["effective_date"]]
    return {
        "deposit_types": [{"code": k, "label": v, "needs_tenure": k not in NO_TENURE} for k, v in DEPOSIT_TYPES.items()],
        "profiles": [{"code": k, "label": v[0], "category": v[1]} for k, v in PROFILES.items()],
        "bank_types": [{"name": t.name, "tier": t.tier,
                        "institutions": sum(1 for b in data["banks"] if b["bank_type"] == t.name)}
                       for t in data["types"]],
        "category_by_profile": {k: v[1] for k, v in PROFILES.items()},
        "institutions": len(data["banks"]),
        "institutions_with_rates": sum(1 for b in data["banks"] if b["slabs"]),
        "rate_slabs": sum(len(b["slabs"]) for b in data["banks"]),
        "coverage": [coverage[k] for k in sorted(coverage)],      # same order on every database and every start
        "rates_from": min(days).isoformat() if days else None,
        "rates_to": max(days).isoformat() if days else None,
        "assistant": agent.is_on(),
        "places": [{"name": "Latur", "institutions": sum(1 for b in data["banks"] if "Latur" in b["places"]),
                    "pin_codes": sorted(PLACE_PINS["Latur"])}],
        "not_loaded": NOT_LOADED, "insurance_limit": match.DEFAULT_CONFIG["insurance_limit"],
        "disclaimer": DISCLAIMER,
    }


@app.post("/api/search")
def search(body: SearchRequest, session: Session = Depends(get_session)):
    notes = []
    if body.deposit_type in NO_TENURE:
        days = 365
        notes.append("Savings and current accounts have no tenure. Figures are shown for one year.")
    elif body.maturity_date is not None:
        try:
            days = yields.days_between(date.today(), body.maturity_date)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
        if not 7 <= days <= 3650:
            raise HTTPException(status_code=422, detail="The maturity date must be 7 days to 10 years away.")
    elif body.tenure_days is not None:
        days = body.tenure_days
    else:
        raise HTTPException(status_code=422, detail="Give a tenure in days or a maturity date.")

    deposit_type, category = body.deposit_type, PROFILES[body.profile][1]
    if body.profile == "nri" and deposit_type == "FD":
        deposit_type = "NRE"
        notes.append("For an NRI, a rupee fixed deposit is shown as an NRE deposit.")
    if deposit_type in ("NRE", "NRO", "FCNR"):
        category = "NRI"
    elif category == "NRI":
        category = "General"
    if body.profile in ("minor", "joint", "huf", "business", "trust"):
        notes.append("These are the banks' general public rates. Ask the bank whether they apply to this kind of account.")
    place_from_pin = next((name for name, pins in PLACE_PINS.items() if body.pin_code in pins), None)
    if place_from_pin:
        notes.append(f"Your PIN code is in {place_from_pin} district, so only institutions with a branch confirmed in "
                     f"{place_from_pin} are shown. The match is by district, not by distance. Your PIN code was not saved.")
    elif body.pin_code:
        notes.append("Your PIN code was checked and was not saved. Branches near you cannot be shown yet "
                     "because branch locations are not loaded for this PIN code.")
    elif body.channel == "branch":
        notes.append("Branch search is not available yet because branch locations are not loaded. No PIN code was given.")

    data = load_data(session)
    known_types = {t.name for t in data["types"]}
    unknown = [t for t in body.bank_types if t not in known_types]
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown bank type: {unknown[0]}")

    by_id = {b["id"]: b for b in data["banks"]}
    banks, elsewhere = data["banks"], []
    if place_from_pin and not body.place:
        body.place = place_from_pin
    if body.place:              # only institutions with a branch confirmed in that district
        elsewhere = [b for b in banks if body.place not in b["places"]]
        banks = [b for b in banks if body.place in b["places"]]
    result = match.run_match(
        {"deposit_type": deposit_type, "category": category, "amount": body.amount,
         "tenure_days": days, "risk": body.risk, "bank_types": body.bank_types, "holdings": body.holdings},
        banks, data["limits"], data["weights"])
    result["dropped"].extend({"bank": b["name"], "bank_type": b["bank_type"],
                              "reason": f"No branch confirmed in {body.place}"} for b in elsewhere)

    options = []
    for o in result["options"]:
        s = o["suitability"]
        options.append({
            "rank": o["rank"], "bank_id": o["bank_id"], "bank": o["bank"], "bank_type": o["bank_type"],
            "tier": o["tier"], "insured": o["insured"], "rate": o["rate"], "slab_wording": o["slab_wording"],
            "effective_yield": _r(o["effective_yield"]), "maturity_value": round(o["maturity_value"]),
            "interest": round(o["interest"]), "insured_share_pct": round(o["insured_share"] * 100),
            "uninsured_amount": round(o["uninsured_amount"]), "highest_yield": o["highest_yield"],
            "stability": _stability_view(o["stability"]), "tier2": o["tier2"],
            "suitability": {"score": round(s["score"]),
                            "parts": {k: (None if v is None else round(v)) for k, v in s["parts"].items()},
                            "weights_used": {k: round(v) for k, v in s["weights_used"].items()}},
            "health": explain.health_of(o),
            "metrics": explain.bank_metrics(by_id[o["bank_id"]]["ratios"], o["stability"]["ratio_scores"],
                                            data["limits"], o["min_crar"]),
            **_bank_facts(by_id[o["bank_id"]], o["slab"]),
        })

    plan = result["split_plan"]
    notes.append("Maturity values assume interest is compounded every quarter. A bank's own method may differ.")
    notes.append("Suitability uses safety and return only. Liquidity, access and extras have no data loaded yet.")
    if body.need_early != "no":
        notes.append("Early-withdrawal penalties are not loaded yet. Ask the bank what it charges before you deposit.")
    if any(o["confirm_with_bank"] for o in options):
        notes.append(f"Rates older than {STALE_AFTER_DAYS} days are marked 'Confirm with bank'.")

    return {
        "inputs": {**result["inputs"], "tenure_years": _r(result["inputs"]["tenure_years"], 3),
                   "profile": body.profile, "need_early": body.need_early, "bank_types": body.bank_types,
                   "channel": body.channel, "place": body.place},
        "summary": explain.build_summary(result),
        "options": options,
        "dropped": result["dropped"],
        "split_plan": {"needed": plan["needed"], "fully_insured": plan["fully_insured"],
                       "unplaced": round(plan["unplaced"]), "total_maturity": round(plan["total_maturity"]),
                       "parts": [{"bank_id": p["id"], "bank": p["bank"], "rate": p["rate"],
                                  "principal": round(p["principal"]), "maturity": round(p["maturity"])}
                                 for p in plan["parts"]]},
        "assumptions": result["assumptions"], "notes": notes, "disclaimer": DISCLAIMER,
    }


@app.get("/api/banks/{bank_id}")
def bank_detail(bank_id: int, session: Session = Depends(get_session)):
    data = load_data(session)
    bank = next((b for b in data["banks"] if b["id"] == bank_id), None)
    if bank is None:
        raise HTTPException(status_code=404, detail="Bank not found")
    stab = (_stability_view(stability.stability_score(bank["ratios"], bank["min_crar"], data["limits"]))
            if bank["tier"] == 1 else None)
    return {"bank_id": bank["id"], "bank": bank["name"], "bank_type": bank["bank_type"], "tier": bank["tier"],
            "insured": bank["insured"], "stability": stab,
            "tier2": stability.tier2_check(bank) if bank["tier"] == 2 else None,
            "slabs": sorted(bank["slabs"], key=lambda s: (s["deposit_type"], s["category"], s["min_days"])),
            **_bank_facts(bank), "disclaimer": DISCLAIMER}


_LONG_NUMBER = re.compile(r"\d[\d\s-]{6,}\d")


@app.post("/api/feedback", status_code=201)
def feedback(body: FeedbackRequest, session: Session = Depends(get_session)):
    if body.bank_id is not None and session.get(m.Bank, body.bank_id) is None:
        raise HTTPException(status_code=404, detail="Bank not found")
    masked = _LONG_NUMBER.sub("[number removed]", body.message)   # never store card or account numbers
    session.add(m.Feedback(bank_id=body.bank_id, message=masked))
    session.commit()
    return {"status": "received"}




# ---------------------------------------------------------------- the AI assistant
USER_TURN_MAX, ASSISTANT_TURN_MAX = 1500, 8000


class ChatTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    # The page sends earlier assistant replies back as history, and a reply can be longer than a question.
    content: str = Field(min_length=1, max_length=ASSISTANT_TURN_MAX)

    @field_validator("content")
    @classmethod
    def _question_length(cls, text: str, info) -> str:
        if info.data.get("role") == "user" and len(text) > USER_TURN_MAX:
            raise ValueError(f"A question can have at most {USER_TURN_MAX} characters")
        return text


class PageAnswers(BaseModel):
    """One set of answers the page showed results for."""
    model_config = ConfigDict(extra="forbid")
    deposit_type: Literal["FD", "TaxFD", "RD", "Savings", "Current", "Flexi", "NRE", "NRO", "FCNR", "Bulk", "Company"]
    profile: Literal["individual", "senior", "nri", "minor", "joint", "huf", "business", "trust"]
    amount: float = Field(ge=1000, le=1_000_000_000, allow_inf_nan=False)
    tenure_months: int = Field(ge=1, le=120)
    risk: Literal["low", "medium", "high"]
    need_early: Literal["no", "maybe", "yes"]
    place: Literal["Latur"] | None = None                                   # "Banks in Latur", chosen or set by a Latur PIN code
    bank_types: list[Annotated[str, Field(max_length=60)]] = Field(default_factory=list, max_length=12)   # empty means every type


class PageNow(PageAnswers):
    """The answers the page is showing results for, so the assistant can explain what the person sees."""
    previous: PageAnswers | None = None     # the answers behind the result shown just before this one (one step only)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    messages: list[ChatTurn] = Field(min_length=1, max_length=24)
    page: PageNow | None = None


def _agent_tools(session: Session) -> dict:
    """The only things the AI model can do. Each one calls the same code as the form."""
    def find_deposit_options(given: dict) -> dict:
        months = int(given["tenure_months"])
        request = SearchRequest(deposit_type=given.get("deposit_type", "FD"), profile=given["profile"],
                                amount=float(given["amount"]), tenure_days=round(months * 365 / 12),
                                risk=given.get("risk", "low"), need_early=given.get("need_early", "no"),
                                place="Latur" if str(given.get("place") or "").strip().lower() == "latur" else None)
        found = search(request, session)
        summary = found["summary"] or {}
        return {
            "closest_match": {k: summary.get(k) for k in ("bank", "bank_type", "result", "interest", "reasons", "gives_up", "second", "split")},
            "options": [{"rank": o["rank"], "bank": o["bank"], "bank_type": o["bank_type"], "rate_percent": o["rate"],
                         "yearly_yield_percent": o["effective_yield"], "get_back_rupees": o["maturity_value"],
                         "interest_rupees": o["interest"], "health_score": o["stability"]["score"] if o["stability"] else None,
                         "health_word": o["health"], "insured_share_percent": o["insured_share_pct"],
                         "rates_dated": o["rates_effective"], "confirm_with_bank": o["confirm_with_bank"]}
                        for o in found["options"][:5]],
            "options_found": len(found["options"]), "left_out": len(found["dropped"]),
            "notes": found["notes"], "disclaimer": found["disclaimer"],
            "_applied": {"deposit_type": request.deposit_type, "profile": request.profile, "amount": request.amount,
                         "months": months, "risk": request.risk, "need_early": request.need_early, "place": request.place},
        }

    def get_bank_figures(given: dict) -> dict:
        wanted = str(given["bank_name"]).strip().lower()
        data = load_data(session)
        bank = next((b for b in data["banks"] if b["name"].lower() == wanted), None) or \
            next((b for b in data["banks"] if wanted and wanted in b["name"].lower()), None)
        if bank is None:
            return {"error": "That bank is not loaded in DepositIQ.", "loaded_banks": [b["name"] for b in data["banks"]]}
        stab = stability.stability_score(bank["ratios"], bank["min_crar"], data["limits"]) if bank["tier"] == 1 else None
        view = _stability_view(stab) if stab else None
        return {"bank": bank["name"], "bank_type": bank["bank_type"], "covered_by_deposit_insurance": bank["insured"],
                "health_score": view["score"] if view else None, "health_band": view["band"] if view else None,
                "not_scored_reason": view["reason"] if view else "Basic safety check only for this type of bank",
                "figures": [{"name": x["label"], "value_percent": x["value"], "ideal_at": x["ideal_at"], "weak_at": x["worst_at"],
                             "reading": x["tone"]} for x in explain.bank_metrics(bank["ratios"], stab["ratio_scores"] if stab else {}, data["limits"], bank["min_crar"])
                            if x["value"] is not None],
                "figures_as_of": bank["ratios_as_of"], "credit_rating": bank["credit_rating"], "disclaimer": DISCLAIMER}

    def what_is_loaded(_: dict) -> dict:
        info = meta(session)
        return {k: info[k] for k in ("institutions", "institutions_with_rates", "rate_slabs", "coverage", "rates_to", "not_loaded")}

    return {"find_deposit_options": find_deposit_options, "get_bank_figures": get_bank_figures, "what_is_loaded": what_is_loaded}


_ANSWER_LABELS = {"profile": "Who is depositing", "deposit_type": "Deposit type", "amount": "Amount",
                  "tenure_months": "Tenure in months", "risk": "Risk comfort", "need_early": "Could need the money early"}


def _page_context(page: PageNow, session: Session) -> dict:
    """What the person is looking at, recomputed here from their answers so every figure is the engine's own.
    Includes the result shown just before, so the assistant can explain a change."""
    def run(p: PageAnswers) -> dict:
        return search(SearchRequest(deposit_type=p.deposit_type, profile=p.profile, amount=p.amount,
                                    tenure_days=round(p.tenure_months * 365 / 12), risk=p.risk, need_early=p.need_early,
                                    place=p.place, bank_types=p.bank_types), session)

    def said(p: PageAnswers) -> dict:
        return {"Who is depositing": PROFILES[p.profile][0], "Deposit type": DEPOSIT_TYPES[p.deposit_type], "Amount": p.amount,
                "Tenure in months": p.tenure_months, "Risk comfort": p.risk, "Could need the money early": p.need_early,
                "Where": f"Only banks with a branch confirmed in {p.place}" if p.place else "All of India",
                "Bank types": ", ".join(p.bank_types) if p.bank_types else "All types"}

    def rows(found: dict, limit: int = 6) -> list:
        return [{"rank": o["rank"], "bank": o["bank"], "bank_type": o["bank_type"], "rate_percent": o["rate"],
                 "yearly_yield_percent": o["effective_yield"], "get_back_rupees": o["maturity_value"],
                 "health_score": o["stability"]["score"] if o["stability"] else None, "health_word": o["health"],
                 "insured_share_percent": o["insured_share_pct"], "fit_score": o["suitability"]["score"],
                 "rates_dated": o["rates_effective"]} for o in found["options"][:limit]]

    now = run(page)
    summary = now["summary"] or {}
    context = {
        "answers_given": said(page),
        "closest_match": {k: summary.get(k) for k in ("bank", "bank_type", "result", "interest", "reasons", "gives_up", "second")},
        "ranked_options": rows(now), "options_found": len(now["options"]),
        "banks_left_out": len(now["dropped"]),
        "how_ranking_works": "Options are ranked by fit score: safety (bank health and insured share) and return, weighted by risk comfort.",
        "notes": now["notes"],
    }
    if page.previous is not None:
        before = run(page.previous)
        old, new = said(page.previous), said(page)
        context["what_the_person_changed"] = [f"{k}: {old[k]} -> {new[k]}" for k in new if old[k] != new[k]]
        if before["options"]:
            top = before["options"][0]
            context["closest_match_before_the_change"] = {"bank": top["bank"], "rate_percent": top["rate"],
                                                          "get_back_rupees": top["maturity_value"], "options_found": len(before["options"])}
            still = next((o for o in now["options"] if o["bank"] == top["bank"]), None)
            gone = next((d for d in now["dropped"] if d["bank"] == top["bank"]), None)
            context["where_that_bank_is_now"] = (
                f'{top["bank"]} is now ranked {still["rank"]} with a rate of {still["rate"]}% and a fit score of {still["suitability"]["score"]}.'
                if still else f'{top["bank"]} is not in the list now. DepositIQ\'s reason: {gone["reason"] if gone else "not available for these answers"}.')
    return context


@app.post("/api/chat")
def chat(body: ChatRequest, session: Session = Depends(get_session)):
    if body.messages[-1].role != "user":
        raise HTTPException(status_code=422, detail="The last message must be from the person.")
    try:
        answer = agent.run([t.model_dump() for t in body.messages], _agent_tools(session),
                           page=_page_context(body.page, session) if body.page else None)
    except agent.AgentOff:
        raise HTTPException(status_code=503, detail="The assistant is switched off. Add GROQ_API_KEY to the .env file and restart.")
    except agent.AgentError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {**answer, "disclaimer": DISCLAIMER}


# ---------------------------------------------------------------- rate changes waiting for approval
class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]


def admin(request: Request) -> None:
    token = os.environ.get("ADMIN_TOKEN", "")
    if len(token) < 16:
        raise HTTPException(status_code=503, detail="The admin page is off. Set ADMIN_TOKEN (16 characters or more) in .env.")
    given = request.headers.get("x-admin-token", "")
    if not hmac.compare_digest(given.encode("utf-8", "replace"), token.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Wrong admin token.")


@app.get("/api/admin/reviews", dependencies=[Depends(admin)])
def reviews(session: Session = Depends(get_session)):
    rows = session.scalars(select(m.ChangeReview).where(m.ChangeReview.table_name == "rate_slabs",
                                                        m.ChangeReview.decision.is_(None)).order_by(m.ChangeReview.id))
    runs = session.scalars(select(m.CollectionRun).order_by(m.CollectionRun.id.desc()).limit(10))
    return {"pending": [{"id": r.id, "old": r.old_value, "new": r.new_value} for r in rows],
            "last_runs": [{"bank_id": r.bank_id, "at": r.started_at.isoformat(), "result": r.result, "proposed": r.rows_changed} for r in runs],
            "sources": collector.read_sources()}


@app.post("/api/admin/reviews/{review_id}", dependencies=[Depends(admin)])
def decide(review_id: int, body: Decision, session: Session = Depends(get_session)):
    review = session.get(m.ChangeReview, review_id)
    if review is None or review.table_name != "rate_slabs":
        raise HTTPException(status_code=404, detail="Not found")
    if review.decision is not None:
        raise HTTPException(status_code=409, detail="Already decided")
    collector.apply_review(session, review, body.decision == "approve")
    session.add(m.AuditLog(actor="admin", action=f"{body.decision} rate change {review_id}"))
    session.commit()
    return {"id": review_id, "decision": review.decision}


@app.post("/api/admin/collect", dependencies=[Depends(admin)])
def collect_now(session: Session = Depends(get_session)):
    return {"runs": collector.collect(session)}


app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
