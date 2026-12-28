import pandas as pd


FEATURE_COLUMNS = [
    "ema_9",
    "ema_21",
    "ema_50",
    "rsi_14",
    "macd",
    "macd_signal",
    "atr_14",
    "adx",
    "volume",
]


def create_features(
    data: pd.DataFrame,
    prediction_horizon: int = 3,
) -> tuple[pd.DataFrame, pd.Series]:
    """
    Create features and future-return classification labels.

    Target:
        1 = price increases after prediction_horizon candles
        0 = otherwise
    """

    if prediction_horizon < 1:
        raise ValueError("Prediction horizon must be positive.")

    missing = [
        column
        for column in FEATURE_COLUMNS + ["close"]
        if column not in data.columns
    ]

    if missing:
        raise ValueError(
            f"Missing feature columns: {missing}"
        )

    features = data[FEATURE_COLUMNS].copy()

    future_close = data["close"].shift(
        -prediction_horizon
    )

    target = (
        future_close > data["close"]
    ).astype(int)

    valid = (
        features.notna().all(axis=1)
        & future_close.notna()
    )

    return (
        features.loc[valid].reset_index(drop=True),
        target.loc[valid].reset_index(drop=True),
    )