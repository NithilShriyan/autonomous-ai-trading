import pandas as pd

from backend.indicators import trend, volatility
from backend.market_regime.models import (
    MarketRegimeResult,
    TrendRegime,
    VolatilityRegime,
)


class MarketRegimeDetector:
    """
    Detect market regimes using technical indicators.

    This is a deterministic, rule-based classifier.
    It is not a machine learning prediction model.
    """

    def __init__(
        self,
        adx_threshold: float = 25.0,
        high_volatility_threshold: float = 0.035,
        low_volatility_threshold: float = 0.010,
        breakout_lookback: int = 20,
    ):
        self.adx_threshold = adx_threshold
        self.high_volatility_threshold = high_volatility_threshold
        self.low_volatility_threshold = low_volatility_threshold
        self.breakout_lookback = breakout_lookback

    def detect(
        self,
        data: pd.DataFrame,
        index: int,
    ) -> MarketRegimeResult:

        if index < 0 or index >= len(data):
            raise IndexError("Candle index is out of range.")

        row = data.iloc[index]

        required = [
            "close",
            "ema_21",
            "ema_50",
            "adx",
            "atr_14",
        ]

        missing = [
            column
            for column in required
            if column not in data.columns
        ]

        if missing:
            raise ValueError(
                f"Missing indicator columns: {missing}"
            )

        if row[required].isna().any():
            return MarketRegimeResult(
                trend=TrendRegime.UNCERTAIN,
                volatility=VolatilityRegime.UNKNOWN,
                breakout=False,
                confidence=0.0,
                explanation="Insufficient indicator history.",
            )

        close = float(row["close"])
        ema_21 = float(row["ema_21"])
        ema_50 = float(row["ema_50"])
        adx = float(row["adx"])
        atr = float(row["atr_14"])

        if (
            close > ema_21 > ema_50
            and adx >= self.adx_threshold
        ):
            trend = TrendRegime.STRONG_UPTREND

        elif (
            close < ema_21 < ema_50
            and adx >= self.adx_threshold
        ):
            trend = TrendRegime.STRONG_DOWNTREND

        elif adx < self.adx_threshold:
            trend = TrendRegime.SIDEWAYS

        else:
            trend = TrendRegime.UNCERTAIN

        atr_percent = atr / close

        if atr_percent >= self.high_volatility_threshold:
            volatility = VolatilityRegime.HIGH_VOLATILITY

        elif atr_percent <= self.low_volatility_threshold:
            volatility = VolatilityRegime.LOW_VOLATILITY

        else:
            volatility = VolatilityRegime.NORMAL_VOLATILITY

        breakout = False

        if index >= self.breakout_lookback:
            previous_high = data["high"].iloc[
                index - self.breakout_lookback:index
            ].max()

            previous_low = data["low"].iloc[
                index - self.breakout_lookback:index
            ].min()

            breakout = (
                close > previous_high
                or close < previous_low
            )

        confidence = min(
            max(adx / 50, 0.0),
            1.0,
        )

        explanation = (
            f"Trend={trend.value}, "
            f"Volatility={volatility.value}, "
            f"ADX={adx:.2f}, "
            f"ATR/Close={atr_percent:.4f}, "
            f"Breakout={breakout}"
        )

        return MarketRegimeResult(
            trend=trend,
            volatility=volatility,
            breakout=bool(breakout),
            confidence=float(confidence),
            explanation=explanation,
        )