"""Engine tests, including the golden cases that must always pass."""
from datetime import date

import pytest

from engine import insurance, match, slabs, stability, suitability, yields

LIMITS = {
    "crar_buffer": {"zero": 0, "hundred": 8, "dimension": "Soundness"},
    "gnpa": {"zero": 10, "hundred": 0, "dimension": "Asset quality"},
    "nnpa": {"zero": 6, "hundred": 0, "dimension": "Asset quality"},
    "pcr": {"zero": 40, "hundred": 80, "dimension": "Asset quality"},
    "roa": {"zero": 0, "hundred": 2, "dimension": "Profitability"},
    "lcr": {"zero": 100, "hundred": 130, "dimension": "Liquidity"},
}
WEIGHTS = {"low": {"safety": 45, "return": 25, "liquidity": 15, "access": 10, "extras": 5},
           "medium": {"safety": 35, "return": 35, "liquidity": 15, "access": 10, "extras": 5},
           "high": {"safety": 20, "return": 50, "liquidity": 15, "access": 10, "extras": 5}}


# ---- golden cases
def test_golden_effective_yield():
    assert round(yields.effective_annual_yield(7.50), 2) == 7.71


def test_golden_days():
    assert yields.days_between(date(2026, 12, 22), date(2027, 6, 30)) == 190


@pytest.mark.parametrize("principal,rate,expected", [(400000, 8.10, 482305), (300000, 7.50, 356795),
                                                     (300000, 7.15, 353945)])
def test_golden_maturity_28_months(principal, rate, expected):
    assert round(yields.maturity_value(principal, rate, 28 / 12)) == expected


def test_maturity_date_must_be_later():
    with pytest.raises(ValueError):
        yields.days_between(date(2027, 1, 1), date(2027, 1, 1))


# ---- slabs
def test_narrowest_slab_wins():
    pool = [{"min_days": 365, "max_days": 729, "rate": 7.0}, {"min_days": 444, "max_days": 444, "rate": 7.1}]
    assert slabs.match_slab(pool, 444)["rate"] == 7.1
    assert slabs.match_slab(pool, 500)["rate"] == 7.0
    assert slabs.match_slab(pool, 100) is None


def test_slab_amount_limits():
    pool = [{"min_days": 1, "max_days": 999, "rate": 7.0, "max_amount": 30000000},
            {"min_days": 1, "max_days": 999, "rate": 7.4, "min_amount": 30000001}]
    assert slabs.match_slab(pool, 400, 100000)["rate"] == 7.0
    assert slabs.match_slab(pool, 400, 50000000)["rate"] == 7.4


# ---- stability: figures checked by hand against the published September 2026 ratios
@pytest.mark.parametrize("ratios,min_crar,expected", [
    ({"crar": 16.09, "gnpa": 1.39, "nnpa": 0.36, "pcr": 74.43, "pcr_basis": "Excl. write-offs", "roa": 1.14}, 11.5, 68),
    ({"crar": 18.9, "gnpa": 1.11, "nnpa": 0.37, "roa": 1.78, "lcr": 113}, 11.5, 79),
    ({"crar": 18.5, "gnpa": 1.99, "nnpa": 0.81, "pcr": 60, "pcr_basis": "Excl. write-offs", "roa": 1.7, "lcr": 116}, 15, 64),
    ({"crar": 27.1, "gnpa": 2.12, "nnpa": 0.17, "pcr": 99.24, "pcr_basis": "Incl. write-offs", "roa": 1.83}, 11.5, 93),
])
def test_stability_scores(ratios, min_crar, expected):
    assert round(stability.stability_score(ratios, min_crar, LIMITS)["score"]) == expected


def test_too_few_ratios_is_not_scored():
    result = stability.stability_score({"crar": 21.9, "gnpa": 1.04, "nnpa": 0.24}, 11.5, LIMITS)
    assert result["score"] is None and result["coverage"] == 3


def test_pcr_only_scored_when_it_excludes_write_offs():
    base = {"crar": 16, "gnpa": 2, "nnpa": 0.5, "roa": 1, "pcr": 99}
    without = stability.stability_score({**base, "pcr_basis": "Incl. write-offs"}, 11.5, LIMITS)
    scored = stability.stability_score({**base, "pcr_basis": "Excl. write-offs"}, 11.5, LIMITS)
    assert "pcr" not in without["ratio_scores"] and "pcr" in scored["ratio_scores"]


