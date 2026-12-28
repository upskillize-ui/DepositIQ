"""Addresses the website uses. Open to every visitor; nothing about a guest search is saved."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import services
from ..db import get_session
from ..schemas import FeedbackRequest, SearchRequest

router = APIRouter(prefix="/api")


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/meta")
def meta(session: Session = Depends(get_session)):
    return services.build_meta(session)


@router.post("/search")
def search(body: SearchRequest, session: Session = Depends(get_session)):
    return services.run_search(body, session)


@router.get("/banks/{bank_id}")
def bank_detail(bank_id: int, session: Session = Depends(get_session)):
    return services.bank_view(bank_id, session)


@router.post("/feedback", status_code=201)
def feedback(body: FeedbackRequest, session: Session = Depends(get_session)):
    return services.save_feedback(body, session)
