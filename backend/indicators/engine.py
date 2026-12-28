import pandas as pd

from backend.indicators.momentum import rsi
from backend.indicators.trend import adx, ema, macd, supertrend
from backend.indicators.volatility import atr, bollinger_bands
from backend.indicators.volume import vwap
from backend.market_data.validator import validate_ohlcv


class IndicatorEngine:
    """Calculate all supported indicators from validated OHLCV data."""

    def calculate_all(self, data: pd.DataFrame) -> pd.DataFrame:
        result = validate_ohlcv(data)

        close = result["close"]

        for period in [9, 21, 50, 200]:
            result[f"ema_{period}"] = ema(close, period)

        result["rsi_14"] = rsi(close, 14)

        result = pd.concat(
            [result, macd(close)],
            axis=1,
        )

        result = pd.concat(
            [result, bollinger_bands(close)],
            axis=1,
        )

        result["atr_14"] = atr(result, 14)

        result = pd.concat(
            [result, supertrend(result)],
            axis=1,
        )

        result = pd.concat(
            [result, adx(result)],
            axis=1,
        )

        result["vwap"] = vwap(result)

        return result