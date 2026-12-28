"""Deposit insurance sizing.

The cover is per depositor per bank and includes principal and interest, so a
deposit is sized so that its maturity value stays inside the cover.
"""
import math


def insured_share(maturity: float, limit: float, already_held: float = 0.0) -> float:
    """Share (0-1) of a deposit's maturity value that the cover would reach."""
    if maturity <= 0:
        return 0.0
    room = max(limit - already_held, 0.0)
    return min(maturity, room) / maturity


def max_insured_principal(limit: float, growth: float, already_held: float = 0.0, step: int = 1000) -> int:
    """Largest principal, rounded down to `step`, whose maturity value fits in the cover."""
    room = limit - already_held
    if room <= 0:
        return 0
    return max(int(math.floor(room / growth / step) * step), 0)


def split_plan(amount: float, options: list[dict], limit: float, step: int = 1000) -> dict:
    """Spread `amount` across insured options, in the order given, keeping each inside the cover.

    options: [{"id", "growth", "already_held"}], already ranked.
    """
    remaining = float(amount)
    parts = []
    for option in options:
        if remaining <= 0:
            break
        cap = max_insured_principal(limit, option["growth"], option.get("already_held", 0.0), step)
        principal = min(remaining, cap)
        if principal <= 0:
            continue
        parts.append({"id": option["id"], "principal": principal,
                      "maturity": principal * option["growth"]})
        remaining -= principal
    return {"parts": parts, "unplaced": max(remaining, 0.0),
            "fully_insured": remaining <= 0}
