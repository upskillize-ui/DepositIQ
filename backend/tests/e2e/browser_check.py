"""Checks the real website in a real browser, on a desktop and a phone screen, with a stand-in AI service.

Not part of `python -m pytest`: it needs Chrome and Playwright (pip install playwright). To run it, open three windows
in the project folder:

  1.  python backend/tests/e2e/fake_ai.py
  2.  (set these first)  DATABASE_URL=sqlite:///./e2e.db  COLLECT_EVERY_HOURS=0  ADMIN_TOKEN=e2e-admin-token-12345
                         AI_BASE_URL=http://127.0.0.1:8012/v1  DEPOSITIQ_MODEL=fake      (no GROQ_API_KEY)
      python -m uvicorn app.main:app --app-dir backend --port 8011
  3.  python backend/tests/e2e/browser_check.py

It prints PASS or FAIL for each check and ends with RESULT.
"""
import os
import sys

from playwright.sync_api import sync_playwright

URL = os.environ.get("DEPOSITIQ_URL", "http://127.0.0.1:8011")
problems, notes = [], []
import time
def wait(page, expr, timeout=20000):
    end = time.time() + timeout / 1000
    while time.time() < end:
        if page.evaluate(expr): return
        time.sleep(0.15)
    raise TimeoutError(expr)
