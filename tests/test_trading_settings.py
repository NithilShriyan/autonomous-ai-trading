import yaml
import pytest

from backend.core.trading_settings import (
    TradingSettings,
    load_trading_settings,
)


def test_default_trading_settings_are_safe_and_complete():
    settings = load_trading_settings()

    assert settings.mode == "DISABLED"
    assert settings.broker.product == "DELIVERY"
    assert settings.broker.timeframe == "1d"
    assert settings.broker.symbols == []
    assert settings.hmm.min_train_bars == 504
    assert settings.strategy.allow_low_vol_leverage is False
    assert settings.risk.max_exposure == 0.80
    assert settings.backtest.risk_free_rate is None


def test_settings_reject_product_timeframe_mismatch():
    with pytest.raises(ValueError, match="requires timeframe"):
        TradingSettings.model_validate(
            {
                "broker": {
                    "product": "DELIVERY",
                    "timeframe": "5m",
                }
            }
        )


def test_settings_reject_risk_limits_that_invert_drawdown_actions():
    with pytest.raises(ValueError, match="daily_dd_reduce"):
        TradingSettings.model_validate(
            {"risk": {"daily_dd_reduce": 0.04, "daily_dd_halt": 0.03}}
        )


def test_settings_loader_uses_safe_yaml_parser(tmp_path):
    config_path = tmp_path / "settings.yaml"
    config_path.write_text(
        yaml.safe_dump({"mode": "DISABLED", "unexpected": "rejected"}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        load_trading_settings(config_path)


def test_watchlist_keeps_bse_instruments_distinct_for_supported_sources():
    settings = TradingSettings.model_validate(
        {
            "watchlist": [
                {"symbol": "RELIANCE", "exchange": "NSE"},
                {"symbol": "RELIANCE", "exchange": "BSE"},
                {"symbol": "SBIN", "exchange": "BSE", "active": False},
            ]
        }
    )

    assert settings.active_symbols == ["RELIANCE", "RELIANCE.BO"]


def test_backtest_capital_is_configurable_and_inr():
    settings = TradingSettings.model_validate(
        {"backtest": {"initial_capital": 123456, "currency": "INR"}}
    )

    assert settings.backtest.initial_capital == 123456
    assert settings.backtest.currency == "INR"
