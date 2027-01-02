from datetime import date, time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from backend.backtesting.portfolio import (
    PortfolioWalkForwardBacktester,
    completed_bar_reaches,
    intraday_entry_is_allowed,
)
from backend.core.trading_settings import TradingSettings
from backend.market_data.trading_calendar import NSETradingCalendar
from backend.market_regime.feature_engineering import FEATURE_COLUMNS
from backend.market_regime.models import RegimeInfo, RegimeState, Signal


IST = ZoneInfo("Asia/Kolkata")


def test_intraday_entry_cutoff_uses_ist_and_is_strict():
    cutoff = time(14, 45)
    before = pd.Timestamp("2026-06-01 14:44", tz=IST).tz_convert("UTC")
    exact = pd.Timestamp("2026-06-01 14:45", tz=IST).tz_convert("UTC")
    after = pd.Timestamp("2026-06-01 14:50", tz=IST).tz_convert("UTC")

    assert intraday_entry_is_allowed(before, cutoff)
    assert not intraday_entry_is_allowed(exact, cutoff)
    assert not intraday_entry_is_allowed(after, cutoff)


def test_completed_five_minute_bar_triggers_squareoff_at_1500_ist():
    before = pd.Timestamp("2026-06-01 14:50", tz=IST).tz_convert("UTC")
    squareoff_bar = pd.Timestamp("2026-06-01 14:55", tz=IST).tz_convert("UTC")
    after = pd.Timestamp("2026-06-01 15:00", tz=IST).tz_convert("UTC")

    assert not completed_bar_reaches(before, time(15, 0))
    assert completed_bar_reaches(squareoff_bar, time(15, 0))
    assert not completed_bar_reaches(after, time(15, 0))


def test_nse_calendar_skips_weekends_and_configured_holidays():
    holiday = date(2026, 1, 26)
    calendar = NSETradingCalendar(frozenset({holiday}))

    assert not calendar.is_session_day(date(2026, 1, 24))
    assert not calendar.is_session_day(holiday)
    assert calendar.is_session_day(date(2026, 1, 27))
    assert calendar.next_session_day(date(2026, 1, 23)) == date(2026, 1, 27)


@pytest.mark.parametrize(
    ("timestamp", "holidays"),
    [
        ("2026-01-24T09:15:00+05:30", []),
        ("2026-01-26T09:15:00+05:30", ["2026-01-26"]),
    ],
)
def test_backtester_rejects_weekend_and_configured_holiday_data(
    timestamp,
    holidays,
):
    bars = _bars(pd.DatetimeIndex([pd.Timestamp(timestamp).tz_convert("UTC")]))
    settings = TradingSettings.model_validate(
        {"market_holidays": holidays}
    )

    with pytest.raises(
        ValueError,
        match="BACKTEST_DATA_CONTAINS_NON_TRADING_SESSION",
    ):
        PortfolioWalkForwardBacktester(settings).run(
            {"TEST": bars},
            market_proxy_bars=bars,
        )


def _five_minute_bars(session_count: int) -> pd.DataFrame:
    days = pd.bdate_range("2025-01-01", periods=session_count)
    timestamps = []
    for day in days:
        start = pd.Timestamp(day.date(), tz=IST) + pd.Timedelta(
            hours=9,
            minutes=15,
        )
        timestamps.extend(
            start + pd.Timedelta(minutes=5 * offset)
            for offset in range(75)
        )
    return _bars(pd.DatetimeIndex(timestamps).tz_convert("UTC"))


def _daily_bars(count: int) -> pd.DataFrame:
    timestamps = pd.bdate_range(
        "2018-01-01",
        periods=count,
        tz="UTC",
    )
    return _bars(timestamps)


def _bars(timestamps: pd.DatetimeIndex) -> pd.DataFrame:
    close = np.linspace(100, 120, len(timestamps))
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": np.full(len(timestamps), 1000.0),
        }
    )


