from datetime import datetime

import numpy as np
import pandas as pd

from backend.market_data.models import Timeframe
from backend.market_data.providers import MarketDataProvider
from backend.market_data.validator import validate_ohlcv


TIMEFRAME_FREQUENCIES = {
    Timeframe.MINUTE_5: "5min",
    Timeframe.MINUTE_15: "15min",
    Timeframe.HOUR_1: "1h",
    Timeframe.DAY_1: "1D",
}


class SimulatedMarketDataProvider(MarketDataProvider):
    """
    Generate reproducible synthetic OHLCV data.

    This data is for testing only.
    It does not represent real NSE prices.
    """

    def __init__(self, seed: int = 42):
        self.seed = seed

    def get_historical_data(
        self,
        instrument: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:

        if not instrument.strip():
            raise ValueError("Instrument cannot be empty.")

        if start.tzinfo is None or end.tzinfo is None:
            raise ValueError(
                "Start and end must be timezone-aware."
            )

        if start >= end:
            raise ValueError(
                "Start must be earlier than end."
            )

        timestamps = pd.date_range(
            start=start,
            end=end,
            freq=TIMEFRAME_FREQUENCIES[timeframe],
            inclusive="left",
        )

        if timestamps.empty:
            raise ValueError(
                "No candles available for the requested period."
            )

        rng = np.random.default_rng(self.seed)

        returns = rng.normal(
            loc=0.0001,
            scale=0.01,
            size=len(timestamps),
        )

        close = 200 * np.exp(np.cumsum(returns))

        open_prices = np.concatenate(
            ([200.0], close[:-1])
        )

        high = np.maximum(open_prices, close) * (
            1 + rng.uniform(0, 0.005, len(timestamps))
        )

        low = np.minimum(open_prices, close) * (
            1 - rng.uniform(0, 0.005, len(timestamps))
        )

        volume = rng.integers(
            low=1000,
            high=100000,
            size=len(timestamps),
        )

        data = pd.DataFrame(
            {
                "timestamp": timestamps,
                "open": open_prices,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
            }
        )

        return validate_ohlcv(data)