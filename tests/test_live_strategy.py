from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from backend.trading_worker.live_strategy import (
    LiveStrategyConfig,
    evaluate_signal,
    load_live_strategy,
)


IST = ZoneInfo("Asia/Kolkata")


def make_config(**updates):
    values = {
        "name": "test strategy",
        "enabled": True,
        "ema_fast_period": 2,
        "ema_slow_period": 3,
        "rsi_period": 2,
        "entry_rsi_min": Decimal("50"),
        "exit_rsi_max": Decimal("40"),
    }
    values.update(updates)
    return LiveStrategyConfig(**values)


def make_candles(closes, start="2026-12-30T09:00:00+05:30"):
    timestamp = datetime.fromisoformat(start)
    rows = []
    for close in closes:
        price = Decimal(str(close))
        rows.append(
            [
                timestamp.isoformat(),
                str(price),
                str(price + 1),
                str(price - 1),
                str(price),
                "100",
            ]
        )
        timestamp += timedelta(minutes=5)
    return rows


def test_bullish_ema_cross_and_rsi_confirmation_returns_long_levels():
    signal = evaluate_signal(
        make_candles([10, 10, 10, 10, 9, 9, 10]),
        make_config(),
        now=datetime(2026, 12, 30, 10, 0, tzinfo=IST),
        has_open_position=False,
    )

    assert signal.action == "BUY"
    assert signal.reason == "EMA_BULLISH_CROSS_WITH_RSI_CONFIRMATION"
    assert signal.reference_price == Decimal("10")
    assert signal.stop_loss == Decimal("9.950")
    assert signal.target == Decimal("10.0750")


def test_disabled_config_never_emits_an_entry_signal():
    signal = evaluate_signal(
        make_candles([10, 10, 10, 10, 9, 9, 10, 12]),
        make_config(enabled=False),
        now=datetime(2026, 12, 30, 10, 0, tzinfo=IST),
        has_open_position=False,
    )

    assert signal.action == "NO_TRADE"
    assert signal.reason == "STRATEGY_DISABLED"


def test_incomplete_latest_candle_is_not_used_for_entry():
    candles = make_candles([10, 10, 10, 10, 9, 9, 9])
    candles.append(
        [
            "2026-12-30T09:58:00+05:30",
            "10",
            "12",
            "9",
            "12",
            "100",
        ]
    )

    signal = evaluate_signal(
        candles,
        make_config(),
        now=datetime(2026, 12, 30, 10, 0, tzinfo=IST),
        has_open_position=False,
    )

    assert signal.action == "NO_TRADE"
    assert signal.reason == "ENTRY_RULES_NOT_MET"


def test_square_off_closes_open_position_at_configured_time():
    signal = evaluate_signal(
        [],
        make_config(),
        now=datetime(2026, 12, 30, 15, 0, tzinfo=IST),
        has_open_position=True,
    )

    assert signal.action == "SELL"
    assert signal.reason == "INTRADAY_SQUARE_OFF"


def test_position_exit_checks_stop_before_target_when_both_touch_same_bar():
    signal = evaluate_signal(
        make_candles([10, 10, 10, 10, 9, 9, 9]),
        make_config(),
        now=datetime(2026, 12, 30, 10, 0, tzinfo=IST),
        has_open_position=True,
        position_stop_loss=Decimal("8.5"),
        position_target=Decimal("9.5"),
    )

    assert signal.action == "SELL"
    assert signal.reason == "STOP_LOSS_TRIGGERED"
    assert signal.reference_price == Decimal("8.5")


def test_unsorted_duplicate_or_invalid_strategy_input_fails_closed():
    candles = make_candles([10, 11])
    with pytest.raises(ValueError, match="CANDLE_ORDER_INVALID"):
        evaluate_signal(
            [candles[1], candles[0]],
            make_config(),
            now=datetime(2026, 12, 30, 10, 0, tzinfo=IST),
            has_open_position=False,
        )

    with pytest.raises(ValidationError):
        make_config(ema_fast_period=21, ema_slow_period=9)

    with pytest.raises(ValidationError):
        make_config(arbitrary_python="__import__('os').system('x')")


def test_live_strategy_file_loads_disabled_template():
    strategy = load_live_strategy("live_strategy.json")

    assert strategy.enabled is False
    assert strategy.dry_run is True
    assert strategy.symbols == []
