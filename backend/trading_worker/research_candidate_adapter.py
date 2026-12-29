from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from typing import Iterable

from backend.strategy_selection.models import StrategyCandidate


@dataclass(frozen=True)
class ValidatedResearchResult:
    strategy_id: int
    strategy_name: str
    strategy_version: int
    symbol: str
    entry_price: Decimal
    stop_loss: Decimal
    research_score: float
    compatible_regimes: list[str]

    backtest_passed: bool
    out_of_sample_passed: bool
    optimization_passed: bool
    risk_validation_passed: bool

    ml_probability: float | None = None
    ml_validated: bool = False


class ResearchCandidateAdapter:
    """
    Convert validated research results into strategy candidates.

    PAPER TRADING ONLY.
    """

    def convert(
        self,
        results: Iterable[ValidatedResearchResult],
    ) -> list[StrategyCandidate]:

        candidates = []

        for result in results:

            if (
                not isinstance(result.strategy_id, int)
                or isinstance(result.strategy_id, bool)
                or result.strategy_id <= 0
            ):
                continue

            if result.strategy_version < 1:
                continue

            if not result.strategy_name.strip():
                continue

            if not result.symbol.strip():
                continue

            if (
                not result.entry_price.is_finite()
                or not result.stop_loss.is_finite()
            ):
                continue

            if (
                result.entry_price <= 0
                or result.stop_loss <= 0
                or result.stop_loss >= result.entry_price
            ):
                continue

            if not isfinite(result.research_score):
                continue

            if not all([
                result.backtest_passed,
                result.out_of_sample_passed,
                result.optimization_passed,
                result.risk_validation_passed,
            ]):
                continue

            if not result.compatible_regimes:
                continue

            if result.ml_probability is not None:
                if (
                    not isfinite(result.ml_probability)
                    or not 0 <= result.ml_probability <= 1
                ):
                    continue

            candidate = StrategyCandidate(
                strategy_id=result.strategy_id,
                strategy_name=result.strategy_name,
                strategy_version=result.strategy_version,
                validation_status="PAPER_APPROVED",
                research_score=result.research_score,
                compatible_regimes=result.compatible_regimes,
                entry_price=result.entry_price,
                stop_loss=result.stop_loss,
                ml_probability=result.ml_probability,
                ml_validated=result.ml_validated,
            )

            candidates.append(candidate)

        return candidates