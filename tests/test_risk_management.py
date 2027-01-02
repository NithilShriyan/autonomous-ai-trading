from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from backend.risk_management.engine import RiskManagementEngine
from backend.risk_management.models import (
    CircuitBreaker,
    RiskSettings,
    TradeRequest,
)
from backend.live_trading.engine import _quote_spread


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
    assert result.quantity == 3
    assert result.estimated_stop_risk == Decimal("15")


def test_rejects_invalid_stop():
    result = RiskManagementEngine().evaluate(
        make_request(stop_loss=Decimal("205"))
    )

    assert not result.approved
    assert result.reason == "INVALID_LONG_STOP_LOSS"


def test_rejects_daily_loss_limit():
    result = RiskManagementEngine().evaluate(
        make_request(daily_realized_pnl=Decimal("-151"))
    )

    assert not result.approved
    assert result.reason == "DAILY_LOSS_LIMIT_REACHED"


def test_daily_loss_above_reduce_threshold_half_sizes_but_not_halt():
    result = RiskManagementEngine().evaluate(
        make_request(daily_realized_pnl=Decimal("-101"))
    )

    assert result.approved
    assert result.status == "modified_signal"
    assert result.modifications["daily_loss_size_multiplier"] == "0.5"


def test_weekly_loss_above_halt_threshold_rejects():
    result = RiskManagementEngine().evaluate(
        make_request(weekly_realized_pnl=Decimal("-351"))
    )

    assert not result.approved
    assert result.reason == "WEEKLY_LOSS_LIMIT_REACHED"


def test_three_open_positions_force_modification():
    engine = RiskManagementEngine(
        RiskSettings(max_open_positions=5)
    )
    result = engine.evaluate(
        make_request(open_positions=3, current_positions=3)
    )

    assert result.approved
    assert result.modifications["open_position_leverage"] == "1.0x"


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


def test_rejects_wide_spread():
    result = RiskManagementEngine().evaluate(
        make_request(
            bid_price=Decimal("199"),
            ask_price=Decimal("202"),
        )
    )

    assert not result.approved
    assert result.reason == "BID_ASK_SPREAD_TOO_HIGH"


def test_rejects_duplicate_symbol_within_60_seconds():
    engine = RiskManagementEngine()
    now = datetime(2027, 1, 2, 10, 0, tzinfo=timezone.utc)

    first = engine.evaluate(
        make_request(
            order_id="ORDER-A",
            proposed_timestamp=now,
        )
    )
    second = engine.evaluate(
        make_request(
            order_id="ORDER-B",
            proposed_timestamp=now + timedelta(seconds=30),
        )
    )

    assert first.approved
    assert not second.approved
    assert second.reason == "DUPLICATE_SYMBOL_DIRECTION_WITHIN_WINDOW"


def test_overnight_order_is_capped_for_three_times_stop_gap():
    result = RiskManagementEngine().evaluate(
        make_request(
            overnight=True,
            entry_price=Decimal("200"),
            stop_loss=Decimal("190"),
            available_cash=Decimal("5000"),
            account_equity=Decimal("5000"),
        )
    )

    assert result.approved
    assert result.quantity == 2


def test_uncertainty_or_flicker_half_sizes():
    result = RiskManagementEngine().evaluate(
        make_request(
            uncertainty=True,
            flickering=True,
            stop_loss=Decimal("198"),
        )
    )

    assert result.approved
    assert result.status == "modified_signal"
    assert result.quantity == 3
    assert result.modifications["uncertainty_or_flicker_size_multiplier"] == "0.5"


def test_correlation_above_reject_threshold():
    result = RiskManagementEngine().evaluate(
        make_request(correlation=Decimal("0.90"))
    )

    assert not result.approved
    assert result.reason == "CORRELATION_REJECTED"


def test_correlation_above_reduce_threshold_half_sizes():
    result = RiskManagementEngine().evaluate(
        make_request(
            correlation=Decimal("0.75"),
            stop_loss=Decimal("198"),
        )
    )

    assert result.approved
    assert result.status == "modified_signal"
    assert result.modifications["correlation_size_multiplier"] == "0.5"


def test_sector_and_single_name_caps_are_reported(tmp_path):
    settings = RiskSettings(
        sector_map={"NSE_TEST": "Financials"},
        max_open_positions=5,
    )
    result = RiskManagementEngine(settings).evaluate(
        make_request(
            sector="Financials",
            sector_exposure=Decimal("1000"),
            account_equity=Decimal("5000"),
        )
    )

    assert result.approved
    assert result.quantity <= 3


def test_peak_drawdown_breaker_writes_lock(tmp_path):
    lock = tmp_path / "trading_halted.lock"
    breaker = CircuitBreaker(
        RiskSettings(halt_lock_path=str(lock)),
        initial_equity=Decimal("10000"),
    )

    triggers = breaker.check(
        Decimal("8900"),
        timestamp=datetime(2027, 1, 2, 10, 0, tzinfo=timezone.utc),
        positions={"NSE_TEST": {}},
        regime="HIGH",
    )

    assert "MAX_DRAWDOWN_FROM_PEAK" in triggers
    assert lock.exists()
    assert breaker.get_history()


def test_stop_modification_only_tightens():
    engine = RiskManagementEngine()

    accepted, tightened, reason = engine.modify_stop(
        "NSE_TEST",
        Decimal("195"),
        Decimal("196"),
    )
    rejected, _, reject_reason = engine.modify_stop(
        "NSE_TEST",
        Decimal("196"),
        Decimal("195"),
    )

    assert accepted
    assert tightened == Decimal("196")
    assert reason == "STOP_TIGHTENED"
    assert not rejected
    assert reject_reason == "STOP_LOOSENING_REJECTED"


def test_correlation_uses_configured_trailing_window():
    left = [float(value) for value in range(61)]
    right = [float(value) for value in range(61)]

    correlation = RiskManagementEngine.correlation(
        left,
        right,
        window_days=60,
    )

    assert correlation is not None
    assert correlation > Decimal("0.99")


def test_peak_lock_requires_explicit_owner_confirmation(tmp_path):
    lock = tmp_path / "trading_halted.lock"
    breaker = CircuitBreaker(
        RiskSettings(halt_lock_path=str(lock)),
        initial_equity=Decimal("10000"),
    )
    breaker.check(
        Decimal("8500"),
        timestamp=datetime(2027, 1, 2, 10, 0, tzinfo=timezone.utc),
    )
    assert lock.exists()

    try:
        breaker.clear_peak_lock("wrong")
    except PermissionError:
        pass
    else:
        raise AssertionError("Peak lock was cleared without confirmation")

    assert breaker.clear_peak_lock("CONFIRM_CLEAR_PEAK_LOCK")
    assert not lock.exists()


def test_circuit_breaker_update_tracks_current_equity(tmp_path):
    breaker = CircuitBreaker(
        RiskSettings(halt_lock_path=str(tmp_path / "trading_halted.lock")),
        initial_equity=Decimal("10000"),
    )

    breaker.update(Decimal("-500"))
    assert breaker.current_equity == Decimal("9500")

    breaker.update(Decimal("100"))
    assert breaker.current_equity == Decimal("9600")


def test_quote_spread_extracts_bid_and_ask():
    bid, ask = _quote_spread(
        {"ltp": "100", "bid": "99.60", "ask": "100.40"}
    )

    assert bid == Decimal("99.60")
    assert ask == Decimal("100.40")


def test_quote_spread_is_unavailable_when_fields_are_missing():
    bid, ask = _quote_spread({"ltp": "100"})

    assert bid is None
    assert ask is None