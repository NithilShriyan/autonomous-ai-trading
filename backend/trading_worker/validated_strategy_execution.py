from contextlib import nullcontext
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.paper_trading.atomic_execution import AtomicPaperExecution
from backend.paper_trading.market_data_validator import MarketPriceSnapshot
from backend.paper_trading.safe_execution import SafePaperExecution
from backend.risk_management.configuration import (
    configured_risk_settings,
)
from backend.risk_management.models import RiskSettings

from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperPositionRecord,
)

from backend.strategy_selection.models import StrategyCandidate
from backend.trading_worker.strategy_integration import (
    IntegratedStrategyWorker,
)


@dataclass(frozen=True)
class StrategyExecutionResult:
    executed: bool
    strategy_id: int | None
    order_id: str | None
    reason: str


class ValidatedStrategyExecution:
    """
    Select and execute validated strategies.

    Supports a Session or a session factory.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session] | Session,
        minimum_score: float = 0.0,
        risk_settings: RiskSettings | None = None,
    ):
        self.session_factory = session_factory
        self.risk_settings = (
            risk_settings or configured_risk_settings()
        )
        self.selector = IntegratedStrategyWorker(
            minimum_score=minimum_score,
            risk_settings=self.risk_settings,
        )

    def _session_context(self):
        if isinstance(self.session_factory, Session):
            return nullcontext(self.session_factory)

        return self.session_factory()

    def execute(
        self,
        account_id: int,
        candidates: list[StrategyCandidate],
        current_regime: str,
        symbol: str,
        market_snapshot: MarketPriceSnapshot,
        stop_loss: Decimal,
    ) -> StrategyExecutionResult:

        if not symbol.strip():
            return StrategyExecutionResult(
                False, None, None, "SYMBOL_REQUIRED"
            )

        if market_snapshot.symbol != symbol:
            return StrategyExecutionResult(
                False, None, None, "MARKET_SYMBOL_MISMATCH"
            )

        # 1. Read account state.
        with self._session_context() as session:
            account = session.get(PaperAccountRecord, account_id)

            if account is None:
                return StrategyExecutionResult(
                    False, None, None, "ACCOUNT_NOT_FOUND"
                )

            positions = list(
                session.scalars(
                    select(PaperPositionRecord).where(
                        PaperPositionRecord.account_id == account_id
                    )
                ).all()
            )

            if positions:
                return StrategyExecutionResult(
                    False,
                    None,
                    None,
                    "OPEN_POSITION_REQUIRES_RECONCILIATION",
                )

            available_cash = Decimal(str(account.cash))

            daily_pnl = AtomicPaperExecution(
                session,
                risk_settings=self.risk_settings,
            ).get_daily_realized_pnl(account_id)

        # 2. Select strategy.
        selection = self.selector.run_once(
            candidates=candidates,
            current_regime=current_regime,
            available_cash=available_cash,
            account_equity=available_cash,
            daily_realized_pnl=daily_pnl,
            open_positions=0,
        )

        if selection.action != "PAPER_TRADE":
            return StrategyExecutionResult(
                False, None, None, selection.reason
            )

        selected_candidate = next(
            (
                candidate
                for candidate in candidates
                if candidate.strategy_id == selection.strategy_id
            ),
            None,
        )

        if selected_candidate is None:
            return StrategyExecutionResult(
                False, None, None, "SELECTED_STRATEGY_NOT_FOUND"
            )

        # 3. Validate selected parameters.
        if selected_candidate.stop_loss != stop_loss:
            return StrategyExecutionResult(
                False,
                selection.strategy_id,
                None,
                "STOP_LOSS_MISMATCH",
            )

        if selected_candidate.entry_price != market_snapshot.price:
            return StrategyExecutionResult(
                False,
                selection.strategy_id,
                None,
                "ENTRY_PRICE_MISMATCH",
            )

        # A direct Session cannot provide a fresh independent
        # transaction. Reject this execution mode safely.
        if isinstance(self.session_factory, Session):
            return StrategyExecutionResult(
                False,
                selection.strategy_id,
                None,
                "INDEPENDENT_SESSION_FACTORY_REQUIRED",
            )

        # 4. Execute paper order.
        order_id = f"AI-PAPER-{uuid4().hex}"

        try:
            with self._session_context() as session:
                order = SafePaperExecution(
                    session,
                    risk_settings=self.risk_settings,
                ).buy(
                    account_id=account_id,
                    order_id=order_id,
                    symbol=symbol,
                    market_snapshot=market_snapshot,
                    stop_loss=selected_candidate.stop_loss,
                )

                return StrategyExecutionResult(
                    True,
                    selection.strategy_id,
                    order.client_order_id,
                    "PAPER_ORDER_FILLED",
                )

        except Exception as exc:
            return StrategyExecutionResult(
                False,
                selection.strategy_id,
                order_id,
                str(exc),
            )