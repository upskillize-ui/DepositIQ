"""Collect rates from the pages listed in data/sources.csv and queue every difference for approval.

Nothing a collector reads goes live by itself. Each difference becomes a row in change_reviews,
and a person approves or rejects it on the admin page.  Run by hand:  python -m collector.run
"""
from __future__ import annotations

import csv
import os
from datetime import date
from pathlib import Path
from urllib import robotparser
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m

from .parse import rate_rows

SOURCES = Path(__file__).resolve().parent.parent / "data" / "sources.csv"
AGENT = "DepositIQ-RateCollector/0.1"
MAX_BYTES = 2_000_000
LARGE_CHANGE = 1.0          # percentage points; flagged for a careful look


def read_sources(path: Path = SOURCES) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if (r.get("enabled") or "").strip().lower() in ("yes", "true", "1")]


def fetch(url: str) -> str:
    """Download one page. Refuses a page the site's robots.txt does not allow."""
    parts = urlparse(url)
    if parts.scheme != "https":
        raise ValueError("only https pages are collected")
    def https_only(request: httpx.Request) -> None:     # checked before every request, a redirect's included
        if request.url.scheme != "https":
            raise ValueError("only https pages are collected")

    with httpx.Client(timeout=20, follow_redirects=True, max_redirects=5, headers={"User-Agent": AGENT},
                      event_hooks={"request": [https_only]}) as client:
        robots = robotparser.RobotFileParser()
        answer = client.get(f"https://{parts.netloc}/robots.txt")
        robots.parse(answer.text.splitlines() if answer.status_code == 200 else [])
        if not robots.can_fetch(AGENT, url):
            raise PermissionError("robots.txt does not allow this page")
        with client.stream("GET", url) as page:
            page.raise_for_status()
            body = bytearray()
            for chunk in page.iter_bytes():         # stop while downloading, before a huge page fills the memory
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise ValueError("page is too large")
            return bytes(body).decode(page.encoding or "utf-8", errors="replace")


def _pending_keys(session: Session) -> set:
    return {(r.new_value or {}).get("key") for r in session.scalars(
        select(m.ChangeReview).where(m.ChangeReview.table_name == "rate_slabs", m.ChangeReview.decision.is_(None)))}


def collect(session: Session, sources: list[dict] | None = None, fetcher=fetch) -> list[dict]:
    """Returns one summary per source: {bank, url, result, proposed}."""
    summaries = []
    pending = _pending_keys(session)
    for src in (read_sources() if sources is None else sources):
        name, deposit_type, url = src["bank"].strip(), src["deposit_type"].strip(), src["url"].strip()
        bank = session.scalar(select(m.Bank).where(m.Bank.name == name))
        summary = {"bank": name, "url": url, "result": "ok", "proposed": 0}
        if bank is None:
            summary["result"] = "bank not in database"
            summaries.append(summary)
            continue
        try:
            rows = rate_rows(fetcher(url), (src.get("base_category") or "General").strip())
            if not rows:
                summary["result"] = "no rate table could be read"
        except Exception as exc:        # one bad page must never stop the others
            rows, summary["result"] = [], f"failed: {type(exc).__name__}"
        product = session.scalar(select(m.DepositProduct).where(m.DepositProduct.bank_id == bank.id,
                                                               m.DepositProduct.deposit_type == deposit_type))
        current = {}
        if product is not None:
            for s in session.scalars(select(m.RateSlab).where(m.RateSlab.product_id == product.id,
                                                              m.RateSlab.effective_to.is_(None))):
                current[(s.category, s.min_days, s.max_days)] = s
        for row in rows:
            old = current.get((row["category"], row["min_days"], row["max_days"]))
            if old is not None and abs(old.rate - row["rate"]) < 0.001:
                continue
            key = f'{bank.id}|{deposit_type}|{row["category"]}|{row["min_days"]}|{row["max_days"]}|{row["rate"]:.2f}'
            if key in pending:
                continue
            pending.add(key)
            session.add(m.ChangeReview(
                table_name="rate_slabs",
                old_value=None if old is None else {"slab_id": old.id, "rate": old.rate, "effective": old.effective_text},
                new_value={"key": key, "bank_id": bank.id, "bank": name, "deposit_type": deposit_type, **row,
                           "source": url, "seen_on": date.today().isoformat(),
                           "large_change": old is not None and abs(old.rate - row["rate"]) >= LARGE_CHANGE}))
            summary["proposed"] += 1
        session.add(m.CollectionRun(bank_id=bank.id, result=summary["result"][:40], rows_changed=summary["proposed"]))
        summaries.append(summary)
    session.commit()
    return summaries


def apply_review(session: Session, review: m.ChangeReview, approve: bool) -> None:
    """Approve: the old rate row is closed (kept as history) and the new one goes live. Reject: nothing changes."""
    if review.decision is not None:
        raise ValueError("already decided")
    if approve:
        new, today = review.new_value, date.today()
        product = session.scalar(select(m.DepositProduct).where(m.DepositProduct.bank_id == new["bank_id"],
                                                               m.DepositProduct.deposit_type == new["deposit_type"]))
        if product is None:
            product = m.DepositProduct(bank_id=new["bank_id"], deposit_type=new["deposit_type"])
            session.add(product)
            session.flush()
        if review.old_value:
            old = session.get(m.RateSlab, review.old_value["slab_id"])
            if old is not None:
                old.effective_to = today
        session.add(m.RateSlab(product_id=product.id, category=new["category"], min_days=new["min_days"],
                               max_days=new["max_days"], rate=new["rate"], wording=new["wording"],
                               effective_text=today.strftime("%d %b %Y").lstrip("0"), effective_from=today,
                               source_link=new["source"], date_checked=today, status="approved"))
    review.decision = "approved" if approve else "rejected"
    session.commit()


if __name__ == "__main__":
    from app.db import SessionLocal
    from app.seed import init_db
    init_db()
    with SessionLocal() as s:
        for line in collect(s):
            print(f'{line["bank"]}: {line["result"]}, {line["proposed"]} change(s) waiting for approval')
    if not os.environ.get("ADMIN_TOKEN"):
        print("Set ADMIN_TOKEN in .env to open the approval page at /admin.html")