class _FixedHMM:
    regime_infos = [
        RegimeInfo(
            regime_id=0,
            regime_name="LOW",
            expected_return=0.01,
            expected_volatility=0.02,
            recommended_strategy_type="LowVolBullStrategy",
            max_leverage_allowed=1.0,
            max_position_size_pct=0.95,
            min_confidence_to_act=0.55,
        )
    ]
    training_metadata = {"model_version": "test-model-v1"}

    def __init__(self, settings):
        pass

    def fit(self, features, returns, *, product, timeframe):
        return self

    def predict_regime_filtered(self, features):
        return np.array([[1.0]])

    def update_regime_state(self, probabilities, timestamp):
        return RegimeState(
            label="LOW",
            state_id=0,
            probability=0.95,
            state_probabilities={"LOW": 0.95},
            timestamp=timestamp,
            is_confirmed=True,
            consecutive_bars=3,
        )

    @staticmethod
    def is_flickering():
        return False


class _OneSignalOrchestrator:
    def __init__(self, settings, strategies, regime_infos, *, select_by_regime):
        self.trigger_time = None
        self.trigger_date = None

    def generate_signals(self, symbols, bars_by_symbol, state, is_flickering):
        output = []
        for symbol in symbols:
            latest = bars_by_symbol[symbol]["timestamp"].iloc[-1]
            local = pd.Timestamp(latest).tz_convert(IST)
            if self.trigger_date is not None and local.date() != self.trigger_date:
                continue
            if self.trigger_time is not None and local.time().replace(tzinfo=None) != self.trigger_time:
                continue
            if self.trigger_time is None and self.trigger_date is None:
                continue
            close = float(bars_by_symbol[symbol]["close"].iloc[-1])
            output.append(
                Signal(
                    symbol=symbol,
                    direction="LONG",
                    confidence=0.95,
                    entry_price=close,
                    stop_loss=close * 0.90,
                    take_profit=None,
                    position_size_pct=0.15,
                    leverage=1.0,
                    regime_id=0,
                    regime_name="LOW",
                    regime_probability=0.95,
                    timestamp=local.to_pydatetime(),
                    reasoning="test",
                    strategy_name="test-tier-strategy",
                    metadata={"trend": True},
                )
            )
        return output


def _patch_portfolio_runtime(monkeypatch, bars: pd.DataFrame, trigger_date, trigger_time):
    features = pd.DataFrame(
        np.ones((len(bars), len(FEATURE_COLUMNS))),
        index=pd.DatetimeIndex(bars["timestamp"]),
        columns=FEATURE_COLUMNS,
    )
    monkeypatch.setattr(
        "backend.backtesting.portfolio.create_regime_features",
        lambda *args, **kwargs: features,
    )
    monkeypatch.setattr(
        "backend.backtesting.portfolio.HMMRegimeEngine",
        _FixedHMM,
    )

    class FixedOrchestrator(_OneSignalOrchestrator):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.trigger_date = trigger_date
            self.trigger_time = trigger_time

    monkeypatch.setattr(
        "backend.backtesting.portfolio.StrategyOrchestrator",
        FixedOrchestrator,
    )


