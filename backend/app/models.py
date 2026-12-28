"""All 24 tables from the build plan, in four groups.

Bank data is public and shared. User data is private and always tied to one user.
Rate slabs and ratios are never overwritten: a new row is added and the old row
is closed with an end date, so any past suggestion can be reproduced.

The user-data and operations tables are created now so the schema is complete.
Login, saved searches and the collectors that fill them belong to Phase 2.
"""
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- bank reference
class BankType(Base):
    __tablename__ = "bank_types"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    tier: Mapped[int | None] = mapped_column(Integer)            # 1, 2 or none
    min_crar: Mapped[float | None] = mapped_column(Float)
    takes_term_deposits: Mapped[bool] = mapped_column(Boolean, default=True)


class Bank(Base):
    __tablename__ = "banks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    bank_type_id: Mapped[int] = mapped_column(ForeignKey("bank_types.id"), index=True)
    insured: Mapped[bool] = mapped_column(Boolean)
    website: Mapped[str | None] = mapped_column(String(300))
    online_opening: Mapped[bool | None] = mapped_column(Boolean)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    rates_effective_text: Mapped[str | None] = mapped_column(String(40))
    rates_effective_date: Mapped[date | None] = mapped_column(Date)
    rate_source: Mapped[str | None] = mapped_column(String(500))
    ratios_as_of: Mapped[str | None] = mapped_column(String(40))
    ratio_source: Mapped[str | None] = mapped_column(String(500))
    notes: Mapped[str | None] = mapped_column(Text)
    places: Mapped[str | None] = mapped_column(String(200))     # districts where a branch is confirmed, e.g. 'Latur'
    bank_type: Mapped[BankType] = relationship()


class DepositProduct(Base):
    __tablename__ = "deposit_products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey("banks.id"), index=True)
    deposit_type: Mapped[str] = mapped_column(String(40))
    scheme_name: Mapped[str | None] = mapped_column(String(120))
    customer_categories: Mapped[str | None] = mapped_column(String(200))
    min_amount: Mapped[float | None] = mapped_column(Float)
    max_amount: Mapped[float | None] = mapped_column(Float)
    compounding_periods: Mapped[int | None] = mapped_column(Integer)
    payout_options: Mapped[str | None] = mapped_column(String(200))
    callable: Mapped[bool | None] = mapped_column(Boolean)


class RateSlab(Base):
    __tablename__ = "rate_slabs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("deposit_products.id"), index=True)
    category: Mapped[str] = mapped_column(String(40))
    min_amount: Mapped[float | None] = mapped_column(Float)
    max_amount: Mapped[float | None] = mapped_column(Float)
    min_days: Mapped[int] = mapped_column(Integer)
    max_days: Mapped[int] = mapped_column(Integer)
    rate: Mapped[float] = mapped_column(Float)
    wording: Mapped[str | None] = mapped_column(String(200))
    effective_text: Mapped[str | None] = mapped_column(String(40))
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)      # null = current row
    source_link: Mapped[str | None] = mapped_column(String(500))
    date_checked: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="approved")
    __table_args__ = (Index("ix_rate_slabs_lookup", "product_id", "category", "min_days", "max_days"),)


class ProductTerms(Base):
    __tablename__ = "product_terms"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("deposit_products.id"), unique=True)
    early_exit_penalty: Mapped[float | None] = mapped_column(Float)
    partial_withdrawal: Mapped[bool | None] = mapped_column(Boolean)
    min_balance: Mapped[float | None] = mapped_column(Float)
    charges: Mapped[str | None] = mapped_column(Text)
    lock_in_days: Mapped[int | None] = mapped_column(Integer)


class LoanTerms(Base):
    __tablename__ = "loan_terms"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("deposit_products.id"), unique=True)
    eligible: Mapped[bool | None] = mapped_column(Boolean)
    max_loan_pct: Mapped[float | None] = mapped_column(Float)
    loan_rate: Mapped[str | None] = mapped_column(String(80))
    fee: Mapped[str | None] = mapped_column(String(120))
    repayment_terms: Mapped[str | None] = mapped_column(Text)


class Branch(Base):
    __tablename__ = "branches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey("banks.id"), index=True)
    address: Mapped[str | None] = mapped_column(Text)
    pin_code: Mapped[str | None] = mapped_column(String(6), index=True)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)


