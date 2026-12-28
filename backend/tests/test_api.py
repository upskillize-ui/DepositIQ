"""End-to-end tests: real seed data, real database, real HTTP calls."""
import os
import tempfile

os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["COLLECT_EVERY_HOURS"] = "0"
os.environ.pop("ANTHROPIC_API_KEY", None); os.environ.pop("GROQ_API_KEY", None)

import pytest
from fastapi.testclient import TestClient

from app.config import DISCLAIMER
from app.main import app

BASE = {"deposit_type": "FD", "profile": "senior", "amount": 400000, "tenure_days": 852, "risk": "low"}
BANNED = ("guaranteed", "risk-free", "you must", "you should", "best for you")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def post(client, **changes):
    return client.post("/api/search", json={**BASE, **changes})


def test_health_and_home_page(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    page = client.get("/")
    assert page.status_code == 200 and "DepositIQ" in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]


def test_seed_loaded_every_row(client):
    meta = client.get("/api/meta").json()
    assert meta["institutions"] == 37 and meta["rate_slabs"] == 401
    assert meta["places"][0]["name"] == "Latur" and meta["places"][0]["institutions"] == 15
    assert "413512" in meta["places"][0]["pin_codes"]
    assert all(d["has_rates"] for d in meta["deposit_types"]) and len(meta["deposit_types"]) == 8     # every listed type gives results
    coverage = {(c["deposit_type"], c["category"]): (c["institutions"], c["slabs"]) for c in meta["coverage"]}
    assert coverage[("FD", "Senior")] == (28, 173) and coverage[("FD", "General")] == (15, 100) and coverage[("NRE", "NRI")] == (6, 42)
    assert all(coverage[(kind, who)][0] >= 5 for kind in ("TaxFD", "Savings", "Company") for who in ("General", "Senior"))


@pytest.mark.parametrize("profile", ["individual", "senior", "nri", "minor", "joint", "huf", "business", "trust"])
def test_every_kind_of_depositor_has_at_least_five_institutions(client, profile):
    for risk in ("low", "medium", "high"):
        assert len(post(client, profile=profile, risk=risk).json()["options"]) >= 5, (profile, risk)
    body = post(client, profile=profile, risk="high").json()
    assert all(o["rate_source"] and o["rates_effective"] for o in body["options"])


def test_nri_is_shown_nre_deposits(client):
    body = post(client, profile="nri", risk="high").json()
    assert body["inputs"]["deposit_type"] == "NRE" and body["inputs"]["category"] == "NRI"
    federal = next(o for o in body["options"] if o["bank"] == "Federal Bank")
    assert federal["rate"] == 6.95 and federal["rates_effective"] == "19 Dec 2026"   # 852 days: 2 to <3 years


def test_general_and_senior_rates_differ_and_carry_their_own_source(client):
    general = {o["bank"]: o for o in post(client, profile="individual", risk="high").json()["options"]}
    senior = {o["bank"]: o for o in post(client, risk="high").json()["options"]}
    assert general["State Bank of India"]["rate"] == 6.65 and senior["State Bank of India"]["rate"] == 7.15
    assert "finfod" in general["State Bank of India"]["rate_source"]
    assert "outlookmoney" in senior["State Bank of India"]["rate_source"]


def test_highlighted_result_uses_only_engine_figures(client):
    body = post(client).json()
    top, summary = body["options"][0], body["summary"]
    assert summary["bank"] == top["bank"] and summary["maturity_value"] == top["maturity_value"]
    from app.explain import inr
    assert inr(top["maturity_value"]) in summary["result"] and inr(top["interest"]) in summary["interest"]
    assert len(summary["reasons"]) == 3 and summary["second"]["bank"] == body["options"][1]["bank"]
    assert inr(1234567) == "\u20b912,34,567" and inr(400000) == "\u20b94,00,000" and inr(999) == "\u20b9999"
    big = post(client, amount=1000000).json()["summary"]
    assert big["split"]["fully_insured"] and "split it across 3 banks" in big["split"]["text"]
    assert post(client, deposit_type="Savings", bank_types=["Payments"]).json()["summary"] is None      # no rate loaded for that pick


def test_health_colour_and_metric_rows(client):
    by_bank = {o["bank"]: o for o in post(client, risk="high").json()["options"]}
    assert by_bank["HDFC Bank"]["health"] == "strong" and by_bank["State Bank of India"]["health"] == "strong"
    assert by_bank["Kotak Mahindra Bank"]["health"] == "unknown" and by_bank["Shriram Finance"]["health"] == "unknown"
    crar = next(m for m in by_bank["HDFC Bank"]["metrics"] if m["key"] == "crar")
    assert (crar["value"], crar["worst_at"], crar["ideal_at"], crar["score"]) == (18.9, 11.5, 19.5, 92)
    pcr = next(m for m in by_bank["IDBI Bank"]["metrics"] if m["key"] == "pcr")
    assert pcr["score"] is None and "Incl. write-offs" in pcr["note"]


