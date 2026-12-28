from decimal import Decimal

from backend.risk_management.engine import RiskManagementEngine
from backend.risk_management.models import TradeRequest


def make_request(**overrides):
    values = {
        "order_id": "ORDER-001",
        "symbol": "NSE_TEST",
        "entry_price": Decimal("200"),
        "stop_loss": Decimal("195"),
        "available_cash": Decimal("5000"),
        "account_equity": Decimal("5000"),
        "daily_realized_pnl": Decimal("0"),
        "open_positions": 0,
        "current_exposure": Decimal("0"),
    }
    values.update(overrides)
    return TradeRequest(**values)


def test_approves_valid_trade():
    result = RiskManagementEngine().evaluate(make_request())

    assert result.approved
    assert result.quantity == 5
    assert result.estimated_stop_risk == Decimal("25")


def test_rejects_invalid_stop():
    result = RiskManagementEngine().evaluate(
        make_request(stop_loss=Decimal("205"))
    )

    assert not result.approved
    assert result.reason == "INVALID_LONG_STOP_LOSS"


def test_rejects_daily_loss_limit():
    result = RiskManagementEngine().evaluate(
        make_request(daily_realized_pnl=Decimal("-100"))
    )

    assert not result.approved
    assert result.reason == "DAILY_LOSS_LIMIT_REACHED"


def test_rejects_max_positions():
    result = RiskManagementEngine().evaluate(
        make_request(open_positions=1)
    )

    assert not result.approved
    assert result.reason == "MAX_OPEN_POSITIONS_REACHED"


def test_prevents_duplicate_orders():
    engine = RiskManagementEngine()

    first = engine.evaluate(make_request())
    second = engine.evaluate(make_request())

    assert first.approved
    assert not second.approved
    assert second.reason == "DUPLICATE_ORDER"


def test_emergency_stop():
    engine = RiskManagementEngine()
    engine.emergency_stop()

    result = engine.evaluate(make_request())

    assert not result.approved
    assert result.reason == "EMERGENCY_STOP_ACTIVE"


def test_rejects_insufficient_funds():
    result = RiskManagementEngine().evaluate(
        make_request(available_cash=Decimal("100"))
    )

    assert not result.approved


def test_limits_position_to_available_cash():
    result = RiskManagementEngine().evaluate(
        make_request(available_cash=Decimal("450"))
    )

    assert result.approved
    assert result.quantity == 2