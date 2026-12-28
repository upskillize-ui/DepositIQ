"""Plain-language result and per-bank metric views.

Everything here is built from figures the match engine already produced. No new
number is calculated for the customer here except simple differences between
two engine figures. The wording suggests; it never tells the customer what to do.
"""

METRICS = [
    ("crar", "Capital cushion (CRAR)", "Money the bank holds to absorb losses. Higher is safer.", False),
    ("cet1", "Core capital (CET1 / Tier 1)", "The strongest part of the capital cushion: the owners' own money. Higher is safer.", False),
    ("gnpa", "Bad loans (Gross NPA)", "Loans that are not being repaid. Lower is safer.", True),
    ("nnpa", "Bad loans after provisions (Net NPA)", "Bad loans not yet covered by money set aside. Lower is safer.", True),
    ("pcr", "Provision cover (PCR)", "Share of bad loans already covered by money set aside. Higher is safer.", False),
    ("slippage", "New bad loans (Slippage ratio)", "Share of good loans that turned bad in the period, as the bank reports it. Lower is safer.", True),
    ("credit_cost", "Cost of bad loans (Credit cost)", "Money set aside for bad loans as a share of all loans. Lower is healthier.", True),
    ("roa", "Profit on assets (ROA)", "Profit earned on every ₹100 the bank holds. Higher is healthier.", False),
    ("roe", "Profit on owners' money (ROE)", "Profit earned on every ₹100 of the owners' money. Higher is healthier.", False),
    ("nim", "Lending margin (NIM)", "The gap between interest the bank earns and interest it pays. Higher is healthier.", False),
    ("cost_income", "Running cost (Cost-to-income)", "Rupees spent to earn every ₹100 of income. Lower is healthier.", True),
    ("lcr", "Ready cash (LCR)", "Cash-like assets against one month of withdrawals. Higher is safer.", False),
    ("nsfr", "Stable funding (NSFR)", "Long-term funding against long-term needs. Higher is safer.", False),
    ("cd_ratio", "Loans against deposits (Credit-deposit ratio)", "Rupees lent for every ₹100 of deposits. Very high means less spare cash.", True),
    ("casa", "Low-cost deposits (CASA)", "Share of deposits in savings and current accounts. Shown for information.", False),
]
# Ratios outside the health score. The two ends below are DepositIQ's starting reference points, used only
# to draw the bar and its colour. They do not change any score or ranking.
REFERENCE = {"cet1": (8, 14), "roe": (5, 15), "nim": (2, 4), "cost_income": (65, 40), "slippage": (3, 0.5),
             "credit_cost": (2, 0.3), "nsfr": (100, 130), "cd_ratio": (95, 75)}
BAND_PLAIN = {
    "Strong": "Its published figures look strong.",
    "Sound": "Its published figures look sound.",
    "Watch": "Some of its published figures need watching.",
    "Weak": "Several of its published figures are weak.",
}


def tone(score: float | None) -> str:
    """Health colour key: strong and sound are green shades, watch is orange, weak is red."""
    if score is None:
        return "unknown"
    rounded = round(score)
    return "strong" if rounded >= 75 else "sound" if rounded >= 60 else "watch" if rounded >= 50 else "weak"


def inr(amount: float) -> str:
    """Rupees with Indian digit grouping: 1234567 -> ₹12,34,567."""
    digits = str(int(round(abs(amount))))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups + [tail])
    return ("-" if amount < 0 else "") + "₹" + digits


def bank_metrics(ratios: dict, ratio_scores: dict, limits: dict, min_crar: float | None) -> list[dict]:
    """One row per ratio: the bank's value, the worst and ideal ends of the scale, and its 0-100 score."""
    rows = []
    for key, label, plain, lower_better in METRICS:
        value = ratios.get(key)
        score_key = "crar_buffer" if key == "crar" else key
        limit = limits.get(score_key)
        worst = ideal = None
        if limit is not None:
            if key == "crar":
                if min_crar is not None:
                    worst, ideal = min_crar + limit["zero"], min_crar + limit["hundred"]
            else:
                worst, ideal = limit["zero"], limit["hundred"]
        score = ratio_scores.get(score_key)
        note = None
        if value is None:
            note = "Not loaded"
        elif key == "casa":
            note = "Shown, not scored"
        elif key == "pcr" and score is None:
            note = f"Not scored: basis is '{ratios.get('pcr_basis') or 'not stated'}'"
        elif score is None:
            note = "Not scored"
        position = None
        if key in REFERENCE:                       # shown for information, never scored
            worst, ideal = REFERENCE[key]
            if value is not None:
                position = round(max(0.0, min(100.0, (value - worst) / (ideal - worst) * 100)))
                note = "For information"
        rows.append({"key": key, "label": label, "plain": plain, "lower_is_better": lower_better,
                     "value": value, "worst_at": worst, "ideal_at": ideal,
                     "score": None if score is None else round(score), "position": position,
                     "tone": tone(score if score is not None else position), "note": note})
    return rows


