"""The shape of every request the API accepts. Anything that does not fit is refused before any code runs."""
import math
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .config import ASSISTANT_TURN_MAX, USER_TURN_MAX


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deposit_type: Literal["FD", "TaxFD", "RD", "Savings", "Current", "Flexi", "NRE", "NRO", "FCNR", "Bulk", "Company"]
    profile: Literal["individual", "senior", "nri", "minor", "joint", "huf", "business", "trust"]
    place: Literal["Latur"] | None = None            # show only institutions with a branch confirmed there
    amount: float = Field(ge=1000, le=1_000_000_000, allow_inf_nan=False)
    tenure_days: int | None = Field(default=None, ge=7, le=3650)
    maturity_date: date | None = None
    need_early: Literal["no", "maybe", "yes"] = "no"
    risk: Literal["low", "medium", "high"] = "low"
    bank_types: list[Annotated[str, Field(max_length=60)]] = Field(default_factory=list, max_length=12)
    holdings: dict[str, float] = Field(default_factory=dict, max_length=30)
    channel: Literal["online", "branch"] = "online"
    pin_code: str | None = Field(default=None, pattern=r"^[1-9][0-9]{5}$")

    @field_validator("holdings")
    @classmethod
    def _real_holdings(cls, held: dict[str, float]) -> dict[str, float]:
        """Money already held at a bank: bank id -> rupees. A negative or not-a-number amount would wrongly
        enlarge the insured room, so it is refused."""
        for bank, rupees in held.items():
            if not (bank.isdigit() and len(bank) <= 9):
                raise ValueError("holdings must be listed by bank id")
            if not math.isfinite(rupees) or not 0 <= rupees <= 1_000_000_000:
                raise ValueError("each holding must be an amount from 0 to 100 crore")
        return held


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bank_id: int | None = None
    message: str = Field(min_length=3, max_length=1000)


class ChatTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    # The page sends earlier assistant replies back as history, and a reply can be longer than a question.
    content: str = Field(min_length=1, max_length=ASSISTANT_TURN_MAX)

    @field_validator("content")
    @classmethod
    def _question_length(cls, text: str, info) -> str:
        if info.data.get("role") == "user" and len(text) > USER_TURN_MAX:
            raise ValueError(f"A question can have at most {USER_TURN_MAX} characters")
        return text


class PageAnswers(BaseModel):
    """One set of answers the page showed results for."""
    model_config = ConfigDict(extra="forbid")
    deposit_type: Literal["FD", "TaxFD", "RD", "Savings", "Current", "Flexi", "NRE", "NRO", "FCNR", "Bulk", "Company"]
    profile: Literal["individual", "senior", "nri", "minor", "joint", "huf", "business", "trust"]
    amount: float = Field(ge=1000, le=1_000_000_000, allow_inf_nan=False)
    tenure_months: int = Field(ge=1, le=120)
    risk: Literal["low", "medium", "high"]
    need_early: Literal["no", "maybe", "yes"]
    place: Literal["Latur"] | None = None                                   # "Banks in Latur", chosen or set by a Latur PIN code
    bank_types: list[Annotated[str, Field(max_length=60)]] = Field(default_factory=list, max_length=12)   # empty means every type


class PageNow(PageAnswers):
    """The answers the page is showing results for, so the assistant can explain what the person sees."""
    previous: PageAnswers | None = None     # the answers behind the result shown just before this one (one step only)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    messages: list[ChatTurn] = Field(min_length=1, max_length=24)
    page: PageNow | None = None


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
