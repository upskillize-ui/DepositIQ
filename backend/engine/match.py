"""The match: gates, rate lookup, scores, ranking and the insured split.

Input is plain dictionaries, output is plain dictionaries.
"""
from . import insurance, slabs, stability, suitability, yields

DEFAULT_CONFIG = {
    "insurance_limit": 500000,          # rupees per depositor per bank, principal plus interest
    "compounding_periods": 4,           # assumed quarterly when the bank's method is not loaded
    "min_stability": {"low": 60, "medium": 50, "high": None},
    "unknown_stability_score": 50,      # neutral value when no score can be computed
    "rating_scores": {"AAA": 75, "AA+": 65, "AA": 55, "AA-": 50, "A+": 40},
    "split_step": 1000,
}


def _rating_grade(rating: str | None) -> str | None:
    return rating.split()[0].strip() if rating else None


def _gate(bank: dict, request: dict, stab: dict, t2: dict | None, config: dict) -> str | None:
    """Return the reason this bank is dropped, or None when it passes."""
    selected = request.get("bank_types") or []
    if selected and bank["bank_type"] not in selected:
        return "Bank type not selected"
    if bank.get("rbi_restricted"):
        return "Under an RBI restriction"
    if not bank.get("takes_term_deposits", True) and request["deposit_type"] not in ("Savings", "Current"):
        return "This bank type does not take this deposit type"
    risk = request.get("risk", "low")
    if risk in ("low", "medium") and not bank.get("insured"):
        return "Not covered by deposit insurance (shown only at high risk comfort)"
    floor = config["min_stability"].get(risk)
    if bank.get("tier") == 1:
        if stab["score"] is None:
            if risk == "low":
                return "Too few published ratios to score (shown from medium risk comfort)"
        elif floor is not None and round(stab["score"]) < floor:
            return f"Stability score below {floor}"
    if bank.get("tier") == 2 and risk == "low" and not (t2 and t2["has_data"]):
        return "Safety figures not published (shown from medium risk comfort)"
    return None


def run_match(request: dict, banks: list[dict], limits: dict, weights: dict, config: dict | None = None) -> dict:
    """request: deposit_type, category, amount, tenure_days, risk, bank_types, holdings."""
    config = {**DEFAULT_CONFIG, **(config or {})}
    amount, days = float(request["amount"]), int(request["tenure_days"])
    years = yields.years_from_days(days)
    periods = config["compounding_periods"]
    limit = config["insurance_limit"]
    holdings = request.get("holdings") or {}
    risk = request.get("risk", "low")

    options, dropped = [], []
    for bank in banks:
        stab = (stability.stability_score(bank.get("ratios", {}), bank.get("min_crar"), limits)
                if bank.get("tier") == 1 else
                {"score": None, "band": None, "coverage": 0, "dimensions": {}, "ratio_scores": {}, "reason": None})
        t2 = stability.tier2_check(bank) if bank.get("tier") == 2 else None

        reason = _gate(bank, request, stab, t2, config)
        if reason is None:
            pool = [s for s in bank.get("slabs", [])
                    if s["deposit_type"] == request["deposit_type"] and s["category"] == request["category"]]
            if not pool:
                reason = "No rate loaded for this deposit type and customer category"
            else:
                slab = slabs.match_slab(pool, days, amount)
                if slab is None:
                    reason = "No rate loaded for this tenure"
        if reason is not None:
            dropped.append({"bank": bank["name"], "bank_type": bank["bank_type"], "reason": reason})
            continue

        held = float(holdings.get(str(bank["id"]), 0))
        growth = yields.growth_factor(slab["rate"], years, periods)
        maturity = amount * growth
        share = insurance.insured_share(maturity, limit, held) if bank.get("insured") else 0.0

        if stab["score"] is not None:
            base = stab["score"]
        elif bank["bank_type"] == "NBFC":
            base = config["rating_scores"].get(_rating_grade(bank.get("credit_rating")),
                                               config["unknown_stability_score"])
        else:
            base = config["unknown_stability_score"]

        options.append({
            "bank_id": bank["id"], "bank": bank["name"], "bank_type": bank["bank_type"], "tier": bank.get("tier"),
            "insured": bool(bank.get("insured")), "rate": slab["rate"], "slab_wording": slab.get("wording"),
            "slab": slab, "safety_base": base, "min_crar": bank.get("min_crar"),
            "effective_yield": yields.effective_annual_yield(slab["rate"], periods),
            "growth": growth, "maturity_value": maturity, "interest": maturity - amount,
            "insured_share": share, "uninsured_amount": maturity * (1 - share), "already_held": held,
            "stability": stab, "tier2": t2, "credit_rating": bank.get("credit_rating"),
            "_safety": 0.5 * base + 0.5 * share * 100,
        })

    best = max((o["effective_yield"] for o in options), default=None)
    for o in options:
        parts = {"safety": o.pop("_safety"), "return": (o["effective_yield"] / best * 100) if best else None,
                 "liquidity": None, "access": None, "extras": None}
        o["suitability"] = suitability.suitability(parts, weights[risk])
    options.sort(key=lambda o: (-o["suitability"]["score"], -o["effective_yield"], o["bank"]))
    for rank, o in enumerate(options, start=1):
        o["rank"] = rank
        o["highest_yield"] = best is not None and o["effective_yield"] == best

    insured_options = [{"id": o["bank_id"], "growth": o["growth"], "already_held": o["already_held"]}
                       for o in options if o["insured"]]
    plan = insurance.split_plan(amount, insured_options, limit, config["split_step"])
    by_id = {o["bank_id"]: o for o in options}
    for part in plan["parts"]:
        o = by_id[part["id"]]
        part.update({"bank": o["bank"], "rate": o["rate"]})
    plan["needed"] = bool(options) and options[0]["uninsured_amount"] > 0.5
    plan["total_maturity"] = sum(p["maturity"] for p in plan["parts"])

    return {"options": options, "dropped": dropped, "split_plan": plan,
            "inputs": {"amount": amount, "tenure_days": days, "tenure_years": years, "risk": risk,
                       "deposit_type": request["deposit_type"], "category": request["category"]},
            "assumptions": {"compounding_periods": periods, "insurance_limit": limit}}
