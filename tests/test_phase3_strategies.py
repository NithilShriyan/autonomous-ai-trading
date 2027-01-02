import pandas as pd

from backend.core.trading_settings import TradingSettings
from backend.indicators.trend import ema
from backend.indicators.volatility import atr
from backend.market_regime.models import RegimeInfo, RegimeState, Signal
from backend.market_regime.regime_strategies import (
    EMARSIStrategy,
    HighVolatilityDefensiveStrategy,
    LowVolatilityTrendStrategy,
    MediumVolatilityMomentumStrategy,
    SMA50TrendStrategy,
)
from backend.market_regime.signal_generator import StrategyOrchestrator


def make_bars(count=80):
    timestamps = pd.date_range(
        "2026-01-01",
        periods=count,
        freq="D",
        tz="UTC",
    )
    close = pd.Series(
        [100 + index * 0.5 for index in range(count)],
        dtype=float,
    )
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close,
            "high": close + 2,
            "low": close - 2,
            "close": close,
            "volume": 100000,
        }
    )


def regime_state(probability=0.8, confirmed=True):
    return RegimeState(
        label="BULL",
        state_id=2,
        probability=probability,
        state_probabilities={"BEAR": 0.1, "NEUTRAL": 0.1, "BULL": 0.8},
        timestamp=pd.Timestamp("2026-01-01", tz="UTC").to_pydatetime(),
        is_confirmed=confirmed,
        consecutive_bars=3,
    )


def test_sma50_strategy_emits_rising_trend_entry():
    bars = make_bars()
    signal = SMA50TrendStrategy().generate_signal(
        "SBIN-EQ",
        bars,
        regime_state(),
    )

    assert signal is not None
    assert signal.direction == "LONG"
    assert signal.stop_loss < signal.entry_price
    assert signal.strategy_name == "SMA50 Trend-Following"


def test_ema_rsi_strategy_returns_completed_bar_signal():
    bars = make_bars()
    signal = EMARSIStrategy().generate_signal(
        "SBIN-EQ",
        bars,
        regime_state(),
    )

    assert signal is not None
    assert signal.direction in ("LONG", "FLAT")
    assert signal.stop_loss < signal.entry_price
    assert signal.metadata["ema9"] >= signal.metadata["ema21"]


def test_uncertain_regime_forces_half_size_and_leverage_one():
    settings = TradingSettings.model_validate(
        {"hmm": {"min_confidence": 0.55}}
    )
    info = RegimeInfo(
        regime_id=2,
        regime_name="BULL",
        expected_return=0.01,
        expected_volatility=0.02,
        recommended_strategy_type="LowVolBullStrategy",
        max_leverage_allowed=1.25,
        max_position_size_pct=0.95,
        min_confidence_to_act=0.55,
    )
    orchestrator = StrategyOrchestrator(
        settings,
        [SMA50TrendStrategy()],
        [info],
    )
    bars = make_bars()
    signals = orchestrator.generate_signals(
        ["SBIN-EQ"],
        {"SBIN-EQ": bars},
        regime_state(probability=0.4),
        is_flickering=True,
    )

    assert len(signals) == 1
    assert signals[0].position_size_pct == 0.075
    assert signals[0].leverage == 1.0
    assert "[UNCERTAINTY - size halved]" in signals[0].reasoning


def test_mid_volatility_allocation_uses_trend_target_and_records_caps():
    settings = TradingSettings.model_validate(
        {
            "risk": {"max_single_position": 0.15},
            "strategy": {
                "mid_vol_allocation_trend": 0.95,
                "mid_vol_allocation_no_trend": 0.60,
            },
        }
    )
    info = RegimeInfo(
        regime_id=2,
        regime_name="BULL",
        expected_return=0.01,
        expected_volatility=0.02,
        recommended_strategy_type="MidVolCautiousStrategy",
        max_leverage_allowed=1.0,
        max_position_size_pct=0.60,
        min_confidence_to_act=0.55,
    )
    orchestrator = StrategyOrchestrator(
        settings,
        [SMA50TrendStrategy()],
        [info],
    )
    signals = orchestrator.generate_signals(
        ["SBIN-EQ"],
        {"SBIN-EQ": make_bars()},
        regime_state(),
    )

    assert signals[0].metadata["raw_target_pct"] == 0.95
    assert signals[0].metadata["capped_target_pct"] == 0.15
    assert signals[0].position_size_pct == 0.15


