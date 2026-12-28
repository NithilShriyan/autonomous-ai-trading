import pandas as pd


def vwap(data: pd.DataFrame) -> pd.Series:
    """
    Calculate session-based VWAP.

    Timestamps are converted to Asia/Kolkata dates.
    """

    timestamps = pd.to_datetime(
        data["timestamp"],
        utc=True,
    ).dt.tz_convert("Asia/Kolkata")

    session = timestamps.dt.date

    typical_price = (
        data["high"].astype(float)
        + data["low"].astype(float)
        + data["close"].astype(float)
    ) / 3

    volume = data["volume"].astype(float)

    cumulative_price_volume = (
        (typical_price * volume)
        .groupby(session)
        .cumsum()
    )

    cumulative_volume = volume.groupby(session).cumsum()

    return cumulative_price_volume / cumulative_volume.replace(
        0, float("nan")
    )