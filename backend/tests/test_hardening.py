"""Hostile and broken input. Every case here once gave a wrong answer or a server error."""
import json
import os
import tempfile

os.environ.setdefault("DATABASE_URL", "sqlite:///" + os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ["COLLECT_EVERY_HOURS"] = "0"
os.environ["ADMIN_TOKEN"] = "test-admin-token-0001"

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config, security
from app.agent_tools import agent_tools
from app.db import SessionLocal
from app.main import app
from collector import run as collector

BASE = {"deposit_type": "FD", "profile": "senior", "amount": 400000, "tenure_days": 852}
PAGE = {"deposit_type": "FD", "profile": "senior", "amount": 400000, "tenure_months": 24, "risk": "low", "need_early": "no"}
JSON = {"content-type": "application/json"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture(autouse=True)
def fresh_limits():
    security._hits.clear(); security._chat_hits.clear()


def raw(client, text):
    return client.post("/api/search", content=text, headers=JSON)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e999", "-5", "999", "1000000001", '"abc"', "null"])
def test_a_bad_amount_is_refused_cleanly(client, value):
    answer = raw(client, '{"deposit_type":"FD","profile":"senior","tenure_days":852,"amount":%s}' % value)
    assert answer.status_code == 422 and "input" not in json.dumps(answer.json())


@pytest.mark.parametrize("held", ['{"1": -900000000}', '{"1": NaN}', '{"1": Infinity}', '{"abc": 5}', '{"1": 1e12}', '{"-1": 5}'])
def test_bad_holdings_are_refused(client, held):
    """A negative holding once made a 20 lakh deposit at one bank look fully insured."""
    answer = raw(client, json.dumps({**BASE, "amount": 2000000})[:-1] + ', "holdings": %s}' % held)
    assert answer.status_code == 422


def test_real_holdings_shrink_the_insured_room(client):
    plain = client.post("/api/search", json={**BASE}).json()
    top = plain["options"][0]
    held = client.post("/api/search", json={**BASE, "holdings": {str(top["bank_id"]): 300000}}).json()
    same = next(o for o in held["options"] if o["bank_id"] == top["bank_id"])
    assert top["insured_share_pct"] == 100 and same["insured_share_pct"] < 100
    for part in held["split_plan"]["parts"]:
        assert part["maturity"] <= 500000


def test_no_split_part_ever_goes_above_the_cover(client):
    for amount in (500001, 1234567, 20000000, 1000000000):
        plan = client.post("/api/search", json={**BASE, "amount": amount}).json()["split_plan"]
        assert all(0 < p["maturity"] <= 500000 for p in plan["parts"])
        assert abs(sum(p["principal"] for p in plan["parts"]) + plan["unplaced"] - amount) <= 1
        assert plan["fully_insured"] == (plan["unplaced"] == 0)


def test_unknown_fields_wrong_types_and_broken_json_are_refused(client):
    assert client.post("/api/search", json={**BASE, "is_admin": True}).status_code == 422
    assert client.post("/api/search", json={**BASE, "bank_types": ["x" * 61]}).status_code == 422
    assert client.post("/api/search", json={**BASE, "pin_code": "41351a"}).status_code == 422
    assert raw(client, "{not json").status_code == 422
    assert raw(client, "[]").status_code == 422
    assert client.get("/api/banks/abc").status_code == 422
    assert client.get("/api/banks/99999999999999999999999").status_code in (404, 422)


def test_an_oversized_request_is_refused(client):
    assert raw(client, json.dumps({**BASE, "junk": "x" * 300000})).status_code == 413


def test_nested_page_history_cannot_crash_the_chat(client):
    deep = dict(PAGE, previous=dict(PAGE, previous=dict(PAGE)))
    answer = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}], "page": deep})
    assert answer.status_code == 422
    one = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}], "page": dict(PAGE, previous=dict(PAGE))})
    assert one.status_code in (200, 502, 503)          # accepted; 503 only because no AI key is set in tests


def test_a_long_earlier_reply_does_not_block_the_next_question(client):
    turns = [{"role": "user", "content": "first"}, {"role": "assistant", "content": "a" * 6000}, {"role": "user", "content": "next"}]
    assert client.post("/api/chat", json={"messages": turns}).status_code != 422
    turns[-1]["content"] = "q" * 1501
    assert client.post("/api/chat", json={"messages": turns}).status_code == 422


def test_admin_token_with_odd_characters_is_refused_not_crashed(client):
    for token in (("é" * 20).encode("latin-1"), b"\xff\xfe" * 10, b"", b"test-admin-token-000"):
        assert client.get("/api/admin/reviews", headers={"x-admin-token": token}).status_code == 401
    assert client.get("/api/admin/reviews").status_code == 401
    assert client.post("/api/admin/collect").status_code == 401
    assert client.post("/api/admin/reviews/1", json={"decision": "approve"}).status_code == 401
    assert client.get("/api/admin/reviews", headers={"x-admin-token": "test-admin-token-0001"}).status_code == 200


def test_api_pages_that_list_every_address_are_off(client):
    assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404
    assert client.get("/redoc").status_code == 404


