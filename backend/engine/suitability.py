"""Suitability score: how well one product fits one customer, 0-100."""

PARTS = ["safety", "return", "liquidity", "access", "extras"]


def suitability(part_scores: dict, weights: dict) -> dict:
    """Weighted average of the parts that have data.

    A part with no data (None) is left out and the remaining weights are
    rescaled, so a missing figure is never treated as a good or a bad one.
    """
    used = {p: part_scores[p] for p in PARTS if part_scores.get(p) is not None}
    total_weight = sum(weights[p] for p in used)
    if not used or total_weight <= 0:
        return {"score": None, "parts": {p: None for p in PARTS}, "weights_used": {}}
    score = sum(weights[p] * value for p, value in used.items()) / total_weight
    return {
        "score": score,
        "parts": {p: part_scores.get(p) for p in PARTS},
        "weights_used": {p: weights[p] / total_weight * 100 for p in used},
    }
