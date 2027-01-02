"""Causal feature transformations for volatility-regime modeling."""

import numpy as np
import pandas as pd

from backend.indicators.momentum import rsi
from backend.indicators.trend import adx
from backend.indicators.volatility import atr
from backend.market_data.validator import validate_ohlcv


FEATURE_COLUMNS = (
    "log_return_1",
    "log_return_5",
    "log_return_20",
    "realized_volatility_20",
    "volatility_ratio_5_20",
    "volume_zscore_50",
    "volume_trend_10",
    "adx_14",
    "sma_50_slope",
    "rsi_14",
    "distance_sma_200_pct",
    "roc_10",
    "roc_20",
    "atr_14_pct",
)


def _aligned_volume(
    bars: pd.DataFrame,
    volume_data: pd.DataFrame | None,
) -> pd.Series:
    if volume_data is None:
        volume = bars["volume"].astype(float)
        if (volume == 0).all():
            raise ValueError(
                "VOLUME_DATA_REQUIRED_FOR_ZERO_VOLUME_MARKET_PROXY"
            )
        return volume.set_axis(pd.DatetimeIndex(bars["timestamp"]))

    if not {"timestamp", "volume"}.issubset(volume_data.columns):
        raise ValueError("Volume source requires timestamp and volume columns")
    proxy = volume_data[["timestamp", "volume"]].copy()
    proxy["timestamp"] = pd.to_datetime(
        proxy["timestamp"],
        utc=True,
        errors="coerce",
    )
    proxy["volume"] = pd.to_numeric(proxy["volume"], errors="coerce")
    if (
        proxy["timestamp"].isna().any()
        or proxy["timestamp"].duplicated().any()
        or proxy["volume"].isna().any()
        or not np.isfinite(proxy["volume"].to_numpy(dtype=float)).all()
        or (proxy["volume"] < 0).any()
    ):
        raise ValueError("Volume source contains invalid observations")
    proxy = proxy.set_index("timestamp")["volume"]
    timestamps = pd.DatetimeIndex(bars["timestamp"])
    aligned = proxy.reindex(timestamps)
    if aligned.isna().any():
        raise ValueError("Volume source does not cover every market bar")
    if (aligned == 0).all():
        raise ValueError("Volume source has no traded volume")
    return aligned.set_axis(timestamps).astype(float)


def create_raw_regime_features(
    data: pd.DataFrame,
    volume_data: pd.DataFrame | None = None,
    *,
    timeframe: str = "1d",
) -> pd.DataFrame:
    """Create raw causal features; an ETF can supply volume for an index proxy."""
    if timeframe not in {"1d", "5m"}:
        raise ValueError("REGIME_FEATURE_TIMEFRAME_INVALID")
    bars = validate_ohlcv(data)
    prices_and_volume = bars[
        ["open", "high", "low", "close", "volume"]
    ].to_numpy(dtype=float)
    if not np.isfinite(prices_and_volume).all():
        raise ValueError("OHLCV values must be finite")
    timestamps = pd.DatetimeIndex(bars["timestamp"])
    close = bars["close"].astype(float).set_axis(timestamps)
    high_low_data = bars.set_axis(timestamps)
    volume = _aligned_volume(bars, volume_data)
    log_close = np.log(close)
    returns_1 = log_close.diff()
    if timeframe == "5m":
        session = pd.Series(timestamps.date, index=timestamps)
        returns_1 = returns_1.mask(session.ne(session.shift()))
    volatility_5 = returns_1.rolling(5, min_periods=5).std(ddof=0)
    volatility_20 = returns_1.rolling(20, min_periods=20).std(ddof=0)
    volume_mean_50 = volume.rolling(50, min_periods=50).mean()
    volume_std_50 = volume.rolling(50, min_periods=50).std(ddof=0)
    volume_sma_10 = volume.rolling(10, min_periods=10).mean()
    centered_periods = np.arange(10, dtype=float) - 4.5
    volume_slope_10 = volume.rolling(10, min_periods=10).apply(
        lambda values: np.dot(values, centered_periods) / 82.5,
        raw=True,
    ) / volume_sma_10.where(volume_sma_10 > 0)
    sma_50 = close.rolling(50, min_periods=50).mean()
    sma_200 = close.rolling(200, min_periods=200).mean()
    rsi_14 = rsi(close, 14)
    adx_14 = adx(high_low_data, 14)["adx"]
    atr_14 = atr(high_low_data, 14)

    features = pd.DataFrame(
        {
            "log_return_1": returns_1,
            "log_return_5": (
                returns_1.rolling(5, min_periods=5).sum()
                if timeframe == "5m"
                else log_close.diff(5)
            ),
            "log_return_20": (
                returns_1.rolling(20, min_periods=20).sum()
                if timeframe == "5m"
                else log_close.diff(20)
            ),
            "realized_volatility_20": volatility_20,
            "volatility_ratio_5_20": (
                volatility_5 / volatility_20.where(volatility_20 > 0)
            ),
            "volume_zscore_50": (
                (volume - volume_mean_50)
                / volume_std_50.where(volume_std_50 > 0)
            ),
            "volume_trend_10": volume_slope_10,
            "adx_14": adx_14,
            "sma_50_slope": sma_50.pct_change(fill_method=None),
            "rsi_14": rsi_14,
            "distance_sma_200_pct": (close / sma_200 - 1) * 100,
            "roc_10": close.pct_change(10, fill_method=None),
            "roc_20": close.pct_change(20, fill_method=None),
            "atr_14_pct": atr_14 / close,
        },
        index=timestamps,
    )
    features = features.loc[:, list(FEATURE_COLUMNS)]
    return features.replace([np.inf, -np.inf], np.nan)


def standardize_regime_features(
    features: pd.DataFrame,
    window: int = 252,
) -> pd.DataFrame:
    """Z-score each feature using only its trailing window, including this bar."""
    if window < 2:
        raise ValueError("Standardization window must be at least 2")
    if features.empty:
        raise ValueError("Features cannot be empty")
    if not features.columns.is_unique:
        raise ValueError("Feature column names must be unique")
    numeric = features.apply(pd.to_numeric, errors="raise").astype(float)
    if np.isinf(numeric.to_numpy()).any():
        raise ValueError("Features cannot contain infinite values")
    rolling = numeric.rolling(window=window, min_periods=window)
    means = rolling.mean()
    deviations = rolling.std(ddof=0)
    standardized = (numeric - means) / deviations.where(deviations > 0)
    return standardized.replace([np.inf, -np.inf], np.nan)


def create_regime_features(
    data: pd.DataFrame,
    volume_data: pd.DataFrame | None = None,
    window: int = 252,
    *,
    timeframe: str = "1d",
) -> pd.DataFrame:
    """Create the standardized, causal features consumed by the future HMM."""
    raw_features = create_raw_regime_features(
        data,
        volume_data,
        timeframe=timeframe,
    )
    return standardize_regime_features(raw_features, window=window)
