"""The assistant and the rate collector, tested without the internet.
The AI service is replaced by a stand-in that answers the way the real one does, so these tests prove the
agent loop, the tools and the safety rules. They do not prove how well the real model writes."""
import os
import tempfile

os.environ.setdefault("DATABASE_URL", "sqlite:///" + os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ["ADMIN_TOKEN"] = "test-admin-token-0001"
os.environ["COLLECT_EVERY_HOURS"] = "0"
for _k in ("ANTHROPIC_API_KEY", "GROQ_API_KEY", "AI_BASE_URL", "AI_API_KEY", "DEPOSITIQ_MODEL"):
    os.environ.pop(_k, None)

import pytest
from fastapi.testclient import TestClient

from app import agent
from app.db import SessionLocal
from app.agent_tools import agent_tools
from app.main import app
from collector import parse, run as collector

ADMIN = {"x-admin-token": "test-admin-token-0001"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def fake_service(script):
    """script: list of answers the stand-in gives, in order. Records what it was sent."""
    sent = []

    def post(payload):
        sent.append(payload)
        return script[len(sent) - 1]
    post.sent = sent
    return post


def tool_call(name, given, call_id="t1"):
    return {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": call_id, "name": name, "input": given}]}


def text(words):
    return {"stop_reason": "end_turn", "content": [{"type": "text", "text": words}]}


def test_agent_runs_the_search_tool_and_reports_what_it_applied(client):
    post = fake_service([tool_call("find_deposit_options", {"amount": 400000, "tenure_months": 28, "profile": "senior"}),
                         text("The closest match is RBL Bank. The choice is yours.")])
    with SessionLocal() as s:
        out = agent.run([{"role": "user", "content": "I am 65. 4 lakh for 28 months."}], agent_tools(s), post=post)
    assert out["steps"] == ["find_deposit_options"]
    assert out["applied"] == {"deposit_type": "FD", "profile": "senior", "amount": 400000.0, "months": 28, "place": None,
                              "risk": "low", "need_early": "no"}
    # the figures the model saw are the engine's own, the same the form shows
    seen = post.sent[1]["messages"][-1]["content"][0]["content"]
    form = client.post("/api/search", json={"deposit_type": "FD", "profile": "senior", "amount": 400000, "tenure_days": 852}).json()
    assert form["options"][0]["bank"] in seen and str(form["options"][0]["maturity_value"]) in seen
    assert "_applied" not in seen
    assert "never decide" in post.sent[0]["system"]


def test_agent_can_read_one_banks_figures_and_handles_an_unknown_bank():
    with SessionLocal() as s:
        tools = agent_tools(s)
        sbi = tools["get_bank_figures"]({"bank_name": "state bank of india"})
        assert sbi["health_score"] == 76 and sbi["health_band"] == "Strong" and len(sbi["figures"]) >= 5
        assert "error" in tools["get_bank_figures"]({"bank_name": "Bank of Nowhere"})
        assert tools["what_is_loaded"]({})["institutions"] == 31


def test_long_numbers_never_leave_the_server_but_amounts_do():
    post = fake_service([text("Please do not share that number.")])
    agent.run([{"role": "user", "content": "my account 123456789012 and card 4111 1111 1111 1111, put 400000 for 28 months"}], {}, post=post)
    sent = post.sent[0]["messages"][0]["content"]
    assert "123456789012" not in sent and "4111" not in sent and "400000 for 28 months" in sent


def test_a_bad_tool_input_goes_back_as_an_error_and_a_loop_is_stopped():
    with SessionLocal() as s:
        post = fake_service([tool_call("find_deposit_options", {"amount": 5, "tenure_months": 28, "profile": "senior"}), text("Please give an amount of 1,000 or more.")])
        out = agent.run([{"role": "user", "content": "5 rupees"}], agent_tools(s), post=post)
        assert post.sent[1]["messages"][-1]["content"][0]["is_error"] is True and out["applied"] is None
        with pytest.raises(agent.AgentError):
            agent.run([{"role": "user", "content": "x"}], agent_tools(s), post=lambda p: tool_call("what_is_loaded", {}))


def test_chat_is_off_without_a_key_and_checks_its_input(client):
    assert client.get("/api/meta").json()["assistant"] is False
    assert client.post("/api/chat", json={"messages": [{"role": "user", "content": "hello"}]}).status_code == 503
    assert client.post("/api/chat", json={"messages": [{"role": "assistant", "content": "hello"}]}).status_code == 422
    assert client.post("/api/chat", json={"messages": [{"role": "user", "content": "x" * 1501}]}).status_code == 422


PAGE = """<html><body><table><tr><td>menu</td></tr></table>
<table><tr><th>Tenure</th><th>General Public (% p.a.)</th><th>Senior Citizen (% p.a.)</th></tr>
<tr><td>7 days to 45 days</td><td>3.00%</td><td>3.50%</td></tr>
<tr><td>1 year to less than 2 years</td><td>6.60</td><td>7.10</td></tr>
<tr><td>2 years to less than 3 years</td><td>6.90</td><td>7.40</td></tr>
<tr><td>Special scheme</td><td>7.00</td><td>7.50</td></tr>
<tr><td>5 years 1 day to 10 years</td><td>n/a</td><td>7.00</td></tr></table></body></html>"""


def test_a_rate_page_is_read_into_rows_and_unclear_rows_are_skipped():
    rows = parse.rate_rows(PAGE)
    assert {"category": "General", "min_days": 365, "max_days": 729, "rate": 6.6, "wording": "1 year to less than 2 years"} in rows
    assert {"category": "Senior", "min_days": 1826, "max_days": 3650, "rate": 7.0, "wording": "5 years 1 day to 10 years"} in rows
    assert len(rows) == 7 and not any("Special" in r["wording"] for r in rows)
    assert parse.rate_rows("<p>Rates are in the PDF</p>") == []


def test_collected_changes_wait_for_approval_then_go_live_with_history(client):
    assert client.get("/api/admin/reviews").status_code == 401
    source = [{"bank": "State Bank of India", "deposit_type": "FD", "base_category": "General", "url": "https://example.test/rates"}]
    before = client.post("/api/search", json={"deposit_type": "FD", "profile": "senior", "amount": 100000, "tenure_days": 400, "risk": "high"}).json()
    old_rate = next(o for o in before["options"] if o["bank"] == "State Bank of India")["rate"]
    with SessionLocal() as s:
        first = collector.collect(s, source, fetcher=lambda url: PAGE)
        again = collector.collect(s, source, fetcher=lambda url: PAGE)
        failed = collector.collect(s, source, fetcher=lambda url: (_ for _ in ()).throw(TimeoutError()))
    assert first[0]["proposed"] > 0 and again[0]["proposed"] == 0 and failed[0]["result"] == "failed: TimeoutError"
    # nothing changed yet
    same = client.post("/api/search", json={"deposit_type": "FD", "profile": "senior", "amount": 100000, "tenure_days": 400, "risk": "high"}).json()
    assert next(o for o in same["options"] if o["bank"] == "State Bank of India")["rate"] == old_rate
    pending = client.get("/api/admin/reviews", headers=ADMIN).json()["pending"]
    pick = next(p for p in pending if p["new"]["category"] == "Senior" and p["new"]["min_days"] == 365)
    assert pick["new"]["rate"] == 7.1 and pick["new"]["source"] == "https://example.test/rates"
    other = next(p for p in pending if p["id"] != pick["id"])
    assert client.post(f"/api/admin/reviews/{other['id']}", json={"decision": "reject"}, headers=ADMIN).json()["decision"] == "rejected"
    assert client.post(f"/api/admin/reviews/{pick['id']}", json={"decision": "approve"}, headers=ADMIN).json()["decision"] == "approved"
    assert client.post(f"/api/admin/reviews/{pick['id']}", json={"decision": "approve"}, headers=ADMIN).status_code == 409
    after = client.post("/api/search", json={"deposit_type": "FD", "profile": "senior", "amount": 100000, "tenure_days": 400, "risk": "high"}).json()
    sbi = next(o for o in after["options"] if o["bank"] == "State Bank of India")
    assert sbi["rate"] == 7.1 and sbi["rate_source"] == "https://example.test/rates" and sbi["confirm_with_bank"] is False


def test_groq_format_round_trip_keeps_tool_calls_and_results():
    payload = {"model": "m", "max_tokens": 700, "system": "S", "tools": agent.TOOLS, "messages": [
        {"role": "user", "content": "4 lakh for 2 years"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "find_deposit_options", "input": {"amount": 400000}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "{\"ok\": true}"}]}]}
    out = agent.to_openai(payload)
    assert [m["role"] for m in out["messages"]] == ["system", "user", "assistant", "tool"]
    assert out["messages"][2]["tool_calls"][0]["function"] == {"name": "find_deposit_options", "arguments": "{\"amount\": 400000}"}
    assert out["messages"][3] == {"role": "tool", "tool_call_id": "c1", "content": "{\"ok\": true}"}
    assert out["tools"][0]["function"]["parameters"]["required"] == ["amount", "tenure_months", "profile"]
    back = agent.from_openai({"choices": [{"message": {"content": None, "tool_calls": [
        {"id": "c9", "type": "function", "function": {"name": "what_is_loaded", "arguments": "{}"}}]}}]})
    assert back == {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "c9", "name": "what_is_loaded", "input": {}}]}
    assert agent.from_openai({"choices": [{"message": {"content": "Hello"}}]}) == {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Hello"}]}
    broken = agent.from_openai({"choices": [{"message": {"tool_calls": [{"id": "x", "function": {"name": "what_is_loaded", "arguments": "{not json"}}]}}]})
    assert broken["content"][0]["input"] == {}


def test_the_key_in_env_picks_the_service(monkeypatch):
    assert agent.provider() is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a-test")
    assert agent.provider()["kind"] == "anthropic"
    monkeypatch.setenv("GROQ_API_KEY", "g-test")
    use = agent.provider()
    assert use["kind"] == "openai" and use["url"] == agent.GROQ_URL and use["model"] == "openai/gpt-oss-120b" and use["others"] == ["openai/gpt-oss-20b"]


def test_groq_free_limit_gives_a_plain_message(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g-test")
    monkeypatch.setattr(agent.httpx, "post", lambda *a, **k: type("R", (), {"status_code": 429})())
    with pytest.raises(agent.AgentError, match="free limit"):
        agent.run([{"role": "user", "content": "hi"}], {})


def test_a_retired_model_name_falls_back_to_the_next_one_then_gives_a_plain_message(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g-test")
    tried = []

    def post(url, json, **kw):
        tried.append(json["model"])
        ok = json["model"] == "openai/gpt-oss-20b"
        return type("R", (), {"status_code": 200 if ok else 404, "json": lambda self: {"choices": [{"message": {"content": "Hello"}}]}})()
    monkeypatch.setattr(agent.httpx, "post", post)
    assert agent.run([{"role": "user", "content": "hi"}], {})["reply"] == "Hello"
    assert tried == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    monkeypatch.setenv("DEPOSITIQ_MODEL", "gone-model")
    monkeypatch.setattr(agent.httpx, "post", lambda *a, **k: type("R", (), {"status_code": 404})())
    with pytest.raises(agent.AgentError, match="DEPOSITIQ_MODEL"):
        agent.run([{"role": "user", "content": "hi"}], {})


def test_the_assistant_is_told_what_the_page_is_showing():
    page = {"deposit_type": "FD", "profile": "senior", "amount": 400000, "tenure_months": 28, "risk": "low", "need_early": "no"}
    post = fake_service([text("ok")])
    agent.run([{"role": "user", "content": "why this one?"}], {}, post=post, page=page)
    assert '"tenure_months": 28' in post.sent[0]["system"] and "PAGE CONTEXT" in post.sent[0]["system"]
    post = fake_service([text("ok")])
    agent.run([{"role": "user", "content": "hello"}], {}, post=post)
    assert "PAGE CONTEXT" not in post.sent[0]["system"]


def test_page_context_explains_a_change_from_senior_to_individual(client):
    """The case from real use: senior showed RBL Bank, individual shows HDFC Bank, and the person asks why."""
    from app.agent_tools import page_context
    from app.schemas import PageNow
    senior = dict(deposit_type="FD", profile="senior", amount=400000, tenure_months=28, risk="low", need_early="no")
    page = PageNow(**{**senior, "profile": "individual"}, previous=PageNow(**senior))
    with SessionLocal() as s:
        ctx = page_context(page, s)
    form = client.post("/api/search", json={"deposit_type": "FD", "profile": "individual", "amount": 400000, "tenure_days": 852}).json()
    assert ctx["closest_match"]["bank"] == form["options"][0]["bank"]      # ICICI Bank since 28 Dec, HDFC Bank before
    assert ctx["ranked_options"][0]["get_back_rupees"] == form["options"][0]["maturity_value"]
    assert ctx["what_the_person_changed"] == ["Who is depositing: Senior citizen -> Individual"]
    assert ctx["closest_match_before_the_change"]["bank"] == "RBL Bank"
    assert "RBL Bank is not in the list now" in ctx["where_that_bank_is_now"] and "No rate loaded" in ctx["where_that_bank_is_now"]
    # and when the earlier bank is still listed, its new rank is given
    low = dict(deposit_type="FD", profile="senior", amount=400000, tenure_months=28, risk="low", need_early="no")
    with SessionLocal() as s:
        moved = page_context(PageNow(**{**low, "risk": "high"}, previous=PageNow(**low)), s)
    assert "RBL Bank is now ranked" in moved["where_that_bank_is_now"]
    body = {"messages": [{"role": "user", "content": "why hdfc now?"}], "page": {**senior, "profile": "individual", "previous": senior}}
    assert client.post("/api/chat", json=body).status_code == 503      # accepted and checked; off only because no key is set
    assert client.post("/api/chat", json={**body, "page": {**senior, "amount": 5}}).status_code == 422


def test_assistant_sees_the_same_ranking_as_the_page_when_latur_is_chosen(client):
    """Real case, 28 Dec: the page showed IDBI Bank first for Latur, but the assistant ranked all of India and called it third."""
    base = {"deposit_type": "FD", "profile": "senior", "amount": 400000, "tenure_months": 28, "risk": "low", "need_early": "no"}
    form = client.post("/api/search", json={"deposit_type": "FD", "profile": "senior", "amount": 400000, "tenure_days": 852,
                                            "risk": "low", "pin_code": "413512"}).json()
    assert form["inputs"]["place"] == "Latur"
    from app.agent_tools import page_context
    from app.db import SessionLocal
    from app.schemas import PageNow
    with SessionLocal() as session:
        latur = page_context(PageNow(**base, place="Latur"), session)
        india = page_context(PageNow(**base), session)
    assert latur["closest_match"]["bank"] == form["options"][0]["bank"]
    assert "Latur" in latur["answers_given"]["Where"] and india["answers_given"]["Where"] == "All of India"
    assert latur["closest_match"]["bank"] != india["closest_match"]["bank"]
