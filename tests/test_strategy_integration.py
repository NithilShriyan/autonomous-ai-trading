from decimal import Decimal

from backend.trading_worker.strategy_integration import (
    IntegratedStrategyWorker,
)


def test_no_candidates_means_no_trade():
    worker = IntegratedStrategyWorker()

    result = worker.run_once(
        candidates=[],
        current_regime="TRENDING",
        available_cash=Decimal("5000"),
        account_equity=Decimal("5000"),
        daily_realized_pnl=Decimal("0"),
        open_positions=0,
    )

    assert result.action == "NO_TRADE"
    assert result.quantity == 0


def test_open_position_blocks_new_trade():
    worker = IntegratedStrategyWorker()

    result = worker.run_once(
        candidates=[],
        current_regime="TRENDING",
        available_cash=Decimal("4000"),
        account_equity=Decimal("5000"),
        daily_realized_pnl=Decimal("0"),
        open_positions=1,
    )

    assert result.action == "NO_TRADE"


def test_daily_loss_with_no_candidates():
    worker = IntegratedStrategyWorker()

    result = worker.run_once(
        candidates=[],
        current_regime="TRENDING",
        available_cash=Decimal("4900"),
        account_equity=Decimal("4900"),
        daily_realized_pnl=Decimal("-100"),
        open_positions=0,
    )

    assert result.action == "NO_TRADE"