def health_of(option: dict) -> str:
    return tone(option["stability"]["score"]) if option.get("tier") == 1 else "unknown"


def build_summary(result: dict) -> dict | None:
    """The highlighted result, in short sentences a reader of any age can follow."""
    options = result["options"]
    if not options:
        return None
    top, amount = options[0], result["inputs"]["amount"]
    days, cover = result["inputs"]["tenure_days"], result["assumptions"]["insurance_limit"]
    stab = top["stability"]

    if top["bank_type"] == "NBFC":
        health = {"title": "Not a bank", "tone": "unknown",
                  "text": "This is a finance company, not a bank. It has no bank health score."
                          + (f" Its credit rating is {top['credit_rating']}." if top.get("credit_rating") else "")}
    elif top.get("tier") == 2:
        health = {"title": "Basic check only", "tone": "unknown",
                  "text": "This type of bank gets a basic safety check, not a health score."}
    elif stab["score"] is None:
        health = {"title": "Health not scored", "tone": "unknown",
                  "text": "This bank has not published enough figures for a health score."}
    else:
        health = {"title": f"Bank health: {round(stab['score'])} out of 100", "tone": tone(stab["score"]),
                  "text": f"{stab['band']}. {BAND_PLAIN[stab['band']]}"}

    if not top["insured"]:
        cover_reason = {"title": "Not insured", "tone": "weak",
                        "text": "This deposit has no deposit insurance cover."}
    elif top["uninsured_amount"] < 0.5:
        cover_reason = {"title": "Fully insured", "tone": "strong",
                        "text": f"All of your money, with interest, is inside the {inr(cover)} insurance cover."}
    else:
        cover_reason = {"title": f"{round(top['insured_share'] * 100)}% insured", "tone": "watch",
                        "text": f"{inr(top['uninsured_amount'])} would sit above the {inr(cover)} cover at one bank. "
                                "Splitting across banks can keep all of it covered."}

    best = max(options, key=lambda o: (o["effective_yield"], -o["rank"]))
    safest = max(options, key=lambda o: (o["suitability"]["parts"]["safety"], -o["rank"]))
    top_safety = top["suitability"]["parts"]["safety"]
    if top["highest_yield"]:
        earn = {"title": f"Pays {top['rate']:.2f}% a year", "tone": "strong",
                "text": "No other option shown here pays more."}
    else:
        earn = {"title": f"Pays {top['rate']:.2f}% a year", "tone": "sound",
                "text": f"{best['bank']} pays more ({best['rate']:.2f}%)."}

    if not top["highest_yield"]:
        gap = best["maturity_value"] - top["maturity_value"]
        gives_up = f"You would get about {inr(gap)} less than at {best['bank']}, which pays the most here."
    elif round(safest["suitability"]["parts"]["safety"]) > round(top_safety):
        gap = top["maturity_value"] - safest["maturity_value"]
        gives_up = (f"{safest['bank']} scores higher on safety ({round(safest['suitability']['parts']['safety'])} "
                    f"against {round(top_safety)}) but would pay about {inr(gap)} less.")
    else:
        gives_up = "Nothing on safety or return among the options shown. Check the bank's early-withdrawal rules."

    second = options[1] if len(options) > 1 else None
    plan = result["split_plan"]
    split = None
    if plan["needed"] and plan["parts"]:
        banks = len(plan["parts"])
        split = {"fully_insured": plan["fully_insured"],
                 "text": (f"To keep all {inr(amount)} insured, one way is to split it across {banks} banks."
                          if plan["fully_insured"] else
                          f"The insured options shown can hold {inr(amount - plan['unplaced'])} inside the cover. "
                          f"{inr(plan['unplaced'])} would stay above it.")}

    return {
        "label": "Closest match for your answers",
        "bank_id": top["bank_id"], "bank": top["bank"], "bank_type": top["bank_type"],
        "headline": f"{top['bank']} is the closest match for your answers.",
        "result": f"Put in {inr(amount)} for {days} days and you would get back about {inr(top['maturity_value'])}.",
        "interest": f"That is {inr(top['interest'])} in interest.",
        "maturity_value": round(top["maturity_value"]), "interest_value": round(top["interest"]),
        "reasons": [health, cover_reason, earn],
        "gives_up": gives_up,
        "second": None if second is None else {
            "bank_id": second["bank_id"], "bank": second["bank"],
            "text": f"Second closest: {second['bank']}, about {inr(second['maturity_value'])} at maturity."},
        "split": split,
        "reminder": "This is a suggestion. You decide. Please confirm the rate with the bank first.",
    }