def check(ok, label, detail=""):
    print(("PASS " if ok else "FAIL ") + label + ((" :: " + str(detail)[:300]) if detail and not ok else ""))
    if not ok: problems.append(label)
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", args=["--no-sandbox"])
    for name, vp in (("desktop", {"width": 1366, "height": 850}), ("phone", {"width": 375, "height": 740})):
        ctx = b.new_context(viewport=vp); page = ctx.new_page()
        errs = []
        page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
        page.on("requestfailed", lambda r: errs.append("requestfailed: " + r.url) if "127.0.0.1" in r.url else None)
        page.on("response", lambda r: errs.append(f"http {r.status}: {r.url}") if r.status >= 400 and "127.0.0.1" in r.url and "/api/" not in r.url else None)
        page.goto(URL, wait_until="networkidle")
        check(page.locator("#options").is_hidden(), f"[{name}] results hidden before the button")
        page.click("#go"); page.wait_for_selector("#options-grid > *")
        cards = page.locator("#options-grid > *").count()
        check(cards > 0, f"[{name}] search shows option cards", cards)
        api = page.evaluate("""fetch('/api/search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({deposit_type:'FD',profile:'senior',amount:400000,tenure_days:Math.round(28*365/12),need_early:'no',risk:'low',bank_types:[],channel:'online'})}).then(r=>r.json())""")
        check(cards == len(api["options"]), f"[{name}] card count equals API options", (cards, len(api["options"])))
        head = page.inner_text("#headline-value")
        check(head.replace("₹","").replace(",","") == str(api["options"][0]["maturity_value"]), f"[{name}] headline equals API maturity", (head, api["options"][0]["maturity_value"]))
        check(api["options"][0]["bank"] in page.inner_text("#advice"), f"[{name}] closest match names rank 1 bank")
        over = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check(over <= 1, f"[{name}] no sideways scroll", over)
        # amount edge cases
        for val, should in (("432100", True), ("500", False), ("", False), ("99999999999", False), ("1000", True), ("1000000000", True)):
            page.fill("#amount-input", val); page.click("#go"); page.wait_for_timeout(500)
            valid = page.evaluate("document.getElementById('amount-input').checkValidity()")
            shown = page.evaluate("document.getElementById('summary-badge').textContent")
            if should:
                wait(page, "!document.getElementById('stale-hint') || document.getElementById('stale-hint').hidden")
                hv = page.inner_text("#headline-value")
                api2 = page.evaluate("(a)=>fetch('/api/search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({deposit_type:'FD',profile:'senior',amount:a,tenure_days:Math.round(28*365/12)})}).then(r=>r.json())", int(val))
                want = str(api2["options"][0]["maturity_value"]) if api2["options"] else "–"
                check(valid and hv.replace("₹","").replace(",","") == want, f"[{name}] amount {val} accepted and result matches", (valid, hv, want))
            else:
                check(not valid, f"[{name}] amount '{val}' is refused by the form", valid)
        page.fill("#amount-input", "400000")
        # every deposit type the page lists, with every kind of depositor, must give at least one option
        listed = page.evaluate("Array.from(document.getElementById('deposit-type').options).map(o => o.value)")
        check(listed == ["FD", "TaxFD", "RD", "Savings", "Current", "Flexi", "NRE", "NRO"], f"[{name}] the eight deposit types are listed", listed)
        empty = []
        for dt in listed:
            page.select_option("#deposit-type", dt)
            for pf in ["individual", "senior", "nri", "minor", "joint", "huf", "business", "trust"]:
                page.select_option("#profile", pf); page.click("#go")
                wait(page, "document.getElementById('stale-hint').hidden")
                page.wait_for_timeout(150)
                if page.locator("#options-grid > *").count() == 0: empty.append((dt, pf))
        check(not empty, f"[{name}] every listed type and depositor shows options", empty)
        page.select_option("#deposit-type", "FD"); page.select_option("#profile", "senior")
        for risk in ("Medium", "High", "Low"):
            page.click(f"#risk-chips button:has-text('{risk}')"); page.click("#go"); page.wait_for_timeout(300)
        # Latur pin
        page.fill("#pin-code", "413512"); page.click("#go"); page.wait_for_timeout(500)
        latur = page.evaluate("fetch('/api/search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({deposit_type:'FD',profile:'senior',amount:400000,tenure_days:Math.round(28*365/12),pin_code:'413512'})}).then(r=>r.json())")
        check(page.locator("#options-grid > *").count() == len(latur["options"]), f"[{name}] Latur PIN shows only Latur banks", (page.locator("#options-grid > *").count(), len(latur["options"])))
        page.fill("#pin-code", ""); page.click("#place-chips button:has-text('All of India')"); page.click("#go"); page.wait_for_timeout(400)
        # modal
        page.locator("#options-grid [data-open]").first.click(); page.wait_for_selector("#modal:not([hidden])")
        wait(page, "!document.getElementById('modal-slabs').textContent.includes('Loading')")
        check("Could not load" not in page.inner_text("#modal-slabs"), f"[{name}] bank details load in the pop-up")
        page.fill("#feedback-text", "The rate looks old. My card is 4111 1111 1111 1111"); page.locator("#feedback-form button[type=submit], #feedback-form button").first.click(); page.wait_for_timeout(500)
        check(page.inner_text("#feedback-status").strip() != "", f"[{name}] feedback gives a status", page.inner_text("#feedback-status"))
        page.keyboard.press("Escape"); page.wait_for_timeout(200)
        check(page.locator("#modal").is_hidden(), f"[{name}] Escape closes the pop-up")
        # theme
        page.click("#theme-toggle"); d1 = page.evaluate("document.documentElement.classList.contains('dark')")
        page.reload(wait_until="networkidle"); d2 = page.evaluate("document.documentElement.classList.contains('dark')")
        check(d1 == d2, f"[{name}] theme choice survives a reload")
        # chat end to end
        page.click("#chat-open"); page.fill("#chat-input", "I am 65 and have 4 lakh for 2 years"); page.press("#chat-input", "Enter")
        wait(page, "document.querySelectorAll('#chat-log .bubble').length >= 3 && !document.getElementById('chat-log').textContent.includes('Working on it')")
        reply = page.locator("#chat-log .bubble").last.inner_text()
        api3 = page.evaluate("fetch('/api/search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({deposit_type:'FD',profile:'senior',amount:400000,tenure_days:Math.round(24*365/12)})}).then(r=>r.json())")
        check(api3["options"][0]["bank"] in reply, f"[{name}] chat reply names the engine's rank 1 bank", reply)
        page.wait_for_timeout(600)
        check(api3["options"][0]["bank"] in page.inner_text("#advice") and "24 months" in page.inner_text("#tenure-display"), f"[{name}] page shows what the chat applied", page.inner_text("#tenure-display"))
        # chat: Latur + 6 months must show the same list on the page
        page.fill("#chat-input", "Only banks in Latur, 3 lakh for 6 months"); page.press("#chat-input", "Enter")
        wait(page, "document.querySelectorAll('#chat-log .bubble').length >= 5 && !document.getElementById('chat-log').textContent.includes('Working on it')")
        page.wait_for_timeout(700)
        api4 = page.evaluate("fetch('/api/search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({deposit_type:'FD',profile:'senior',amount:300000,tenure_days:Math.round(6*365/12),place:'Latur'})}).then(r=>r.json())")
        check("6 months" in page.inner_text("#tenure-display") and page.locator("#options-grid > *").count() == len(api4["options"]), f"[{name}] chat Latur/6-month search matches the page", (page.inner_text("#tenure-display"), page.locator("#options-grid > *").count(), len(api4["options"])))
        # chat: hostile reply is shown as text, never run
        page.fill("#chat-input", "<img src=x onerror=window.__xss=1> hello"); page.press("#chat-input", "Enter")
        wait(page, "document.querySelectorAll('#chat-log .bubble').length >= 7 && !document.getElementById('chat-log').textContent.includes('Working on it')")
        check(page.evaluate("window.__xss") is None and page.locator("#chat-log img").count() == 0, f"[{name}] HTML in chat is shown as text, not run")
        # chat: a very long reply must not break the next question
        page.fill("#chat-input", "LONG answer please"); page.press("#chat-input", "Enter")
        wait(page, "document.querySelectorAll('#chat-log .bubble').length >= 9 && !document.getElementById('chat-log').textContent.includes('Working on it')")
        page.fill("#chat-input", "and one more question"); page.press("#chat-input", "Enter")
        wait(page, "document.querySelectorAll('#chat-log .bubble').length >= 11 && !document.getElementById('chat-log').textContent.includes('Working on it')")
        last = page.locator("#chat-log .bubble").last.inner_text()
        check("shorten" not in last.lower() and "closest match" in last.lower(), f"[{name}] chat still works after a very long reply", last)
        check(not errs, f"[{name}] no console errors, failed files or blocked content", errs[:6])
        ctx.close()
    # admin page
    ctx = b.new_context(); page = ctx.new_page(); errs = []
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" and "401" not in m.text else None); page.on("pageerror", lambda e: errs.append(str(e)))
    page.goto(URL + "/admin.html", wait_until="networkidle")
    page.fill("#token", "wrong-token-000000000"); page.click("#gate button[type=submit]"); page.wait_for_timeout(500)
    check("Wrong admin token" in page.inner_text("#status"), "[admin] wrong token is refused", page.inner_text("#status"))
    page.fill("#token", "e2e-admin-token-12345"); page.click("#gate button[type=submit]"); page.wait_for_timeout(600)
    check("waiting" in page.inner_text("#status"), "[admin] right token opens the page", page.inner_text("#status"))
    check(not errs, "[admin] no console errors", errs[:5])
    b.close()
print("\nRESULT:", "ALL PASSED" if not problems else f"{len(problems)} FAILED")
sys.exit(1 if problems else 0)
