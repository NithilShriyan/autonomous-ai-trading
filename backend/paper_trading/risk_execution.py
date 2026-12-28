from decimal import Decimal

from sqlalchemy.orm import Session

from backend.paper_trading.execution_service import (
    PaperExecutionService,
    PaperExecutionError,
)
from backend.risk_management.engine import RiskManagementEngine
from backend.risk_management.models import TradeRequest
from backend.risk_management.state_repository import RiskStateRepository


class RiskAwarePaperExecution:
    """
    Validate a paper BUY using database-derived account state.

    This remains a research-only integration layer.
    """

    def __init__(
        self,
        session: Session,
        risk_engine: RiskManagementEngine | None = None,
    ):
        self.session = session
        self.risk_engine = risk_engine or RiskManagementEngine()
        self.execution = PaperExecutionService(session)
        self.state_repository = RiskStateRepository(session)

    def buy(
        self,
        account_id: int,
        order_id: str,
        symbol: str,
        market_price: Decimal,
        stop_loss: Decimal,
        market_prices: dict[str, Decimal] | None = None,
    ):
        prices = market_prices or {}

        # Read actual cash, equity, positions and daily P&L.
        state = self.state_repository.get_state(
            account_id=account_id,
            market_prices=prices,
        )

        request = TradeRequest(
            order_id=order_id,
            symbol=symbol,
            entry_price=market_price,
            stop_loss=stop_loss,
            available_cash=state.available_cash,
            account_equity=state.account_equity,
            daily_realized_pnl=state.daily_realized_pnl,
            open_positions=state.open_positions,
            current_exposure=state.current_exposure,
        )

        decision = self.risk_engine.evaluate(request)

        if not decision.approved:
            raise PaperExecutionError(decision.reason)

        try:
            return self.execution.execute_buy(
                account_id=account_id,
                order_id=order_id,
                symbol=symbol,
                quantity=decision.quantity,
                market_price=market_price,
            )

        except Exception:
            self.risk_engine.release_order_id(order_id)
            raise