def test_pin_code_is_checked_and_not_used_for_anything_yet(client):
    ok = post(client, channel="branch", pin_code="560001").json()
    assert any("not saved" in n and "branch locations are not loaded" in n for n in ok["notes"])
    assert any("not saved" in n for n in post(client, pin_code="560001").json()["notes"])   # online too
    for bad in ("56001", "060001", "56000a", "5600011"):
        assert post(client, channel="branch", pin_code=bad).status_code == 422


def test_journey_senior_fixed_deposit(client):
    body = post(client).json()
    assert body["disclaimer"] == DISCLAIMER
    assert len(body["options"]) >= 2                       # always at least two options
    by_bank = {o["bank"]: o for o in body["options"]}
    hdfc = by_bank["HDFC Bank"]                            # 852 days falls in "2 yrs 1 day to 3 yrs"
    assert hdfc["rate"] == 7.5 and hdfc["effective_yield"] == 7.71 and hdfc["stability"]["score"] == 77
    assert hdfc["maturity_value"] == round(400000 * (1 + 0.075 / 4) ** (4 * 852 / 365))
    assert by_bank["State Bank of India"]["stability"]["score"] == 76
    assert by_bank["AU Small Finance Bank"]["rate"] == 8.1
    assert all(o["insured"] and o["rate_source"] and o["rates_effective"] for o in body["options"])
    assert "Shriram Finance" not in by_bank and "Kotak Mahindra Bank" not in by_bank


def test_every_figure_traces_to_the_seed_file(client):
    import csv
    from pathlib import Path
    seed = list(csv.DictReader(open(Path(__file__).parent.parent / "data/seed/rate_slabs.csv", encoding="utf-8")))
    for option in post(client, risk="high").json()["options"]:
        assert any(r["bank"] == option["bank"] and float(r["rate"]) == option["rate"]
                   and int(r["min_days"]) <= 852 <= int(r["max_days"]) for r in seed)


def test_journey_above_the_insurance_cover_is_split(client):
    body = post(client, amount=1000000).json()
    plan = body["split_plan"]
    assert plan["needed"] and plan["fully_insured"]
    assert sum(p["principal"] for p in plan["parts"]) == 1000000
    assert all(p["maturity"] <= 500000 for p in plan["parts"])
    assert body["options"][0]["uninsured_amount"] > 0


def test_journey_high_risk_shows_the_uninsured_company_deposit(client):
    body = post(client, risk="high").json()
    nbfc = next(o for o in body["options"] if o["bank"] == "Shriram Finance")
    assert nbfc["insured"] is False and nbfc["insured_share_pct"] == 0 and nbfc["stability"]["score"] is None


def test_journey_bank_type_filter(client):
    body = post(client, bank_types=["Public sector"]).json()
    assert body["options"] and {o["bank_type"] for o in body["options"]} == {"Public sector"}


def test_journey_grameena_bank_from_medium_risk(client):
    low = post(client, bank_types=["Regional rural"]).json()
    assert low["options"] == []
    reason = next(d["reason"] for d in low["dropped"] if d["bank"] == "Telangana Grameena Bank")
    assert "not published" in reason.lower()
    medium = post(client, bank_types=["Regional rural"], risk="medium").json()
    assert sorted(o["bank"] for o in medium["options"]) == ["Maharashtra Gramin Bank", "Telangana Grameena Bank"]
    assert all(o["confirm_with_bank"] is True for o in medium["options"])


def test_journey_no_data_for_this_request_is_said_plainly(client):
    for gone in ("FCNR", "Bulk", "Company"):            # removed on 28 Dec 2026: they gave no suggestions on the default answers
        assert client.post("/api/search", json={**BASE, "deposit_type": gone}).status_code == 422
    kinds = [t["code"] for t in client.get("/api/meta").json()["deposit_types"]]
    assert kinds == ["FD", "TaxFD", "RD", "Savings", "Current", "Flexi", "NRE", "NRO"]
    payments = post(client, deposit_type="Savings", bank_types=["Payments"]).json()
    assert payments["options"] == []


def test_maturity_date_is_converted_to_days(client):
    from datetime import date, timedelta
    target = date.today() + timedelta(days=500)
    body = client.post("/api/search", json={"deposit_type": "FD", "profile": "senior", "amount": 200000,
                                            "maturity_date": target.isoformat()}).json()
    assert body["inputs"]["tenure_days"] == 500


def test_wording_is_suggest_only(client):
    text = str(post(client, amount=1000000, risk="high", need_early="yes").json()).lower()
    assert not any(word in text for word in BANNED)


