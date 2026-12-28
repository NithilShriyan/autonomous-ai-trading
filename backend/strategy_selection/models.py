from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class StrategyCandidate(BaseModel):
    """A strategy submitted for paper-trading eligibility."""

    strategy_id: int = Field(gt=0)
    strategy_name: str = Field(min_length=1)
    strategy_version: int = Field(ge=1)

    validation_status: Literal[
        "CANDIDATE",
        "REJECTED",
        "VALIDATED",
        "PAPER_APPROVED",
    ]

    research_score: float
    compatible_regimes: list[str] = Field(default_factory=list)

    entry_price: Decimal = Field(gt=0)
    stop_loss: Decimal = Field(gt=0)

    ml_probability: float | None = Field(
        default=None, ge=0, le=1
    )
    ml_validated: bool = False


class SelectionDecision(BaseModel):
    decision: Literal["PAPER_TRADE", "NO_TRADE"]
    strategy_id: int | None = None
    strategy_name: str | None = None
    quantity: int = 0
    reason: str
    rejected_candidates: list[dict] = Field(default_factory=list)