def test_private_files_are_never_served(client):
    for path in ("/.env", "/..%2f.env", "/%2e%2e/.env", "/../app/main.py", "/depositiq.db", "/..%2fdepositiq.db", "/%2e%2e%2fdata/sources.csv"):
        assert client.get(path).status_code == 404


def test_request_limit_per_visitor_and_limiter_memory(client):
    codes = [client.get("/api/health").status_code for _ in range(config.RATE_LIMIT + 5)]
    assert codes.count(200) == config.RATE_LIMIT and codes.count(429) == 5
    security._hits.clear()
    for n in range(config.MAX_TRACKED + 50):                  # many idle visitors must not pile up for ever
        security._hits[f"old-{n}"]
    assert security._allow(security._hits, "new", 1e9, config.RATE_LIMIT)
    assert len(security._hits) == 1


def test_real_visitor_is_found_behind_a_hosts_web_server(client, monkeypatch):
    """A visitor can add fake addresses on the left of X-Forwarded-For, never on the right."""
    def codes(headers_for):
        security._hits.clear()
        return [client.get("/api/health", headers=headers_for(n)).status_code for n in range(config.RATE_LIMIT + 5)]
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    assert codes(lambda n: {"x-forwarded-for": f"9.9.9.{n % 250}, 5.5.5.5"}).count(429) == 5      # faking does not help
    assert codes(lambda n: {"x-forwarded-for": f"6.6.{n // 200}.{n % 200}"}).count(429) == 0       # real visitors differ
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    assert codes(lambda n: {"x-forwarded-for": f"1.1.1.{n % 250}, 5.5.5.5, 10.0.0.1"}).count(429) == 5
    monkeypatch.delenv("TRUSTED_PROXY_HOPS")
    monkeypatch.setenv("CLIENT_IP_HEADER", "CF-Connecting-IP")
    assert codes(lambda n: {"cf-connecting-ip": "7.7.7.7", "x-forwarded-for": f"9.9.9.{n % 250}"}).count(429) == 5
    assert codes(lambda n: {"cf-connecting-ip": f"8.8.{n // 200}.{n % 200}"}).count(429) == 0
    monkeypatch.delenv("CLIENT_IP_HEADER")
    assert codes(lambda n: {"x-forwarded-for": f"9.9.9.{n % 250}"}).count(429) == 5                # no setting: headers are ignored


def test_https_only_header_is_sent_behind_a_hosts_web_server(client):
    assert "strict-transport-security" in client.get("/", headers={"x-forwarded-proto": "https"}).headers
    assert "strict-transport-security" not in client.get("/").headers


def test_a_hosts_database_address_is_understood():
    from app.db import _address
    assert _address("postgres://u:p@h:5432/d") == "postgresql+psycopg://u:p@h:5432/d"
    assert _address("postgresql://u:p@h/d") == "postgresql+psycopg://u:p@h/d"
    assert _address("postgresql+psycopg://u:p@h/d") == "postgresql+psycopg://u:p@h/d"
    assert _address(None).startswith("sqlite:///") and _address("").endswith("depositiq.db")


def test_coverage_order_is_the_same_every_time(client):
    coverage = client.get("/api/meta").json()["coverage"]
    assert coverage == sorted(coverage, key=lambda c: (c["deposit_type"], c["category"]))


def test_assistant_search_tells_the_page_the_place_it_used(client):
    with SessionLocal() as s:
        out = agent_tools(s)["find_deposit_options"]({"amount": 300000, "tenure_months": 6, "profile": "senior", "place": "latur"})
    assert out["_applied"]["place"] == "Latur" and out["_applied"]["months"] == 6


# ---------------------------------------------------------------- the collector's download
def _client_with(handler):
    real = httpx.Client
    return lambda **kw: real(transport=httpx.MockTransport(handler), **kw)


def test_collector_stops_a_huge_page_while_downloading(monkeypatch):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="")
        return httpx.Response(200, content=b"x" * (collector.MAX_BYTES + 10))
    monkeypatch.setattr(collector.httpx, "Client", _client_with(handler))
    with pytest.raises(ValueError, match="too large"):
        collector.fetch("https://bank.example/rates")


def test_collector_refuses_a_redirect_off_https_and_plain_http(monkeypatch):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="")
        if request.url.scheme == "https":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})
        reached.append(str(request.url))
        return httpx.Response(200, text="secret")
    reached = []
    monkeypatch.setattr(collector.httpx, "Client", _client_with(handler))
    with pytest.raises(ValueError, match="https"):
        collector.fetch("https://bank.example/rates")
    with pytest.raises(ValueError, match="https"):
        collector.fetch("http://bank.example/rates")
    assert reached == []                 # the non-https address was never contacted


def test_collector_reads_a_normal_page_and_obeys_robots(monkeypatch):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        return httpx.Response(200, text="<table><tr><th>Tenure</th><th>Rate</th></tr></table>")
    monkeypatch.setattr(collector.httpx, "Client", _client_with(handler))
    assert "<table>" in collector.fetch("https://bank.example/rates")
    with pytest.raises(PermissionError):
        collector.fetch("https://bank.example/private/rates")
