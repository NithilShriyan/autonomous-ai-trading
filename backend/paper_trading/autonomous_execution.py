from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy.orm import Session

from backend.paper_trading.safe_execution import SafePaperExecution

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)


class TradingAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


@dataclass(frozen=True)
class AutonomousTradeSignal:
    account_id: int
    order_id: str
    symbol: str
    action: TradingAction
    price: Decimal
    timestamp: datetime
    stop_loss: Decimal | None = None


@dataclass
class AutonomousExecutionResult:
    action: TradingAction
    executed: bool
    reason: str
    order_id: str


class AutonomousPaperExecution:
    """
    Execute autonomous paper-trading signals.

    PAPER TRADING ONLY.
    """

    def __init__(self, session: Session):
        self.session = session
        self.execution = SafePaperExecution(session)

    def execute(
        self,
        signal: AutonomousTradeSignal,
    ) -> AutonomousExecutionResult:

        if signal.action == TradingAction.HOLD:
            return AutonomousExecutionResult(
                action=signal.action,
                executed=False,
                reason="HOLD_SIGNAL",
                order_id=signal.order_id,
            )

        snapshot = MarketPriceSnapshot(
            symbol=signal.symbol,
            price=signal.price,
            timestamp=signal.timestamp,
        )

        try:
            if signal.action == TradingAction.BUY:

                if signal.stop_loss is None:
                    return AutonomousExecutionResult(
                        action=signal.action,
                        executed=False,
                        reason="STOP_LOSS_REQUIRED",
                        order_id=signal.order_id,
                    )

                order = self.execution.buy(
                    account_id=signal.account_id,
                    order_id=signal.order_id,
                    symbol=signal.symbol,
                    market_snapshot=snapshot,
                    stop_loss=signal.stop_loss,
                )

                return AutonomousExecutionResult(
                    action=signal.action,
                    executed=True,
                    reason=order.status,
                    order_id=signal.order_id,
                )

            if signal.action == TradingAction.SELL:

                self.execution.sell(
                    account_id=signal.account_id,
                    order_id=signal.order_id,
                    symbol=signal.symbol,
                    market_snapshot=snapshot,
                )

                return AutonomousExecutionResult(
                    action=signal.action,
                    executed=True,
                    reason="POSITION_CLOSED",
                    order_id=signal.order_id,
                )

            return AutonomousExecutionResult(
                action=signal.action,
                executed=False,
                reason="UNKNOWN_ACTION",
                order_id=signal.order_id,
            )

        except Exception as exc:
            return AutonomousExecutionResult(
                action=signal.action,
                executed=False,
                reason=str(exc),
                order_id=signal.order_id,
            )