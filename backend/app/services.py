"""What the API does: search, bank details, what is loaded, and feedback.

Each function takes the request and a database session and returns plain data. The match engine decides and
ranks; nothing here calculates a figure for the customer.
"""
import re
from datetime import date

from fastapi import HTTPException
from sqlalchemy.orm import Session

from engine import match, stability, yields

from . import agent, explain
from . import models as m
from .catalog import bank_facts, load_data, rounded, stability_view
from .config import (BORROW_FD, DEPOSIT_TYPES, DISCLAIMER, NO_TENURE, NOT_LOADED, PLACE_PINS, PROFILES, STALE_AFTER_DAYS)
from .schemas import FeedbackRequest, SearchRequest


def build_meta(session: Session) -> dict:
    """What data is loaded, for the page's menus and counts."""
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
        # has_rates: the page lists a type when it has its own rates loaded, or is shown with a guide rate (see run_search)
        "deposit_types": [{"code": k, "label": v, "needs_tenure": k not in NO_TENURE and k != "TaxFD",
                           "has_rates": k in BORROW_FD or k == "Current" or any(combo[0] == k for combo in coverage)}
                          for k, v in DEPOSIT_TYPES.items()],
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


def run_search(body: SearchRequest, session: Session) -> dict:
    """One search, from the person's answers to the ranked options. Used by the form and by the assistant."""
    notes = []
    if body.deposit_type in NO_TENURE:
        days = 365
        notes.append("Savings and current accounts have no tenure. Figures are shown for one year.")
    elif body.deposit_type == "TaxFD":
        days = 1826
        notes.append("A tax-saving deposit is locked in for 5 years, so figures are shown for 5 years. "
                     "The rate used is each bank's 5-year fixed deposit rate. Please confirm it with the bank.")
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
    if deposit_type in ("NRE", "NRO"):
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
    loaded_types = {s["deposit_type"] for b in data["banks"] for s in b["slabs"]}
    if deposit_type in BORROW_FD and deposit_type not in loaded_types:
        # No separate rate card is loaded for this type, so each bank's fixed deposit rate is shown as a guide.
        want = "General" if category == "NRI" else category
        banks = [{**b, "slabs": [{**s, "deposit_type": deposit_type, "category": category}
                                 for s in b["slabs"] if s["deposit_type"] == "FD" and s["category"] == want]} for b in banks]
        notes.append(f"No separate {DEPOSIT_TYPES[deposit_type].lower()} rates are loaded yet. Each bank's fixed deposit rate for the "
                     "same tenure is shown as a guide only. The bank's actual rate may differ, so please confirm it with the bank.")
        if deposit_type == "RD":
            notes.append("The amount is treated as one deposit made today. With monthly instalments the interest would be lower than shown.")
    elif deposit_type == "Current" and "Current" not in loaded_types:
        zero = {"deposit_type": "Current", "category": category, "min_days": 1, "max_days": 3650, "min_amount": None, "max_amount": None,
                "rate": 0.0, "wording": "Current accounts normally pay no interest", "effective_text": None, "effective_date": None, "source": None}
        banks = [{**b, "slabs": [zero] if b["bank_type"] != "NBFC" else []} for b in banks]
        notes.append("Current accounts normally pay no interest, so banks are compared on safety only. Please confirm charges and terms with the bank.")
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
            "effective_yield": rounded(o["effective_yield"]), "maturity_value": round(o["maturity_value"]),
            "interest": round(o["interest"]), "insured_share_pct": round(o["insured_share"] * 100),
            "uninsured_amount": round(o["uninsured_amount"]), "highest_yield": o["highest_yield"],
            "stability": stability_view(o["stability"]), "tier2": o["tier2"],
            "suitability": {"score": round(s["score"]),
                            "parts": {k: (None if v is None else round(v)) for k, v in s["parts"].items()},
                            "weights_used": {k: round(v) for k, v in s["weights_used"].items()}},
            "health": explain.health_of(o),
            "metrics": explain.bank_metrics(by_id[o["bank_id"]]["ratios"], o["stability"]["ratio_scores"],
                                            data["limits"], o["min_crar"]),
            **bank_facts(by_id[o["bank_id"]], o["slab"]),
        })

    plan = result["split_plan"]
    notes.append("Maturity values assume interest is compounded every quarter. A bank's own method may differ.")
    notes.append("Suitability uses safety and return only. Liquidity, access and extras have no data loaded yet.")
    if body.need_early != "no":
        notes.append("Early-withdrawal penalties are not loaded yet. Ask the bank what it charges before you deposit.")
    if any(o["confirm_with_bank"] for o in options):
        notes.append(f"Rates older than {STALE_AFTER_DAYS} days are marked 'Confirm with bank'.")

    return {
        "inputs": {**result["inputs"], "tenure_years": rounded(result["inputs"]["tenure_years"], 3),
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


def bank_view(bank_id: int, session: Session) -> dict:
    """Everything loaded for one bank."""
    data = load_data(session)
    bank = next((b for b in data["banks"] if b["id"] == bank_id), None)
    if bank is None:
        raise HTTPException(status_code=404, detail="Bank not found")
    stab = (stability_view(stability.stability_score(bank["ratios"], bank["min_crar"], data["limits"]))
            if bank["tier"] == 1 else None)
    return {"bank_id": bank["id"], "bank": bank["name"], "bank_type": bank["bank_type"], "tier": bank["tier"],
            "insured": bank["insured"], "stability": stab,
            "tier2": stability.tier2_check(bank) if bank["tier"] == 2 else None,
            "slabs": sorted(bank["slabs"], key=lambda s: (s["deposit_type"], s["category"], s["min_days"])),
            **bank_facts(bank), "disclaimer": DISCLAIMER}


_LONG_NUMBER = re.compile(r"\d[\d\s-]{6,}\d")


def save_feedback(body: FeedbackRequest, session: Session) -> dict:
    """Store a person's note about a bank, with long numbers removed first."""
    if body.bank_id is not None and session.get(m.Bank, body.bank_id) is None:
        raise HTTPException(status_code=404, detail="Bank not found")
    masked = _LONG_NUMBER.sub("[number removed]", body.message)   # never store card or account numbers
    session.add(m.Feedback(bank_id=body.bank_id, message=masked))
    session.commit()
    return {"status": "received"}
