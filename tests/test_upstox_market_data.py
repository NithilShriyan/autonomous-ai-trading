import pytest

from backend.trading_worker.upstox_market_data import (
    UpstoxMarketDataProvider,
    UpstoxMarketDataError,
)


def test_missing_token_rejected():
    with pytest.raises(ValueError):
        UpstoxMarketDataProvider(
            access_token=""
        )


def test_missing_instrument_key_rejected():
    provider = UpstoxMarketDataProvider(
        access_token="TEST_TOKEN"
    )

    with pytest.raises(UpstoxMarketDataError):
        provider.get_snapshot(
            instrument_key="",
            symbol="TEST",
        )