def test_intraday_position_is_mandatorily_squared_off_without_late_signal(
    monkeypatch,
):
    bars = _five_minute_bars(259)
    first_test_day = bars["timestamp"].dt.tz_convert(IST).iloc[9450].date()
    _patch_portfolio_runtime(
        monkeypatch,
        bars,
        first_test_day,
        time(14, 35),
    )
    settings = TradingSettings.model_validate(
        {
            "risk": {"max_daily_trades": 1000},
            "backtest": {
                "initial_capital": 50000,
                "train_window": 9450,
                "test_window": 9450,
                "step_size": 9450,
            },
        }
    )

    result = PortfolioWalkForwardBacktester(settings).run(
        {"TEST": bars},
        market_proxy_bars=bars,
        product="INTRADAY",
    )

    trade = next(
        trade
        for trade in result.trades
        if trade["exit_reason"] == "INTRADAY_MANDATORY_SQUARE_OFF"
    )
    entry = pd.Timestamp(trade["entry_time"]).tz_convert(IST)
    exit_time = pd.Timestamp(trade["exit_time"]).tz_convert(IST)
    assert entry.time().replace(tzinfo=None) == time(14, 40)
    assert exit_time.time().replace(tzinfo=None) == time(15, 0)
    assert entry.date() == exit_time.date()
    assert result.approval_ready is False
    assert "DELIVERY_EXECUTION_MODEL_NOT_CONFIRMED" not in (
        result.readiness_blockers
    )


@pytest.mark.parametrize(
    ("breaker_reason", "risk_settings"),
    [
        (
            "DAILY_DRAWDOWN_HALT",
            {
                "daily_dd_reduce": 0.005,
                "daily_dd_halt": 0.01,
                "weekly_dd_reduce": 0.05,
                "weekly_dd_halt": 0.07,
                "max_dd_from_peak": 0.10,
            },
        ),
        (
            "WEEKLY_DRAWDOWN_HALT",
            {
                "daily_dd_reduce": 0.50,
                "daily_dd_halt": 0.90,
                "weekly_dd_reduce": 0.005,
                "weekly_dd_halt": 0.01,
                "max_dd_from_peak": 0.90,
            },
        ),
        (
            "MAX_DRAWDOWN_FROM_PEAK",
            {
                "daily_dd_reduce": 0.50,
                "daily_dd_halt": 0.90,
                "weekly_dd_reduce": 0.50,
                "weekly_dd_halt": 0.90,
                "max_dd_from_peak": 0.01,
            },
        ),
    ],
)
def test_portfolio_loss_breakers_close_all_symbols(
    monkeypatch,
    breaker_reason,
    risk_settings,
):
    source = _daily_bars(1080)
    crash_index = 1042
    crash_price = float(source.loc[crash_index, "close"]) * 0.90
    source.loc[crash_index, ["open", "close"]] = crash_price
    source.loc[crash_index, "high"] = crash_price * 1.01
    source.loc[crash_index, "low"] = crash_price * 0.99
    _patch_portfolio_runtime(
        monkeypatch,
        source,
        trigger_date=None,
        trigger_time=None,
    )

    class AlwaysLongOrchestrator(_OneSignalOrchestrator):
        def generate_signals(self, symbols, bars_by_symbol, state, is_flickering):
            self.trigger_date = pd.Timestamp(
                bars_by_symbol[symbols[0]]["timestamp"].iloc[-1]
            ).tz_convert(IST).date()
            self.trigger_time = pd.Timestamp(
                bars_by_symbol[symbols[0]]["timestamp"].iloc[-1]
            ).tz_convert(IST).time().replace(tzinfo=None)
            return super().generate_signals(
                symbols,
                bars_by_symbol,
                state,
                is_flickering,
            )

    monkeypatch.setattr(
        "backend.backtesting.portfolio.StrategyOrchestrator",
        lambda *args, **kwargs: AlwaysLongOrchestrator(*args, **kwargs),
    )
    settings = TradingSettings.model_validate(
        {
            "risk": {
                "max_daily_trades": 100,
                **risk_settings,
            },
            "backtest": {
                "initial_capital": 50000,
                "train_window": 20,
                "test_window": 20,
                "step_size": 20,
            },
        }
    )

    result = PortfolioWalkForwardBacktester(settings).run(
        {"AAA": source, "BBB": source},
        market_proxy_bars=source,
    )

    assert any(
        event["reason"] == breaker_reason
        for event in result.risk_events
    )
    trigger_time = next(
        event["timestamp"]
        for event in result.risk_events
        if event["reason"] == breaker_reason
    )
    assert not any(
        event["side"] == "BUY"
        and event["quantity"] > 0
        and event["timestamp"] == trigger_time
        for event in result.rebalance_events
    )
    breaker_exits = [
        trade
        for trade in result.trades
        if trade["exit_reason"] == breaker_reason
    ]
    assert {trade["symbol"] for trade in breaker_exits} == {"AAA", "BBB"}


