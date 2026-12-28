"""What the AI assistant is allowed to do, and what it is told about the page.

Every tool calls the same code as the form, so the assistant can never give a figure the engine did not produce.
"""
from sqlalchemy.orm import Session

from engine import stability

from . import explain
from .catalog import load_data, stability_view
from .config import DEPOSIT_TYPES, DISCLAIMER, PROFILES
from .schemas import PageAnswers, PageNow, SearchRequest
from .services import build_meta, run_search


def agent_tools(session: Session) -> dict:
    """The only things the AI model can do. Each one calls the same code as the form."""
    def find_deposit_options(given: dict) -> dict:
        months = int(given["tenure_months"])
        request = SearchRequest(deposit_type=given.get("deposit_type", "FD"), profile=given["profile"],
                                amount=float(given["amount"]), tenure_days=round(months * 365 / 12),
                                risk=given.get("risk", "low"), need_early=given.get("need_early", "no"),
                                place="Latur" if str(given.get("place") or "").strip().lower() == "latur" else None)
        found = run_search(request, session)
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
        view = stability_view(stab) if stab else None
        return {"bank": bank["name"], "bank_type": bank["bank_type"], "covered_by_deposit_insurance": bank["insured"],
                "health_score": view["score"] if view else None, "health_band": view["band"] if view else None,
                "not_scored_reason": view["reason"] if view else "Basic safety check only for this type of bank",
                "figures": [{"name": x["label"], "value_percent": x["value"], "ideal_at": x["ideal_at"], "weak_at": x["worst_at"],
                             "reading": x["tone"]} for x in explain.bank_metrics(bank["ratios"], stab["ratio_scores"] if stab else {}, data["limits"], bank["min_crar"])
                            if x["value"] is not None],
                "figures_as_of": bank["ratios_as_of"], "credit_rating": bank["credit_rating"], "disclaimer": DISCLAIMER}

    def what_is_loaded(_: dict) -> dict:
        info = build_meta(session)
        return {k: info[k] for k in ("institutions", "institutions_with_rates", "rate_slabs", "coverage", "rates_to", "not_loaded")}

    return {"find_deposit_options": find_deposit_options, "get_bank_figures": get_bank_figures, "what_is_loaded": what_is_loaded}


_ANSWER_LABELS = {"profile": "Who is depositing", "deposit_type": "Deposit type", "amount": "Amount",
                  "tenure_months": "Tenure in months", "risk": "Risk comfort", "need_early": "Could need the money early"}


def page_context(page: PageNow, session: Session) -> dict:
    """What the person is looking at, recomputed here from their answers so every figure is the engine's own.
    Includes the result shown just before, so the assistant can explain a change."""
    def run(p: PageAnswers) -> dict:
        return run_search(SearchRequest(deposit_type=p.deposit_type, profile=p.profile, amount=p.amount,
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
