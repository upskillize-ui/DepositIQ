"""Bank stability score (Tier 1) and the basic safety check (Tier 2).

Each ratio is scaled from 0 to 100 between two fixed limits and clipped.
Ratios are averaged inside their dimension, then the dimensions are averaged.
Fixed limits mean that adding a bank never changes another bank's score.
"""

MIN_RATIOS = 4
PCR_SCORED_BASIS = "excl. write-offs"

BANDS = [(75, "Strong"), (60, "Sound"), (50, "Watch"), (0, "Weak")]


def scale(value: float, zero_at: float, hundred_at: float) -> float:
    """Linear 0-100 score between two limits, clipped. Works in either direction."""
    score = (value - zero_at) / (hundred_at - zero_at) * 100
    return max(0.0, min(100.0, score))


def band_for(score: float | None) -> str | None:
    if score is None:
        return None
    rounded = round(score)
    for floor, name in BANDS:
        if rounded >= floor:
            return name
    return "Weak"


def stability_score(ratios: dict, min_crar: float | None, limits: dict) -> dict:
    """Score one bank.

    ratios: crar, gnpa, nnpa, pcr, pcr_basis, roa, lcr (any may be None).
    limits: {ratio_key: {"zero": x, "hundred": y, "dimension": name}}.
    """
    inputs: dict[str, float] = {}
    if ratios.get("crar") is not None and min_crar is not None:
        inputs["crar_buffer"] = ratios["crar"] - min_crar
    for key in ("gnpa", "nnpa", "roa", "lcr"):
        if ratios.get(key) is not None:
            inputs[key] = ratios[key]
    basis = (ratios.get("pcr_basis") or "").strip().lower()
    if ratios.get("pcr") is not None and basis == PCR_SCORED_BASIS:
        inputs["pcr"] = ratios["pcr"]

    ratio_scores = {
        key: scale(value, limits[key]["zero"], limits[key]["hundred"])
        for key, value in inputs.items()
        if key in limits
    }
    coverage = len(ratio_scores)
    if coverage < MIN_RATIOS:
        return {"score": None, "band": None, "coverage": coverage,
                "ratio_scores": ratio_scores, "dimensions": {},
                "reason": f"Not scored: {coverage} of 6 ratios published, {MIN_RATIOS} needed"}

    by_dimension: dict[str, list[float]] = {}
    for key, value in ratio_scores.items():
        by_dimension.setdefault(limits[key]["dimension"], []).append(value)
    dimensions = {name: sum(values) / len(values) for name, values in by_dimension.items()}
    score = sum(dimensions.values()) / len(dimensions)
    return {"score": score, "band": band_for(score), "coverage": coverage,
            "ratio_scores": ratio_scores, "dimensions": dimensions, "reason": None}


def tier2_check(bank: dict) -> dict:
    """Basic safety facts for cooperative, Grameena and local area banks. No score."""
    ratios = bank.get("ratios", {})
    facts = {
        "insured": bank.get("insured"),
        "rbi_restricted": bank.get("rbi_restricted", False),
        "crar": ratios.get("crar"),
        "net_npa": ratios.get("nnpa"),
        "roa": ratios.get("roa"),
        "figures_as_of": bank.get("ratios_as_of"),
    }
    facts["has_data"] = facts["crar"] is not None and facts["net_npa"] is not None
    return facts
