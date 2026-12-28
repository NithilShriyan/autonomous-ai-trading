from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperPositionRecord,
    PaperTradeRecord,
)


@dataclass(frozen=True)
class AccountRiskState:
    account_id: int
    available_cash: Decimal
    account_equity: Decimal
    current_exposure: Decimal
    open_positions: int
    daily_realized_pnl: Decimal


class RiskStateRepository:
    """Read persistent paper-account risk information."""

    def __init__(self, session: Session):
        self.session = session

    def get_state(
        self,
        account_id: int,
        market_prices: dict[str, Decimal],
    ) -> AccountRiskState:

        account = self.session.get(
            PaperAccountRecord,
            account_id,
        )

        if account is None:
            raise ValueError("Account not found.")

        positions = list(
            self.session.scalars(
                select(PaperPositionRecord).where(
                    PaperPositionRecord.account_id == account_id
                )
            ).all()
        )

        exposure = Decimal("0")

        for position in positions:
            if position.symbol not in market_prices:
                raise ValueError(
                    f"Missing market price for {position.symbol}"
                )

            price = market_prices[position.symbol]

            if price <= 0:
                raise ValueError(
                    "Market prices must be positive."
                )

            exposure += price * position.quantity

        equity = account.cash + exposure

        # Temporary UTC day boundary.
        # NSE trading-day accounting will use Asia/Kolkata.
        today = datetime.now(timezone.utc).date()

        trades = list(
            self.session.scalars(
                select(PaperTradeRecord).where(
                    PaperTradeRecord.account_id == account_id
                )
            ).all()
        )

        daily_pnl = sum(
            (
                trade.net_pnl
                for trade in trades
                if trade.closed_at.date() == today
            ),
            Decimal("0"),
        )

        return AccountRiskState(
            account_id=account_id,
            available_cash=account.cash,
            account_equity=equity,
            current_exposure=exposure,
            open_positions=len(positions),
            daily_realized_pnl=daily_pnl,
        )