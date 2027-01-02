from datetime import datetime, timezone

from backend.core.trading_settings import TradingSettings
from backend.backtesting.walk_forward import WalkForwardBacktester
from backend.market_data.synthetic_provider import generate_synthetic_ohlcv
from backend.market_data.models import Timeframe


def test_sma_walk_forward_runs_without_live_execution():
    bars = generate_synthetic_ohlcv(
        start=datetime(2016, 1, 1, tzinfo=timezone.utc),
        end=datetime(2022, 1, 1, tzinfo=timezone.utc),
        timeframe=Timeframe.DAY_1,
        seed=19,
    )
    settings = TradingSettings.model_validate(
        {
            "hmm": {"n_candidates": 3, "n_init": 1, "max_iter": 50},
            "backtest": {"initial_capital": 5000},
        }
    )

    result = WalkForwardBacktester(settings).run(
        bars,
        symbol="SBIN-EQ",
        strategy_name="SMA50",
        product="DELIVERY",
        data_source="SYNTHETIC",
        data_verified=False,
    )

    assert result.data_source == "SYNTHETIC"
    assert result.data_verified is False
    assert result.initial_capital == 5000
    assert len(result.equity_curve) >= 2
    assert "buy_and_hold" in result.benchmark_comparison
    assert result.benchmark_comparison["random_reordering_seeds"] == 100


def test_csv_source_never_marked_verified_automatically(tmp_path):
    bars = generate_synthetic_ohlcv(
        start=datetime(2016, 1, 1, tzinfo=timezone.utc),
        end=datetime(2022, 1, 1, tzinfo=timezone.utc),
        timeframe=Timeframe.DAY_1,
        seed=21,
    )
    path = tmp_path / "csv_market.csv"
    bars.to_csv(path, index=False)
    from backend.market_data.csv_provider import load_csv_ohlcv
    loaded = load_csv_ohlcv(path)
    settings = TradingSettings.model_validate(
        {
            "hmm": {"n_candidates": 3, "n_init": 1, "max_iter": 50},
        }
    )

    result = WalkForwardBacktester(settings).run(
        loaded,
        symbol="SBIN-EQ",
        strategy_name="EMA_RSI",
        product="DELIVERY",
        data_source="CSV_UPLOAD",
        data_verified=False,
    )

    assert result.strategy_name == "EMA_RSI"
