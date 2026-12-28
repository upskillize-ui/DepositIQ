"""Yield, maturity value and tenure arithmetic."""
from datetime import date


def effective_annual_yield(rate_pct: float, periods: int = 4) -> float:
    """Effective annual yield in percent. (1 + r/n)^n - 1."""
    return ((1 + rate_pct / 100 / periods) ** periods - 1) * 100


def growth_factor(rate_pct: float, years: float, periods: int = 4) -> float:
    """What one rupee becomes after `years`."""
    return (1 + rate_pct / 100 / periods) ** (periods * years)


def maturity_value(principal: float, rate_pct: float, years: float, periods: int = 4) -> float:
    """P x (1 + r/n)^(n x t)."""
    return principal * growth_factor(rate_pct, years, periods)


def days_between(start: date, end: date) -> int:
    """Tenure in days from a request date to a maturity date."""
    days = (end - start).days
    if days <= 0:
        raise ValueError("The maturity date must be after the start date.")
    return days


def years_from_days(days: int) -> float:
    return days / 365