@pytest.mark.parametrize("bad", [{"amount": -5}, {"amount": "lots"}, {"risk": "extreme"}, {"tenure_days": 99999},
                                 {"bank_types": ["Moon bank"]}, {"deposit_type": "Gold"}, {"surprise": 1},
                                 {"tenure_days": None}])
def test_bad_input_is_rejected(client, bad):
    assert post(client, **bad).status_code == 422


def test_bank_detail_and_unknown_bank(client):
    bank = client.get("/api/banks/6").json()
    assert bank["bank"] == "HDFC Bank" and bank["ratios"]["crar"] == 18.9 and len(bank["slabs"]) == 31
    assert client.get("/api/banks/9999").status_code == 404


def test_feedback_masks_long_numbers(client):
    from app import models as m
    from app.db import SessionLocal
    sent = client.post("/api/feedback", json={"bank_id": 6, "message": "Rate is wrong. My account 1234 5678 9012 3456"})
    assert sent.status_code == 201
    with SessionLocal() as session:
        saved = session.query(m.Feedback).order_by(m.Feedback.created_at.desc()).first().message
    assert "3456" not in saved and "[number removed]" in saved


def test_guest_search_saves_nothing(client):
    from app import models as m
    from app.db import SessionLocal
    post(client)
    with SessionLocal() as session:
        assert session.query(m.Search).count() == 0 and session.query(m.Suggestion).count() == 0


def test_pages_are_never_served_from_an_old_browser_copy(client):
    assert client.get("/").headers["cache-control"] == "no-cache"
    assert client.get("/app.js").headers["cache-control"] == "no-cache"


def test_latur_filter_keeps_only_banks_confirmed_there(client):
    everywhere = post(client, risk="high").json()
    latur = post(client, risk="high", place="Latur").json()
    names = {o["bank"] for o in latur["options"]}
    assert names and names < {o["bank"] for o in everywhere["options"]}
    assert {"Bank of Maharashtra", "State Bank of India", "Latur District Central Co-operative Bank",
            "Siddheshwar Sahakari Bank Latur", "Maharashtra Gramin Bank"} <= names
    assert "RBL Bank" not in names
    assert any(d["bank"] == "RBL Bank" and d["reason"] == "No branch confirmed in Latur" for d in latur["dropped"])
    # banks confirmed in Latur whose rates could not be verified are left out with the reason, never guessed
    assert any(d["bank"] == "Bank of India" and "No rate loaded" in d["reason"] for d in latur["dropped"])
    assert post(client, place="Pune").status_code == 422


def test_local_latur_banks_show_only_from_medium_risk_and_carry_their_own_rates(client):
    low = {o["bank"] for o in post(client, place="Latur").json()["options"]}
    assert "Latur District Central Co-operative Bank" not in low and "Bank of Maharashtra" in low
    medium = post(client, place="Latur", risk="medium", tenure_days=400).json()
    ldcc = next(o for o in medium["options"] if o["bank"] == "Latur District Central Co-operative Bank")
    assert ldcc["rate"] == 8.25 and ldcc["rates_effective"] == "1 Feb 2023" and ldcc["confirm_with_bank"] is True
    general = post(client, place="Latur", risk="medium", tenure_days=400, profile="individual").json()
    assert next(o for o in general["options"] if o["bank"] == "Latur District Central Co-operative Bank")["rate"] == 7.25
    bom = next(o for o in general["options"] if o["bank"] == "Bank of Maharashtra")
    assert bom["rate"] == 6.15 and bom["rate_source"] == "https://bankofmaharashtra.bank.in/domestic-term-deposits"
    yesh = next(o for o in general["options"] if o["bank"] == "Yeshwant Nagari Sahakari Bank Latur")
    assert yesh["rates_effective"] == "Date not stated" and yesh["confirm_with_bank"] is True
    # the unclear 2 to 3 year row was not loaded, so that bank is absent there instead of guessed
    gap = post(client, place="Latur", risk="medium", tenure_days=900, profile="individual").json()
    assert "Yeshwant Nagari Sahakari Bank Latur" not in {o["bank"] for o in gap["options"]}


