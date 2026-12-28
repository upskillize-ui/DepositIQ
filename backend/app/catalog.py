"""Reads the bank data out of the database in the plain form the match engine works with."""
import re
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import explain
from . import models as m
from .config import STALE_AFTER_DAYS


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


def link(url: str | None) -> str | None:
    return url if url and re.match(r"^https?://", url) else None


def stale(day: date | None) -> bool:
    return day is None or (date.today() - day) > timedelta(days=STALE_AFTER_DAYS)


def rounded(value, places=2):
    return None if value is None else round(value, places)


def stability_view(stab: dict) -> dict:
    return {"score": None if stab["score"] is None else round(stab["score"]), "band": stab["band"],
            "coverage": stab["coverage"], "reason": stab.get("reason"),
            "dimensions": {k: round(v) for k, v in stab["dimensions"].items()}}


def bank_facts(bank: dict, slab: dict | None = None) -> dict:
    r = bank["ratios"]
    effective = slab["effective_text"] if slab else bank["rates_effective_text"]
    effective_day = slab["effective_date"] if slab else bank["rates_effective_date"]
    source = slab["source"] if slab else bank["rate_source"]
    return {"ratios": {**{key: r.get(key) for key, *_ in explain.METRICS}, "pcr_basis": r.get("pcr_basis")},
            "places": bank.get("places", []),
            "ratios_as_of": bank["ratios_as_of"], "ratio_source": link(bank["ratio_source"]),
            "rates_effective": effective, "rate_source": link(source),
            "confirm_with_bank": stale(effective_day), "notes": bank["notes"], "credit_rating": bank["credit_rating"]}
