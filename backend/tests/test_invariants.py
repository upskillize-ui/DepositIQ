"""Rules that must hold for every search, checked across many combinations of answers.

Each figure is worked out again here from the bank's own loaded rates, so a wrong figure cannot pass
just because the engine and the API agree with each other.
"""
import itertools
import json
import math
import os
import tempfile

os.environ.setdefault("DATABASE_URL", "sqlite:///" + os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ["COLLECT_EVERY_HOURS"] = "0"

import pytest
from fastapi.testclient import TestClient

from app import security
from app.main import app

COVER = 500000
AMOUNTS = [1000, 430000, 500000, 500001, 1234567, 1000000000]
TENURES = [7, 364, 365, 444, 852, 1826, 3650]
KINDS = ["FD", "TaxFD", "RD", "Savings", "Current", "Flexi", "NRE", "NRO"]
CASES = [(d, p, r, place) for d, p in [(k, "senior") for k in KINDS] + [("FD", "individual"), ("FD", "nri"), ("RD", "business"), ("NRO", "nri")]
         for r in ("low", "medium", "high") for place in (None, "Latur")]
GUIDE_RATE = {"RD", "Flexi", "NRO"}        # shown with the bank's fixed deposit rate until their own rates are loaded


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def banks(client):
    cache = {}

    def get(bank_id):
        if bank_id not in cache:
            security._hits.clear()
            cache[bank_id] = client.get(f"/api/banks/{bank_id}").json()
        return cache[bank_id]
    return get


def _numbers(value):
    if isinstance(value, float):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _numbers(v)
    elif isinstance(value, list):
        for v in value:
            yield from _numbers(v)


@pytest.mark.parametrize("deposit_type,profile,risk,place", CASES)
def test_every_search_obeys_the_rules(client, banks, deposit_type, profile, risk, place):
    total = client.get("/api/meta").json()["institutions"]
    for amount, days in itertools.product(AMOUNTS, TENURES):
        security._hits.clear()
        said = {"deposit_type": deposit_type, "profile": profile, "risk": risk, "place": place, "amount": amount, "tenure_days": days}
        answer = client.post("/api/search", json=said)
        assert answer.status_code == 200, said
        found = answer.json()
        options, inputs, plan = found["options"], found["inputs"], found["split_plan"]
        assert all(math.isfinite(n) for n in _numbers(found)), said
        assert len(options) + len(found["dropped"]) == total, said                 # every bank is shown or explained
        assert [o["rank"] for o in options] == list(range(1, len(options) + 1)), said
        fit = [o["suitability"]["score"] for o in options]
        assert fit == sorted(fit, reverse=True), said
        length = inputs["tenure_days"]
        assert length == (1826 if deposit_type == "TaxFD" else 365 if deposit_type in ("Savings", "Current") else days), said
        for o in options:
            assert abs(o["maturity_value"] - amount * (1 + o["rate"] / 400) ** (4 * length / 365)) <= 1, said
            assert abs(o["interest"] - (o["maturity_value"] - amount)) <= 1, said
            assert 0 <= o["insured_share_pct"] <= 100, said
            if o["insured"]:
                assert abs(o["uninsured_amount"] - max(o["maturity_value"] - COVER, 0)) <= 2, said
            else:
                assert o["insured_share_pct"] == 0 and risk == "high", said
            if risk == "low" and o["tier"] == 1:
                assert o["stability"]["score"] >= 60, said
            if place:
                assert place in o["places"], said
            if inputs["deposit_type"] == "Current":                                # no interest; compared on safety only
                assert o["rate"] == 0 and o["interest"] == 0 and o["bank_type"] != "NBFC", said
                continue
            kind, who = inputs["deposit_type"], inputs["category"]
            if kind in GUIDE_RATE:
                kind, who = "FD", ("General" if who == "NRI" else who)
            fits = [s for s in banks(o["bank_id"])["slabs"]
                    if s["deposit_type"] == kind and s["category"] == who
                    and s["min_days"] <= length <= s["max_days"]
                    and (s["min_amount"] is None or amount >= s["min_amount"])
                    and (s["max_amount"] is None or amount <= s["max_amount"])]
            assert fits, said                                                      # the rate shown is a loaded rate
            narrowest = min(fits, key=lambda s: (s["max_days"] - s["min_days"], -s["rate"]))
            assert o["rate"] == narrowest["rate"], said
        assert abs(sum(p["principal"] for p in plan["parts"]) + plan["unplaced"] - amount) <= len(plan["parts"]) + 1, said
        assert all(0 < p["maturity"] <= COVER + 1 for p in plan["parts"]), said
        assert plan["fully_insured"] == (plan["unplaced"] == 0), said
        summary = found["summary"]
        assert bool(summary) == bool(options), said
        if summary:
            text = json.dumps(summary, ensure_ascii=False)
            assert summary["bank"] == options[0]["bank"], said
            assert not any(bad in text for bad in ("-₹", "None", "guaranteed", "you should", "You should")), text
