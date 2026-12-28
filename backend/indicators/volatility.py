import pandas as pd


def true_range(data: pd.DataFrame) -> pd.Series:
    """Calculate True Range."""

    high = data["high"].astype(float)
    low = data["low"].astype(float)
    previous_close = data["close"].astype(float).shift(1)

    ranges = pd.concat(
        [
            high - low,
            (high - previous_close).abs(),
            (low - previous_close).abs(),
        ],
        axis=1,
    )

    return ranges.max(axis=1)


def atr(
    data: pd.DataFrame,
    period: int = 14,
) -> pd.Series:
    """Calculate Average True Range."""

    if period < 1:
        raise ValueError("ATR period must be positive.")

    tr = true_range(data)

    return tr.ewm(
        alpha=1 / period,
        adjust=False,
        min_periods=period,
    ).mean()


def bollinger_bands(
    close: pd.Series,
    period: int = 20,
    standard_deviations: float = 2.0,
) -> pd.DataFrame:
    """Calculate Bollinger Bands."""

    if period < 2 or standard_deviations <= 0:
        raise ValueError("Invalid Bollinger Band parameters.")

    middle = close.rolling(
        window=period,
        min_periods=period,
    ).mean()

    deviation = close.rolling(
        window=period,
        min_periods=period,
    ).std(ddof=0)

    upper = middle + standard_deviations * deviation
    lower = middle - standard_deviations * deviation

    return pd.DataFrame(
        {
            "bb_upper": upper,
            "bb_middle": middle,
            "bb_lower": lower,
        }
    )