def test_each_volatility_tier_selects_its_dedicated_strategy_class():
    settings = TradingSettings.model_validate({})
    orchestrator = StrategyOrchestrator(settings, [], [])

    assert isinstance(
        orchestrator.tier_strategies["LowVolBullStrategy"],
        LowVolatilityTrendStrategy,
    )
    assert isinstance(
        orchestrator.tier_strategies["MidVolCautiousStrategy"],
        MediumVolatilityMomentumStrategy,
    )
    assert isinstance(
        orchestrator.tier_strategies["HighVolDefensiveStrategy"],
        HighVolatilityDefensiveStrategy,
    )

    calls = []

    class TierSpy:
        def __init__(self, tier):
            self.tier = tier

        def generate_signal(self, symbol, bars, state):
            calls.append(self.tier)
            return Signal(
                symbol=symbol,
                direction="LONG",
                confidence=state.probability,
                entry_price=float(bars["close"].iloc[-1]),
                stop_loss=float(bars["close"].iloc[-1]) * 0.9,
                take_profit=None,
                position_size_pct=0.0,
                leverage=1.0,
                regime_id=state.state_id,
                regime_name=state.label,
                regime_probability=state.probability,
                timestamp=state.timestamp,
                reasoning="tier selection test",
                strategy_name=self.tier,
                metadata={"trend": True},
            )

    tier_names = (
        "LowVolBullStrategy",
        "MidVolCautiousStrategy",
        "HighVolDefensiveStrategy",
    )
    infos = [
        RegimeInfo(
            regime_id=index,
            regime_name=f"REGIME_{index}",
            expected_return=0.01,
            expected_volatility=0.01 + index * 0.01,
            recommended_strategy_type=tier,
            max_leverage_allowed=1.0,
            max_position_size_pct=0.95,
            min_confidence_to_act=0.55,
        )
        for index, tier in enumerate(tier_names)
    ]
    spies = {tier: TierSpy(tier) for tier in tier_names}
    selected = StrategyOrchestrator(
        settings,
        [],
        infos,
        tier_strategies=spies,
    )
    for index, tier in enumerate(tier_names):
        state = RegimeState(
            label=f"REGIME_{index}",
            state_id=index,
            probability=0.9,
            state_probabilities={f"REGIME_{index}": 0.9},
            timestamp=pd.Timestamp("2026-01-01", tz="UTC").to_pydatetime(),
            is_confirmed=True,
            consecutive_bars=3,
        )
        signals = selected.generate_signals(
            ["SBIN-EQ"],
            {"SBIN-EQ": make_bars()},
            state,
        )
        assert signals[0].strategy_name == tier
    assert calls == list(tier_names)


def test_regime_strategy_stops_follow_the_configured_atr_rules():
    bars = make_bars()
    state = regime_state()
    close = bars["close"].astype(float)
    atr_value = float(atr(bars, 14).iloc[-1])
    ema50 = float(ema(close, 50).iloc[-1])

    low_signal = LowVolatilityTrendStrategy().generate_signal(
        "SBIN-EQ",
        bars,
        state,
    )
    mid_signal = MediumVolatilityMomentumStrategy().generate_signal(
        "SBIN-EQ",
        bars,
        state,
    )
    high_signal = HighVolatilityDefensiveStrategy().generate_signal(
        "SBIN-EQ",
        bars,
        state,
    )

    assert low_signal is not None
    assert mid_signal is not None
    assert high_signal is not None
    assert low_signal.stop_loss == max(
        low_signal.entry_price - 3 * atr_value,
        ema50 - 0.5 * atr_value,
    )
    assert mid_signal.stop_loss == ema50 - 0.5 * atr_value
    assert high_signal.stop_loss == ema50 - atr_value
