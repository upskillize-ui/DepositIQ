"""Rate slab matching."""


def match_slab(slabs: list[dict], days: int, amount: float | None = None) -> dict | None:
    """Return the slab that covers `days` (and `amount`, when slabs carry amount limits).

    If several slabs match, the narrowest one wins: a special 444-day scheme
    beats the general "1 year to 2 years" bucket that also contains day 444.
    """
    matches = []
    for slab in slabs:
        if not (slab["min_days"] <= days <= slab["max_days"]):
            continue
        if amount is not None:
            low, high = slab.get("min_amount"), slab.get("max_amount")
            if low is not None and amount < low:
                continue
            if high is not None and amount > high:
                continue
        matches.append(slab)
    if not matches:
        return None
    return min(matches, key=lambda s: (s["max_days"] - s["min_days"], -s["rate"]))