# ---------------------------------------------------------------- bank evaluation
class BankRatio(Base):
    __tablename__ = "bank_ratios"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey("banks.id"), index=True)
    ratio: Mapped[str] = mapped_column(String(20))
    value: Mapped[float] = mapped_column(Float)
    period: Mapped[str | None] = mapped_column(String(40))
    basis: Mapped[str | None] = mapped_column(String(60))
    source_link: Mapped[str | None] = mapped_column(String(500))
    superseded: Mapped[bool] = mapped_column(Boolean, default=False)


class RbiAction(Base):
    __tablename__ = "rbi_actions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey("banks.id"), index=True)
    action_type: Mapped[str] = mapped_column(String(80))
    restricts_deposits: Mapped[bool] = mapped_column(Boolean, default=True)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    source_link: Mapped[str | None] = mapped_column(String(500))


class CreditRating(Base):
    __tablename__ = "credit_ratings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey("banks.id"), index=True)
    rating_text: Mapped[str] = mapped_column(String(80))


class ScoreLimit(Base):
    __tablename__ = "score_limits"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ratio: Mapped[str] = mapped_column(String(20))
    dimension: Mapped[str] = mapped_column(String(40))
    scores_0_at: Mapped[float] = mapped_column(Float)
    scores_100_at: Mapped[float] = mapped_column(Float)
    meaning: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)


class SuitabilityWeight(Base):
    __tablename__ = "suitability_weights"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    part: Mapped[str] = mapped_column(String(20))
    risk_level: Mapped[str] = mapped_column(String(10))
    weight: Mapped[float] = mapped_column(Float)
    version: Mapped[int] = mapped_column(Integer, default=1)


class BankScore(Base):
    __tablename__ = "bank_scores"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bank_id: Mapped[int] = mapped_column(ForeignKey("banks.id"), index=True)
    period: Mapped[str | None] = mapped_column(String(40))
    stability_score: Mapped[float | None] = mapped_column(Float)
    coverage: Mapped[int] = mapped_column(Integer)
    band: Mapped[str | None] = mapped_column(String(20))
    rule_version: Mapped[int] = mapped_column(Integer, default=1)


# ---------------------------------------------------------------- user data (private; Phase 2)
class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    status: Mapped[str] = mapped_column(String(20), default="active")


class UserProfile(Base):
    __tablename__ = "user_profiles"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    customer_category: Mapped[str | None] = mapped_column(String(40))
    age_band: Mapped[str | None] = mapped_column(String(20))
    risk_comfort: Mapped[str | None] = mapped_column(String(10))
    preferred_bank_types: Mapped[list | None] = mapped_column(JSON)
    pin_code: Mapped[str | None] = mapped_column(String(6))


class Consent(Base):
    __tablename__ = "consents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(80))
    given_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Search(Base):
    __tablename__ = "searches"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    inputs: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Suggestion(Base):
    __tablename__ = "suggestions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    search_id: Mapped[str] = mapped_column(ForeignKey("searches.id"), index=True)
    ranked_products: Mapped[list] = mapped_column(JSON)
    data_version: Mapped[str | None] = mapped_column(String(40))


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    search_id: Mapped[str | None] = mapped_column(ForeignKey("searches.id"))
    role: Mapped[str] = mapped_column(String(12))
    masked_text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    bank_id: Mapped[int | None] = mapped_column(ForeignKey("banks.id"))
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# ---------------------------------------------------------------- operations
class CollectionRun(Base):
    __tablename__ = "collection_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bank_id: Mapped[int | None] = mapped_column(ForeignKey("banks.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    result: Mapped[str | None] = mapped_column(String(40))
    rows_changed: Mapped[int] = mapped_column(Integer, default=0)


class ChangeReview(Base):
    __tablename__ = "change_reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    table_name: Mapped[str] = mapped_column(String(40))
    old_value: Mapped[dict | None] = mapped_column(JSON)
    new_value: Mapped[dict | None] = mapped_column(JSON)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("staff_users.id"))
    decision: Mapped[str | None] = mapped_column(String(20))


class StaffUser(Base):
    __tablename__ = "staff_users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    role: Mapped[str] = mapped_column(String(30))
    two_step_enabled: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(80))
    table_name: Mapped[str | None] = mapped_column(String(40))
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