def test_figures_show_fifteen_ratios_and_extra_ones_never_change_the_score(client):
    body = post(client, risk="high", place="Latur", profile="individual", tenure_days=400).json()
    bom = next(o for o in body["options"] if o["bank"] == "Bank of Maharashtra")
    assert len(bom["metrics"]) == 15
    loaded = {m["key"]: m for m in bom["metrics"] if m["value"] is not None}
    assert len(loaded) >= 10 and loaded["cet1"]["value"] == 15.61 and loaded["cost_income"]["value"] == 33.73
    assert loaded["roe"]["score"] is None and loaded["roe"]["position"] == 100 and loaded["roe"]["note"] == "For information"
    assert loaded["cd_ratio"]["lower_is_better"] is True and 0 <= loaded["cd_ratio"]["position"] <= 100
    sbi = next(o for o in body["options"] if o["bank"] == "State Bank of India")
    assert sbi["stability"]["score"] == 76                  # 68 before its LCR was loaded on 28 Dec; the nine extra ratios add nothing
    assert sum(1 for m in sbi["metrics"] if m["value"] is not None) >= 10
    hdfc = next(o for o in body["options"] if o["bank"] == "HDFC Bank")
    assert sum(1 for m in hdfc["metrics"] if m["value"] is not None) >= 10


def test_a_latur_pin_code_switches_on_the_latur_filter(client):
    by_pin = post(client, risk="high", pin_code="413512").json()
    by_place = post(client, risk="high", place="Latur").json()
    assert [o["bank"] for o in by_pin["options"]] == [o["bank"] for o in by_place["options"]]
    assert any("Latur district" in n and "not saved" in n for n in by_pin["notes"])
    assert any(d["reason"] == "No branch confirmed in Latur" for d in by_pin["dropped"])
    other = post(client, risk="high", pin_code="560001").json()         # a PIN code with no branch data keeps every bank
    assert len(other["options"]) > len(by_pin["options"])
    assert any("not loaded for this PIN code" in n for n in other["notes"])


def test_most_scored_banks_now_have_ten_or_more_ratios_and_scores_did_not_move(client):
    body = post(client, risk="high").json()
    counts = {o["bank"]: sum(1 for m in o["metrics"] if m["value"] is not None) for o in body["options"]}
    for name in ("RBL Bank", "Federal Bank", "Bank of Baroda", "DCB Bank", "Equitas Small Finance Bank"):
        assert counts[name] >= 10, (name, counts[name])
    assert sum(1 for n in counts.values() if n >= 10) >= 9
    scores = {o["bank"]: o["stability"]["score"] for o in body["options"] if o["stability"]}
    assert scores["State Bank of India"] == 76 and scores["HDFC Bank"] == 77 and scores["IDBI Bank"] == 87


def test_six_banks_have_every_figure_loaded_and_say_where_the_unverified_ones_came_from(client):
    body = post(client, risk="high").json()
    full = {o["bank"]: o for o in body["options"] if all(m["value"] is not None for m in o["metrics"])}
    for name in ("State Bank of India", "HDFC Bank", "Federal Bank", "Bank of Maharashtra"):
        assert name in full, name
        assert full[name]["notes"] and "nverified" in full[name]["notes"]
    latur = post(client, risk="high", place="Latur").json()
    complete = [o["bank"] for o in latur["options"] if all(m["value"] is not None for m in o["metrics"])]
    assert set(complete) == {"State Bank of India", "HDFC Bank", "Bank of Maharashtra", "Bank of Baroda", "Union Bank of India"}


def test_other_deposit_types_now_give_at_least_five_suggestions(client):
    tax = post(client, deposit_type="TaxFD", risk="high").json()
    assert len(tax["options"]) >= 5 and tax["inputs"]["tenure_days"] == 1826
    assert any("locked in for 5 years" in n for n in tax["notes"])
    hdfc_fd = next(o for o in post(client, risk="high", tenure_days=1826).json()["options"] if o["bank"] == "HDFC Bank")
    assert next(o for o in tax["options"] if o["bank"] == "HDFC Bank")["rate"] == hdfc_fd["rate"]     # the bank's own 5-year rate
    savings = post(client, deposit_type="Savings", risk="high").json()
    assert len(savings["options"]) >= 5 and savings["inputs"]["tenure_days"] == 365


def test_types_without_their_own_rates_show_the_fixed_deposit_rate_as_a_guide_and_say_so(client):
    fd = {o["bank"]: o["rate"] for o in post(client).json()["options"]}
    general = {o["bank"]: o["rate"] for o in post(client, profile="individual").json()["options"]}
    for kind in ("RD", "Flexi", "NRO"):
        body = post(client, deposit_type=kind).json()
        assert len(body["options"]) >= 5, kind
        assert {o["bank"]: o["rate"] for o in body["options"]} == (general if kind == "NRO" else fd)     # NRO uses the general public rate
        assert any("shown as a guide only" in n for n in body["notes"])
    assert any("monthly instalments" in n for n in post(client, deposit_type="RD").json()["notes"])
    current = post(client, deposit_type="Current").json()
    assert len(current["options"]) >= 5 and all(o["rate"] == 0 and o["interest"] == 0 for o in current["options"])
    assert any("compared on safety only" in n for n in current["notes"])
    assert all(o["bank_type"] != "NBFC" for o in post(client, deposit_type="Current", risk="high").json()["options"])
