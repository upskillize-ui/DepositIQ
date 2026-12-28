"""Addresses for the approval page. Every one needs the admin token."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from collector import run as collector

from .. import models as m
from ..db import get_session
from ..schemas import Decision
from ..security import require_admin

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])


@router.get("/reviews")
def reviews(session: Session = Depends(get_session)):
    rows = session.scalars(select(m.ChangeReview).where(m.ChangeReview.table_name == "rate_slabs",
                                                        m.ChangeReview.decision.is_(None)).order_by(m.ChangeReview.id))
    runs = session.scalars(select(m.CollectionRun).order_by(m.CollectionRun.id.desc()).limit(10))
    return {"pending": [{"id": r.id, "old": r.old_value, "new": r.new_value} for r in rows],
            "last_runs": [{"bank_id": r.bank_id, "at": r.started_at.isoformat(), "result": r.result, "proposed": r.rows_changed} for r in runs],
            "sources": collector.read_sources()}


@router.post("/reviews/{review_id}")
def decide(review_id: int, body: Decision, session: Session = Depends(get_session)):
    review = session.get(m.ChangeReview, review_id)
    if review is None or review.table_name != "rate_slabs":
        raise HTTPException(status_code=404, detail="Not found")
    if review.decision is not None:
        raise HTTPException(status_code=409, detail="Already decided")
    collector.apply_review(session, review, body.decision == "approve")
    session.add(m.AuditLog(actor="admin", action=f"{body.decision} rate change {review_id}"))
    session.commit()
    return {"id": review_id, "decision": review.decision}


@router.post("/collect")
def collect_now(session: Session = Depends(get_session)):
    return {"runs": collector.collect(session)}