def test_bands():
    assert [stability.band_for(s) for s in (75, 74.4, 60, 59.4, 50, 49.4)] == \
        ["Strong", "Sound", "Sound", "Watch", "Watch", "Weak"]


def test_scale_is_clipped():
    assert stability.scale(20, 10, 0) == 0 and stability.scale(-5, 10, 0) == 100


# ---- insurance
def test_insured_principal_keeps_maturity_inside_cover():
    growth = yields.growth_factor(8.10, 28 / 12)
    principal = insurance.max_insured_principal(500000, growth)
    assert principal == 414000 and principal * growth <= 500000 < (principal + 1000) * growth


def test_money_already_held_uses_up_cover():
    assert insurance.max_insured_principal(500000, 1.2, already_held=500000) == 0
    assert insurance.insured_share(600000, 500000) == pytest.approx(5 / 6)
    assert insurance.insured_share(400000, 500000, already_held=300000) == pytest.approx(0.5)


def test_split_plan_places_everything_or_reports_the_rest():
    options = [{"id": 1, "growth": 1.2}, {"id": 2, "growth": 1.2}]
    plan = insurance.split_plan(1000000, options, 500000)
    assert [p["principal"] for p in plan["parts"]] == [416000, 416000]
    assert plan["unplaced"] == 168000 and not plan["fully_insured"]
    assert insurance.split_plan(300000, options, 500000)["fully_insured"]


# ---- suitability
def test_missing_parts_are_left_out_not_treated_as_zero():
    result = suitability.suitability({"safety": 80, "return": 100, "liquidity": None}, WEIGHTS["low"])
    assert result["score"] == pytest.approx((45 * 80 + 25 * 100) / 70)
    assert result["parts"]["liquidity"] is None


# ---- match
def _bank(id, name, bank_type, tier, insured, rate, ratios=None, rating=None):
    return {"id": id, "name": name, "bank_type": bank_type, "tier": tier, "insured": insured,
            "min_crar": 11.5 if tier == 1 else None, "ratios": ratios or {}, "credit_rating": rating,
            "slabs": [{"deposit_type": "FD", "category": "Senior", "min_days": 365, "max_days": 1095, "rate": rate}]}


STRONG = {"crar": 18.9, "gnpa": 1.11, "nnpa": 0.37, "roa": 1.78, "lcr": 113}
BANKS = [_bank(1, "Scored Bank", "Private sector", 1, True, 7.5, STRONG),
         _bank(2, "Unscored Bank", "Small finance", 1, True, 8.5, {"crar": 20}),
         _bank(3, "Finance Co", "NBFC", None, False, 8.75, rating="AAA (ICRA)")]


def _run(**changes):
    request = {"deposit_type": "FD", "category": "Senior", "amount": 400000, "tenure_days": 730,
               "risk": "low", "bank_types": [], **changes}
    return match.run_match(request, BANKS, LIMITS, WEIGHTS)


def test_low_risk_keeps_only_scored_insured_banks():
    result = _run()
    assert [o["bank"] for o in result["options"]] == ["Scored Bank"]
    assert {d["bank"] for d in result["dropped"]} == {"Unscored Bank", "Finance Co"}


def test_high_risk_shows_uninsured_option_and_says_so():
    result = _run(risk="high")
    nbfc = next(o for o in result["options"] if o["bank"] == "Finance Co")
    assert nbfc["insured_share"] == 0 and nbfc["uninsured_amount"] == pytest.approx(nbfc["maturity_value"])


def test_bank_type_filter_is_a_gate():
    result = _run(risk="high", bank_types=["NBFC"])
    assert [o["bank"] for o in result["options"]] == ["Finance Co"]


def test_no_rate_for_category_is_dropped_with_a_reason():
    result = _run(category="General", risk="high")
    assert result["options"] == [] and all("No rate loaded" in d["reason"] for d in result["dropped"])


def test_split_plan_is_offered_above_the_cover():
    result = _run(amount=900000, risk="medium")
    plan = result["split_plan"]
    assert plan["needed"] and len(plan["parts"]) == 2
    assert all(p["maturity"] <= 500000 for p in plan["parts"])
