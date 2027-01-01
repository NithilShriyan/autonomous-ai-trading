from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.core.config import Settings
from backend.risk_management.configuration import configured_risk_settings


def test_trading_defaults_to_disabled():
    settings = Settings(_env_file=None)

    assert settings.trading_mode == "DISABLED"
    assert settings.live_trading_enabled is False


def test_auto_trading_blocked_without_explicit_enablement():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            trading_mode="AUTO",
        )


def test_auto_mode_requires_explicit_enablement():
    settings = Settings(
        _env_file=None,
        trading_mode="AUTO",
        live_trading_enabled=True,
    )

    assert settings.live_trading_enabled is True


def test_live_order_enablement_is_rejected_outside_auto_mode():
    with pytest.raises(ValidationError, match="TRADING_MODE=AUTO"):
        Settings(
            _env_file=None,
            trading_mode="MANUAL",
            live_trading_enabled=True,
        )


def test_invalid_capital():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            initial_capital=-5000,
        )


def test_invalid_risk():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            risk_per_trade_percent=150,
        )


def test_infinite_live_order_cap_is_rejected():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            max_live_order_value=float("inf"),
        )


def test_risk_settings_follow_application_configuration():
    settings = Settings(
        _env_file=None,
        initial_capital=12000,
        risk_per_trade_percent=0.25,
        max_daily_loss_percent=1,
        max_exposure_percent=50,
        max_open_positions=2,
    )

    risk = configured_risk_settings(settings)

    assert risk.risk_per_trade_pct == Decimal("0.25")
    assert risk.max_daily_loss_pct == Decimal("1")
    assert risk.max_exposure_pct == Decimal("50")
    assert risk.max_open_positions == 2
    assert risk.max_trade_value == Decimal("12000")