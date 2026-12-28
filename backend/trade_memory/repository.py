from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import Trade, TradeFeature


class TradeMemoryRepository:
    """Store and retrieve completed historical trades."""

    def __init__(self, session: Session):
        self.session = session

    def save_trade(
        self,
        trade_data: dict,
        indicator_values: dict,
        market_regime: str,
    ) -> Trade:

        trade = Trade(**trade_data)

        trade.features.append(
            TradeFeature(
                indicator_values=indicator_values,
                market_regime=market_regime,
            )
        )

        self.session.add(trade)
        self.session.commit()
        self.session.refresh(trade)

        return trade

    def get_all_trades(self) -> list[Trade]:
        statement = select(Trade).order_by(Trade.id.desc())

        return list(
            self.session.scalars(statement).all()
        )

    def get_trades_by_symbol(
        self,
        symbol: str,
    ) -> list[Trade]:

        statement = (
            select(Trade)
            .where(Trade.symbol == symbol)
            .order_by(Trade.id.desc())
        )

        return list(
            self.session.scalars(statement).all()
        )