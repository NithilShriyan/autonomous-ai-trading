import numpy as np
import pandas as pd


def ema(close: pd.Series, period: int) -> pd.Series:
    """Calculate Exponential Moving Average."""

    if period < 1:
        raise ValueError("EMA period must be positive.")

    return close.ewm(
        span=period,
        adjust=False,
        min_periods=period,
    ).mean()


def macd(
    close: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> pd.DataFrame:
    """Calculate MACD line, signal line and histogram."""

    if not 0 < fast < slow or signal < 1:
        raise ValueError("Invalid MACD parameters.")

    fast_ema = ema(close, fast)
    slow_ema = ema(close, slow)

    macd_line = fast_ema - slow_ema

    signal_line = macd_line.ewm(
        span=signal,
        adjust=False,
        min_periods=signal,
    ).mean()

    histogram = macd_line - signal_line

    return pd.DataFrame(
        {
            "macd": macd_line,
            "macd_signal": signal_line,
            "macd_histogram": histogram,
        }
    )


def supertrend(
    data: pd.DataFrame,
    period: int = 10,
    multiplier: float = 3.0,
) -> pd.DataFrame:
    """Calculate ATR-based Supertrend."""

    if period < 1 or multiplier <= 0:
        raise ValueError("Invalid Supertrend parameters.")

    from backend.indicators.volatility import atr

    high = data["high"].astype(float)
    low = data["low"].astype(float)
    close = data["close"].astype(float)

    atr_values = atr(data, period)

    midpoint = (high + low) / 2

    upper = midpoint + multiplier * atr_values
    lower = midpoint - multiplier * atr_values

    final_upper = upper.copy()
    final_lower = lower.copy()

    trend = pd.Series(0, index=data.index, dtype=int)
    line = pd.Series(np.nan, index=data.index, dtype=float)

    for i in range(1, len(data)):
        if pd.isna(atr_values.iloc[i]):
            continue

        if pd.isna(atr_values.iloc[i - 1]):
            trend.iloc[i] = 1
            line.iloc[i] = final_lower.iloc[i]
            continue

        if (
            upper.iloc[i] < final_upper.iloc[i - 1]
            or close.iloc[i - 1] > final_upper.iloc[i - 1]
        ):
            final_upper.iloc[i] = upper.iloc[i]
        else:
            final_upper.iloc[i] = final_upper.iloc[i - 1]

        if (
            lower.iloc[i] > final_lower.iloc[i - 1]
            or close.iloc[i - 1] < final_lower.iloc[i - 1]
        ):
            final_lower.iloc[i] = lower.iloc[i]
        else:
            final_lower.iloc[i] = final_lower.iloc[i - 1]

        previous_trend = trend.iloc[i - 1]

        if previous_trend == 1:
            trend.iloc[i] = (
                -1 if close.iloc[i] < final_lower.iloc[i] else 1
            )
        else:
            trend.iloc[i] = (
                1 if close.iloc[i] > final_upper.iloc[i] else -1
            )

        line.iloc[i] = (
            final_lower.iloc[i]
            if trend.iloc[i] == 1
            else final_upper.iloc[i]
        )

    return pd.DataFrame(
        {
            "supertrend": line,
            "supertrend_direction": trend,
        }
    )


def adx(
    data: pd.DataFrame,
    period: int = 14,
) -> pd.DataFrame:
    """Calculate ADX and directional indicators."""

    if period < 2:
        raise ValueError("ADX period must be at least 2.")

    high = data["high"].astype(float)
    low = data["low"].astype(float)

    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = pd.Series(
        np.where(
            (up_move > down_move) & (up_move > 0),
            up_move,
            0.0,
        ),
        index=data.index,
    )

    minus_dm = pd.Series(
        np.where(
            (down_move > up_move) & (down_move > 0),
            down_move,
            0.0,
        ),
        index=data.index,
    )

    from backend.indicators.volatility import true_range

    tr = true_range(data)

    alpha = 1 / period

    smoothed_tr = tr.ewm(
        alpha=alpha,
        adjust=False,
        min_periods=period,
    ).mean()

    smoothed_plus_dm = plus_dm.ewm(
        alpha=alpha,
        adjust=False,
        min_periods=period,
    ).mean()

    smoothed_minus_dm = minus_dm.ewm(
        alpha=alpha,
        adjust=False,
        min_periods=period,
    ).mean()

    plus_di = 100 * smoothed_plus_dm / smoothed_tr.replace(0, np.nan)
    minus_di = 100 * smoothed_minus_dm / smoothed_tr.replace(0, np.nan)

    denominator = (plus_di + minus_di).replace(0, np.nan)

    dx = 100 * (plus_di - minus_di).abs() / denominator

    adx_values = dx.ewm(
        alpha=alpha,
        adjust=False,
        min_periods=period,
    ).mean()

    return pd.DataFrame(
        {
            "adx": adx_values,
            "plus_di": plus_di,
            "minus_di": minus_di,
        }
    )