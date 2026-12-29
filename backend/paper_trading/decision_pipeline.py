from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from backend.paper_trading.strategy_worker import StrategyDecision


@dataclass(frozen=True)
class MarketObservation:
    symbol: str
    prices: list[Decimal]
    timestamp: datetime


class AutonomousDecisionPipeline:
    """
    Generate paper-trading decisions using moving-average crossovers.

    This is a baseline integration strategy, not a validated
    profitable trading strategy.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        short_window: int = 5,
        long_window: int = 20,
        stop_loss_pct: Decimal = Decimal("2"),
    ):
        if (
            short_window <= 0
            or long_window <= short_window
        ):
            raise ValueError(
                "Invalid moving-average windows."
            )

        if (
            stop_loss_pct <= 0
            or stop_loss_pct >= 100
        ):
            raise ValueError(
                "Invalid stop-loss percentage."
            )

        self.short_window = short_window
        self.long_window = long_window
        self.stop_loss_pct = stop_loss_pct

    @staticmethod
    def _average(values: list[Decimal]) -> Decimal:
        return sum(values, Decimal("0")) / Decimal(len(values))

    def generate(
        self,
        account_id: int,
        observation: MarketObservation,
    ) -> StrategyDecision:

        prices = observation.prices

        if len(prices) < self.long_window + 1:
            raise ValueError(
                "Insufficient price history."
            )

        if observation.timestamp.tzinfo is None:
            raise ValueError(
                "Timezone-aware timestamp required."
            )

        if not observation.symbol.strip():
            raise ValueError(
                "Symbol required."
            )

        if any(
            not price.is_finite() or price <= 0
            for price in prices
        ):
            raise ValueError(
                "Invalid market price history."
            )

        # Previous completed moving averages.
        previous_short_prices = prices[
            -(self.short_window + 1):-1
        ]

        previous_long_prices = prices[
            -(self.long_window + 1):-1
        ]

        # Current moving averages.
        current_short_prices = prices[
            -self.short_window:
        ]

        current_long_prices = prices[
            -self.long_window:
        ]

        previous_short = self._average(
            previous_short_prices
        )

        previous_long = self._average(
            previous_long_prices
        )

        current_short = self._average(
            current_short_prices
        )

        current_long = self._average(
            current_long_prices
        )

        action = "HOLD"

        # Bullish crossover.
        if (
            previous_short <= previous_long
            and current_short > current_long
        ):
            action = "BUY"

        # Bearish crossover.
        elif (
            previous_short >= previous_long
            and current_short < current_long
        ):
            action = "SELL"

        current_price = prices[-1]

        stop_loss = None

        if action == "BUY":
            stop_loss = current_price * (
                Decimal("1")
                - self.stop_loss_pct / Decimal("100")
            )

        return StrategyDecision(
            strategy_id="MA_CROSSOVER_BASELINE",
            account_id=account_id,
            order_id=f"AUTO-{uuid4().hex}",
            symbol=observation.symbol,
            action=action,
            price=current_price,
            timestamp=observation.timestamp,
            stop_loss=stop_loss,
        )