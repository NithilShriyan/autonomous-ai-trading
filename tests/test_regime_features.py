import numpy as np
import pandas as pd
import pandas.testing as pdt
import pytest

from backend.market_regime.feature_engineering import (
    FEATURE_COLUMNS,
    create_raw_regime_features,
    create_regime_features,
    standardize_regime_features,
)


def make_bars(count=800, *, zero_volume=False):
    index = np.arange(count)
    close = 100 + index * 0.025 + np.sin(index / 7)
    timestamps = pd.date_range(
        "2023-01-01",
        periods=count,
        freq="1D",
        tz="UTC",
    )
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close - 0.1,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": np.zeros(count) if zero_volume else 1000 + index % 31,
        }
    )


def test_regime_features_are_causal_when_future_bars_are_appended():
    bars = make_bars()
    cutoff = 650

    short = create_regime_features(bars.iloc[:cutoff])
    long = create_regime_features(bars)

    pdt.assert_frame_equal(short, long.iloc[:cutoff])
    assert tuple(short.columns) == FEATURE_COLUMNS
    assert short.iloc[-1].notna().all()


def test_zero_volume_index_requires_and_accepts_aligned_etf_volume():
    bars = make_bars(zero_volume=True)

    with pytest.raises(ValueError, match="VOLUME_DATA_REQUIRED"):
        create_raw_regime_features(bars)

    volume = bars[["timestamp"]].copy()
    volume["volume"] = 500 + np.arange(len(bars)) % 19
    features = create_raw_regime_features(bars, volume_data=volume)

    assert features["volume_zscore_50"].notna().any()


def test_constant_features_do_not_create_infinite_z_scores():
    features = pd.DataFrame(
        {
            "constant": np.ones(10),
            "changing": np.arange(10, dtype=float),
        }
    )

    standardized = standardize_regime_features(features, window=4)

    assert not np.isinf(standardized.to_numpy()).any()
    assert standardized["constant"].isna().all()
    assert standardized["changing"].notna().any()


def test_regime_features_reject_nonfinite_market_values():
    bars = make_bars()
    bars.loc[10, "open"] = np.inf
    bars.loc[10, "high"] = np.inf
    bars.loc[10, "close"] = np.inf

    with pytest.raises(ValueError, match="must be finite"):
        create_raw_regime_features(bars)


def test_standardizer_rejects_non_numeric_values():
    features = pd.DataFrame({"bad": ["not-a-number"] * 3})

    with pytest.raises(ValueError):
        standardize_regime_features(features, window=2)