def test_portfolio_rebalances_shared_cash_when_allocation_deviates(monkeypatch):
    bars = _daily_bars(1080)
    _patch_portfolio_runtime(
        monkeypatch,
        bars,
        trigger_date=None,
        trigger_time=None,
    )

    class RebalanceOrchestrator(_OneSignalOrchestrator):
        def generate_signals(self, symbols, bars_by_symbol, state, is_flickering):
            output = []
            for symbol in symbols:
                symbol_bars = bars_by_symbol[symbol]
                if len(symbol_bars) not in {1041, 1043}:
                    continue
                close = float(symbol_bars["close"].iloc[-1])
                target = 0.15 if len(symbol_bars) == 1041 else 0.35
                output.append(
                    Signal(
                        symbol=symbol,
                        direction="LONG",
                        confidence=0.95,
                        entry_price=close,
                        stop_loss=close * 0.90,
                        take_profit=None,
                        position_size_pct=target,
                        leverage=1.0,
                        regime_id=0,
                        regime_name="LOW",
                        regime_probability=0.95,
                        timestamp=pd.Timestamp(
                            symbol_bars["timestamp"].iloc[-1]
                        ).to_pydatetime(),
                        reasoning="allocation test",
                        strategy_name="test-tier-strategy",
                        metadata={"trend": True},
                    )
                )
            return output

    monkeypatch.setattr(
        "backend.backtesting.portfolio.StrategyOrchestrator",
        RebalanceOrchestrator,
    )
    settings = TradingSettings.model_validate(
        {
            "risk": {
                "max_risk_per_trade": 0.50,
                "max_exposure": 0.80,
                "max_single_position": 0.40,
            },
            "backtest": {
                "initial_capital": 50000,
                "train_window": 20,
                "test_window": 20,
                "step_size": 20,
            },
        }
    )

    result = PortfolioWalkForwardBacktester(settings).run(
        {"AAA": bars},
        market_proxy_bars=bars,
    )

    additions = [
        event
        for event in result.rebalance_events
        if event["side"] == "BUY"
        and event["target_allocation_pct"] == 0.35
    ]
    assert len(additions) == 1
    assert additions[0]["quantity"] > 0
    assert additions[0]["costs"] > 0
    assert additions[0]["available_capital"] < 50000


def test_portfolio_skips_entry_when_capital_cannot_fund_one_share(monkeypatch):
    bars = _daily_bars(1080)
    _patch_portfolio_runtime(
        monkeypatch,
        bars,
        trigger_date=None,
        trigger_time=None,
    )

    class AlwaysLongOrchestrator(_OneSignalOrchestrator):
        def generate_signals(self, symbols, bars_by_symbol, state, is_flickering):
            self.trigger_date = pd.Timestamp(
                bars_by_symbol[symbols[0]]["timestamp"].iloc[-1]
            ).tz_convert(IST).date()
            self.trigger_time = pd.Timestamp(
                bars_by_symbol[symbols[0]]["timestamp"].iloc[-1]
            ).tz_convert(IST).time().replace(tzinfo=None)
            return super().generate_signals(
                symbols,
                bars_by_symbol,
                state,
                is_flickering,
            )

    monkeypatch.setattr(
        "backend.backtesting.portfolio.StrategyOrchestrator",
        lambda *args, **kwargs: AlwaysLongOrchestrator(*args, **kwargs),
    )
    settings = TradingSettings.model_validate(
        {
            "backtest": {
                "initial_capital": 100,
                "train_window": 20,
                "test_window": 20,
                "step_size": 20,
            }
        }
    )

    result = PortfolioWalkForwardBacktester(settings).run(
        {"AAA": bars},
        market_proxy_bars=bars,
    )

    assert result.trades == []
    assert not any(
        event["side"] == "BUY" and event["quantity"] > 0
        for event in result.rebalance_events
    )


