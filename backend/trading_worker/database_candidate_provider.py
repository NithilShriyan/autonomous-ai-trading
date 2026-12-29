from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import GeneratedStrategy, StrategyVersion
from backend.strategy_selection.models import StrategyCandidate
from backend.trading_worker.persisted_research_validation import (
    PersistedResearchValidator,
)


class DatabaseCandidateProvider:
    """
    Load research-approved strategy candidates from the database.

    Reject strategies with missing or invalid trading parameters.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session],
    ):
        self.session_factory = session_factory

    def __call__(self) -> list[StrategyCandidate]:
        candidates: list[StrategyCandidate] = []

        with self.session_factory() as session:
            versions = session.scalars(
                select(StrategyVersion)
            ).all()

            validator = PersistedResearchValidator(session)

            for version in versions:
                validation = validator.validate(
                    strategy_id=version.strategy_id,
                    strategy_version=version.version,
                )

                if not validation.approved:
                    continue

                strategy = session.get(
                    GeneratedStrategy,
                    version.strategy_id,
                )

                if strategy is None:
                    continue

                parameters = version.parameters or {}

                if not isinstance(parameters, dict):
                    continue

                required = {
                    "symbol",
                    "entry_price",
                    "stop_loss",
                    "compatible_regimes",
                    "research_score",
                }

                if not required.issubset(parameters):
                    continue

                try:
                    symbol = parameters["symbol"]

                    if not isinstance(symbol, str):
                        continue

                    symbol = symbol.strip()

                    entry_price = Decimal(
                        str(parameters["entry_price"])
                    )

                    stop_loss = Decimal(
                        str(parameters["stop_loss"])
                    )

                    regimes = parameters["compatible_regimes"]

                    if not isinstance(regimes, list):
                        continue

                    if not regimes or not all(
                        isinstance(regime, str) and regime.strip()
                        for regime in regimes
                    ):
                        continue

                    research_score = float(
                        parameters["research_score"]
                    )

                except (
                    ValueError,
                    TypeError,
                    InvalidOperation,
                    KeyError,
                ):
                    continue

                if not symbol:
                    continue

                if not entry_price.is_finite():
                    continue

                if not stop_loss.is_finite():
                    continue

                if entry_price <= 0:
                    continue

                if stop_loss <= 0:
                    continue

                if stop_loss >= entry_price:
                    continue

                if not isfinite(research_score):
                    continue

                if not 0 <= research_score <= 1:
                    continue

                candidates.append(
                    StrategyCandidate(
                        strategy_id=version.strategy_id,
                        strategy_name=strategy.name,
                        strategy_version=version.version,
                        validation_status="PAPER_APPROVED",
                        research_score=research_score,
                        compatible_regimes=regimes,
                        entry_price=entry_price,
                        stop_loss=stop_loss,
                    )
                )

        return candidates