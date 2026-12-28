import pytest
from pydantic import ValidationError

from backend.core.config import Settings


def test_paper_trading_default():
    settings = Settings(_env_file=None)

    assert settings.trading_mode == "PAPER"
    assert settings.live_trading_enabled is False


def test_live_trading_blocked():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            trading_mode="LIVE",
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