def test_max_concurrent_positions_is_shared_across_symbols(monkeypatch):
    bars = _daily_bars(1080)
    _patch_portfolio_runtime(
        monkeypatch,
        bars,
        trigger_date=None,
        trigger_time=None,
    )

    class AlwaysLongOrchestrator(_OneSignalOrchestrator):
        def generate_signals(self, symbols, bars_by_symbol, state, is_flickering):
            self.trigger_date = pd.Timestamp(
                bars_by_symbol[symbols[0]]["timestamp"].iloc[-1]
            ).tz_convert(IST).date()
            self.trigger_time = pd.Timestamp(
                bars_by_symbol[symbols[0]]["timestamp"].iloc[-1]
            ).tz_convert(IST).time().replace(tzinfo=None)
            return super().generate_signals(
                symbols,
                bars_by_symbol,
                state,
                is_flickering,
            )

    monkeypatch.setattr(
        "backend.backtesting.portfolio.StrategyOrchestrator",
        lambda *args, **kwargs: AlwaysLongOrchestrator(*args, **kwargs),
    )
    settings = TradingSettings.model_validate(
        {
            "risk": {"max_concurrent": 1, "max_daily_trades": 100},
            "backtest": {
                "initial_capital": 50000,
                "train_window": 20,
                "test_window": 20,
                "step_size": 20,
            },
        }
    )

    result = PortfolioWalkForwardBacktester(settings).run(
        {"AAA": bars, "BBB": bars},
        market_proxy_bars=bars,
    )

    bought_symbols = {
        event["symbol"]
        for event in result.rebalance_events
        if event["side"] == "BUY" and event["quantity"] > 0
    }
    assert bought_symbols == {"AAA"}
    assert any(
        event["reason"] == "MAX_CONCURRENT_POSITIONS"
        and event["symbol"] == "BBB"
        for event in result.risk_events
    )


def test_random_benchmark_is_seeded_and_enforces_shared_concurrency():
    settings = TradingSettings.model_validate(
        {
            "risk": {"max_concurrent": 1},
            "backtest": {
                "initial_capital": 10000,
                "random_benchmark_seeds": 2,
                "random_benchmark_seed": 7,
            },
        }
    )
    opportunities = [
        {
            "symbol": symbol,
            "entry_time": "2026-01-02T03:45:00+00:00",
            "exit_time": "2026-01-05T03:45:00+00:00",
            "entry_execution_price": 100.0,
            "exit_execution_price": 102.0,
            "entry_stop_loss": 90.0,
            "quantity": 50,
            "net_pnl": payoff,
            "gross_pnl": payoff + 10.0,
            "regime": "LOW",
            "entry_confidence": 0.9,
            "trading_costs": 10.0,
            "holding_bars": 1,
        }
        for symbol, payoff in (("AAA", 100.0), ("BBB", -50.0))
    ]
    backtester = PortfolioWalkForwardBacktester(settings)

    first = backtester._random_benchmark(
        10000,
        opportunities,
        [10000, 10050],
        ["2026-01-02T03:45:00+00:00", "2026-01-05T03:45:00+00:00"],
        "DELIVERY",
    )
    repeat = backtester._random_benchmark(
        10000,
        opportunities,
        [10000, 10050],
        ["2026-01-02T03:45:00+00:00", "2026-01-05T03:45:00+00:00"],
        "DELIVERY",
    )

    assert first == repeat
    assert first["seed_count"] == 2
    assert first["average_trades"] == 1
    assert first["skipped_reasons"]["MAX_CONCURRENT_POSITIONS"] == 2
