from decimal import Decimal

from backend.paper_trading.engine import PaperTradingEngine


def test_initial_balance():
    engine = PaperTradingEngine()

    assert engine.account.cash == Decimal("5000")


def test_buy_order():
    engine = PaperTradingEngine()

    result = engine.buy(
        "BUY-001",
        "NSE_TEST",
        Decimal("200"),
        Decimal("195"),
    )

    assert result["status"] == "FILLED"
    assert "NSE_TEST" in engine.account.positions


def test_duplicate_buy_order():
    engine = PaperTradingEngine()

    engine.buy(
        "BUY-001",
        "NSE_TEST",
        Decimal("200"),
        Decimal("195"),
    )

    result = engine.buy(
        "BUY-001",
        "NSE_TEST",
        Decimal("200"),
        Decimal("195"),
    )

    assert result["status"] == "REJECTED"


def test_sell_order():
    engine = PaperTradingEngine()

    engine.buy(
        "BUY-001",
        "NSE_TEST",
        Decimal("200"),
        Decimal("195"),
    )

    result = engine.sell(
        "SELL-001",
        "NSE_TEST",
        Decimal("210"),
    )

    assert result["status"] == "FILLED"
    assert len(engine.account.closed_trades) == 1


def test_sell_without_position():
    engine = PaperTradingEngine()

    result = engine.sell(
        "SELL-001",
        "NSE_TEST",
        Decimal("210"),
    )

    assert result["status"] == "REJECTED"


def test_emergency_stop_blocks_buy():
    engine = PaperTradingEngine()
    engine.risk_engine.emergency_stop()

    result = engine.buy(
        "BUY-001",
        "NSE_TEST",
        Decimal("200"),
        Decimal("195"),
    )

    assert result["status"] == "REJECTED"


def test_equity_after_buy():
    engine = PaperTradingEngine()

    engine.buy(
        "BUY-001",
        "NSE_TEST",
        Decimal("200"),
        Decimal("195"),
    )

    equity = engine.equity({
        "NSE_TEST": Decimal("200")
    })

    assert equity <= Decimal("5000")


def test_closed_trade_pnl():
    engine = PaperTradingEngine()

    engine.buy(
        "BUY-001",
        "NSE_TEST",
        Decimal("200"),
        Decimal("195"),
    )

    engine.sell(
        "SELL-001",
        "NSE_TEST",
        Decimal("210"),
    )

    trade = engine.account.closed_trades[0]

    assert trade.net_pnl == (
        trade.gross_pnl - trade.trading_costs
    )