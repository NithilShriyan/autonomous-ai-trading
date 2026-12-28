import numpy as np
import pandas as pd


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Calculate RSI using Wilder-style smoothing."""

    if period < 2:
        raise ValueError("RSI period must be at least 2.")

    delta = close.astype(float).diff()

    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    average_gain = gain.ewm(
        alpha=1 / period,
        adjust=False,
        min_periods=period,
    ).mean()

    average_loss = loss.ewm(
        alpha=1 / period,
        adjust=False,
        min_periods=period,
    ).mean()

    relative_strength = average_gain / average_loss.replace(0, np.nan)

    result = 100 - (100 / (1 + relative_strength))

    result = result.mask(
        (average_loss == 0) & (average_gain > 0),
        100.0,
    )

    result = result.mask(
        (average_loss == 0) & (average_gain == 0),
        50.0,
    )

    return result