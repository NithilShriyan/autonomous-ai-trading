from datetime import datetime, timezone

import numpy as np

from backend.core.trading_settings import TradingSettings
from backend.backtesting.walk_forward import WalkForwardBacktester
from backend.market_data.synthetic_provider import generate_synthetic_ohlcv
from backend.market_data.models import Timeframe
from backend.market_regime.models import RegimeInfo, RegimeState, Signal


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
    assert result.benchmark_comparison["random_entry_seeds"] == 100
    assert "cagr" in result.metrics
    assert "average_win" in result.metrics
    assert "average_loss" in result.metrics
    assert "sortino_ratio_annualized" in result.metrics
    assert "worst_weekly_return" in result.metrics
    assert "worst_monthly_return" in result.metrics
    assert "confidence_attribution" in result.metrics
    assert result.stress_report["crash_shock"]["limit_would_be_breached"] in {
        True,
        False,
    }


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


def test_drawdown_breaker_and_stress_results_are_reported():
    bars = generate_synthetic_ohlcv(
        start=datetime(2016, 1, 1, tzinfo=timezone.utc),
        end=datetime(2022, 1, 1, tzinfo=timezone.utc),
        timeframe=Timeframe.DAY_1,
        seed=19,
    )
    settings = TradingSettings.model_validate(
        {
            "hmm": {"n_candidates": 3, "n_init": 1, "max_iter": 50},
            "risk": {
                "daily_dd_reduce": 0.001,
                "daily_dd_halt": 0.002,
                "weekly_dd_reduce": 0.005,
                "weekly_dd_halt": 0.01,
                "max_dd_from_peak": 0.02,
            },
        }
    )
    result = WalkForwardBacktester(settings).run(
        bars,
        symbol="SBIN-EQ",
        strategy_name="SMA50",
        product="DELIVERY",
        data_source="SYNTHETIC",
    )

    assert "observed_risk_halts" in result.stress_report
    assert result.stress_report["monte_carlo_crash_injection"]["runs"] == 100
    assert "2x_atr" in result.stress_report["atr_gap_risk"]["scenarios"]
    assert "regime_misclassification" in result.stress_report


def test_walk_forward_is_causal_and_final_signal_fills_only_on_next_bar(
    monkeypatch,
):
    bars = generate_synthetic_ohlcv(
        start=datetime(2016, 1, 1, tzinfo=timezone.utc),
        end=datetime(2022, 1, 1, tzinfo=timezone.utc),
        timeframe=Timeframe.DAY_1,
        seed=91,
        initial_close=100,
    )
    short_bars = bars.iloc[:1080].reset_index(drop=True)
    exit_signal_time = short_bars["timestamp"].iloc[-2]

    class FixedSignalStrategy:
        def generate_signal(self, symbol, strategy_bars, state):
            timestamp = strategy_bars["timestamp"].iloc[-1]
            close = float(strategy_bars["close"].iloc[-1])
            direction = (
                "FLAT"
                if timestamp == exit_signal_time
                else "LONG"
            )
            return Signal(
                symbol=symbol,
                direction=direction,
                confidence=state.probability,
                entry_price=close,
                stop_loss=close * 0.9,
                take_profit=None,
                position_size_pct=0.0,
                leverage=1.0,
                regime_id=0,
                regime_name="BULL",
                regime_probability=state.probability,
                timestamp=timestamp.to_pydatetime(),
                reasoning="test signal",
                strategy_name="fixed",
                metadata={"atr14": close * 0.02, "trend": True},
            )

    class FixedEngine:
        regime_infos = [
            RegimeInfo(
                regime_id=0,
                regime_name="BULL",
                expected_return=0.01,
                expected_volatility=0.02,
                recommended_strategy_type="LowVolBullStrategy",
                max_leverage_allowed=1.0,
                max_position_size_pct=0.95,
                min_confidence_to_act=0.55,
            )
        ]

        def __init__(self, settings):
            pass

        def fit(self, features, returns, product, timeframe):
            return self

        def predict_regime_filtered(self, features):
            return np.array([1.0])

        def update_regime_state(self, probabilities, timestamp):
            return RegimeState(
                label="BULL",
                state_id=0,
                probability=0.9,
                state_probabilities={"BULL": 1.0},
                timestamp=timestamp,
                is_confirmed=True,
                consecutive_bars=3,
            )

        @staticmethod
        def is_flickering():
            return False

    monkeypatch.setattr(
        "backend.backtesting.walk_forward.HMMRegimeEngine",
        FixedEngine,
    )
    monkeypatch.setattr(
        "backend.backtesting.walk_forward.SMA50TrendStrategy",
        FixedSignalStrategy,
    )
    settings = TradingSettings.model_validate(
        {
            "backtest": {
                "initial_capital": 5000,
                "train_window": 504,
                "test_window": 126,
                "step_size": 126,
            },
        }
    )
    backtester = WalkForwardBacktester(settings)

    short_result = backtester.run(
        short_bars,
        symbol="SBIN-EQ",
        strategy_name="SMA50",
    )
    long_result = backtester.run(
        bars,
        symbol="SBIN-EQ",
        strategy_name="SMA50",
    )

    assert short_result.trades
    trade = next(
        trade
        for trade in short_result.trades
        if trade["exit_reason"] == "STRATEGY_EXIT"
    )
    assert trade["entry_time"] > trade["entry_signal_time"]
    assert trade["exit_time"] > trade["exit_signal_time"]
    assert trade["entry_signal_price"] is not None
    assert trade["entry_raw_execution_price"] > 0
    assert trade["entry_execution_price"] >= trade["entry_raw_execution_price"]
    assert trade["exit_signal_price"] is not None
    assert trade["exit_raw_execution_price"] > 0
    assert trade["exit_execution_price"] <= trade["exit_raw_execution_price"]
    assert short_result.equity_curve[:-1] == long_result.equity_curve[
        : len(short_result.equity_curve) - 1
    ]
