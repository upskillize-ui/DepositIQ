"""Load the CSV files in data/seed into the database.

Every row is validated. A rejected row is reported with its reason and is not
loaded. A missing value stays empty (null); nothing is ever filled in.

Run by hand with:  python -m app.seed
"""
import csv
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .db import Base, SessionLocal, engine

SEED_DIR = Path(__file__).resolve().parent.parent / "data" / "seed"
RATIO_COLUMNS = ["crar", "gnpa", "nnpa", "pcr", "roa", "lcr", "casa",
                 "cet1", "roe", "nim", "cost_income", "cd_ratio", "slippage", "credit_cost", "nsfr"]


def _rows(name: str) -> list[dict]:
    with open(SEED_DIR / name, newline="", encoding="utf-8") as handle:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(handle)]


def _num(text: str) -> float | None:
    return float(text) if text != "" else None


def _yes(text: str) -> bool:
    return text.lower() in ("yes", "true", "1")


def parse_day(text: str) -> date | None:
    """'15 Dec 2026' -> a date. A month with no day ('Dec 2026') stays unknown."""
    try:
        return datetime.strptime(text, "%d %b %Y").date()
    except ValueError:
        return None


def load(session: Session) -> dict:
    report = {"loaded": {}, "rejected": []}

    types = {}
    for row in _rows("bank_types.csv"):
        t = m.BankType(name=row["name"], tier=int(row["tier"]) if row["tier"] else None,
                       min_crar=_num(row["min_crar"]), takes_term_deposits=_yes(row["takes_term_deposits"]))
        session.add(t)
        types[row["name"]] = t
    session.flush()
    report["loaded"]["bank_types"] = len(types)

    banks = {}
    ratio_count = 0
    for row in _rows("banks.csv"):
        if row["bank_type"] not in types:
            report["rejected"].append(("banks.csv", row["name"], f"unknown bank type {row['bank_type']!r}"))
            continue
        bank = m.Bank(name=row["name"], bank_type_id=types[row["bank_type"]].id, insured=_yes(row["insured"]),
                      rates_effective_text=row["rates_effective"] or None,
                      rates_effective_date=parse_day(row["rates_effective"]),
                      rate_source=row["rate_source"] or None, ratios_as_of=row["ratios_as_of"] or None,
                      ratio_source=row["ratio_source"] or None, notes=row["notes"] or None,
                      places=(row.get("places") or None))
        session.add(bank)
        session.flush()
        banks[row["name"]] = bank
        for key in RATIO_COLUMNS:
            value = _num(row.get(key) or "")
            if value is None:
                continue
            session.add(m.BankRatio(bank_id=bank.id, ratio=key, value=value, period=row["ratios_as_of"] or None,
                                    basis=(row["pcr_basis"] or None) if key == "pcr" else None,
                                    source_link=row["ratio_source"] or None))
            ratio_count += 1
        if row["credit_rating"]:
            session.add(m.CreditRating(bank_id=bank.id, rating_text=row["credit_rating"]))
    report["loaded"]["banks"] = len(banks)
    report["loaded"]["bank_ratios"] = ratio_count

    products, slab_count = {}, 0
    for line, row in enumerate(_rows("rate_slabs.csv"), start=2):
        problem = None
        try:
            low, high, rate = int(row["min_days"]), int(row["max_days"]), float(row["rate"])
            if row["bank"] not in banks:
                problem = "bank is not in banks.csv"
            elif low > high:
                problem = "minimum days is above maximum days"
            elif not 2 <= rate <= 12:
                problem = "rate is outside 2% to 12%"
        except ValueError:
            problem = "days or rate is not a number"
        if problem:
            report["rejected"].append(("rate_slabs.csv", f"line {line}", problem))
            continue
        bank = banks[row["bank"]]
        key = (bank.id, row["deposit_type"])
        if key not in products:
            products[key] = m.DepositProduct(bank_id=bank.id, deposit_type=row["deposit_type"])
            session.add(products[key])
            session.flush()
        effective = row.get("effective") or bank.rates_effective_text
        session.add(m.RateSlab(product_id=products[key].id, category=row["category"], min_days=low, max_days=high,
                               rate=rate, wording=row["wording"] or None, effective_text=effective,
                               effective_from=parse_day(effective or ""),
                               source_link=row.get("source") or bank.rate_source))
        slab_count += 1
    report["loaded"]["deposit_products"] = len(products)
    report["loaded"]["rate_slabs"] = slab_count

    for row in _rows("score_limits.csv"):
        session.add(m.ScoreLimit(ratio=row["ratio"], dimension=row["dimension"], scores_0_at=float(row["scores_0_at"]),
                                 scores_100_at=float(row["scores_100_at"]), meaning=row["meaning"]))
    for row in _rows("suitability_weights.csv"):
        for level in ("low", "medium", "high"):
            session.add(m.SuitabilityWeight(part=row["part"], risk_level=level, weight=float(row[level])))
    session.commit()
    return report


def init_db() -> dict | None:
    """Create tables, and load the seed files only when the database is empty."""
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        if session.scalar(select(m.Bank.id).limit(1)) is not None:
            return None
        return load(session)


if __name__ == "__main__":
    result = init_db()
    if result is None:
        print("Database already has data. Delete depositiq.db to reload the seed files.")
    else:
        for table, count in result["loaded"].items():
            print(f"loaded {count:4d}  {table}")
        print(f"rejected {len(result['rejected'])} rows")
        for item in result["rejected"]:
            print("  ", *item)
