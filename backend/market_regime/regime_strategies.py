"""Allocation strategies driven by validated HMM regime state."""

from __future__ import annotations

import numpy as np
import pandas as pd

from backend.indicators.momentum import rsi
from backend.indicators.trend import ema
from backend.indicators.volatility import atr
from backend.market_regime.models import RegimeState, Signal


class BaseStrategy:
    """Base interface for completed-bar strategy signals."""

    name = "BaseStrategy"

    def generate_signal(
        self,
        symbol: str,
        bars: pd.DataFrame,
        regime_state: RegimeState,
    ) -> Signal | None:
        raise NotImplementedError


def _sma(values: pd.Series, period: int) -> pd.Series:
    return values.rolling(period, min_periods=period).mean()


class SMA50TrendStrategy(BaseStrategy):
    name = "SMA50 Trend-Following"

    def generate_signal(
        self,
        symbol: str,
        bars: pd.DataFrame,
        regime_state: RegimeState,
    ) -> Signal | None:
        if len(bars) < 51:
            return None
        close = bars["close"].astype(float)
        sma50 = _sma(close, 50)
        latest = float(close.iloc[-1])
        current_sma = float(sma50.iloc[-1])
        previous_sma = float(sma50.iloc[-2])
        if not np.isfinite([latest, current_sma, previous_sma]).all():
            return None

        atr_values = atr(bars, 14)
        atr_value = float(atr_values.iloc[-1])
        if not np.isfinite(atr_value) or atr_value <= 0:
            return None

        if latest > current_sma and current_sma > previous_sma:
            direction = "LONG"
            reasoning = "Close above rising SMA50"
        elif latest < current_sma:
            direction = "FLAT"
            reasoning = "Close below SMA50"
        else:
            direction = "FLAT"
            reasoning = "SMA50 is flat"

        ema50 = float(ema(close, 50).iloc[-1])
        stop_loss = latest - 3 * atr_value
        stop_loss = min(stop_loss, ema50 - 0.5 * atr_value)
        stop_loss = max(stop_loss, latest - 2 * atr_value)
        timestamp = pd.Timestamp(bars["timestamp"].iloc[-1]).to_pydatetime()
        return Signal(
            symbol=symbol,
            direction=direction,
            confidence=regime_state.probability,
            entry_price=latest,
            stop_loss=float(stop_loss),
            take_profit=None,
            position_size_pct=0.0,
            leverage=1.0,
            regime_id=regime_state.state_id,
            regime_name=regime_state.label,
            regime_probability=regime_state.probability,
            timestamp=timestamp,
            reasoning=reasoning,
            strategy_name=self.name,
            metadata={
                "sma50": current_sma,
                "atr14": atr_value,
                "trend": direction == "LONG",
            },
        )


class EMARSIStrategy(BaseStrategy):
    name = "EMA9/EMA21 + RSI"

    def generate_signal(
        self,
        symbol: str,
        bars: pd.DataFrame,
        regime_state: RegimeState,
    ) -> Signal | None:
        if len(bars) < 22:
            return None
        close = bars["close"].astype(float)
        fast = ema(close, 9)
        slow = ema(close, 21)
        rsi_values = rsi(close, 14)

        fast_now = float(fast.iloc[-1])
        slow_now = float(slow.iloc[-1])
        fast_previous = float(fast.iloc[-2])
        slow_previous = float(slow.iloc[-2])
        rsi_now = float(rsi_values.iloc[-1])
        latest = float(close.iloc[-1])
        if not np.isfinite(
            [fast_now, slow_now, slow_previous, fast_previous, rsi_now, latest]
        ).all():
            return None

        atr_values = atr(bars, 14)
        atr_value = float(atr_values.iloc[-1])
        if not np.isfinite(atr_value) or atr_value <= 0:
            return None

        if (
            fast_previous <= slow_previous
            and fast_now > slow_now
            and rsi_now >= 55
        ):
            direction = "LONG"
            reasoning = "EMA9 crossed above EMA21 with RSI confirmation"
        elif fast_now < slow_now or rsi_now <= 45:
            direction = "FLAT"
            reasoning = "EMA9/EMA21 bearish or RSI exit condition"
        else:
            direction = "FLAT"
            reasoning = "No confirmed EMA entry"

        timestamp = pd.Timestamp(bars["timestamp"].iloc[-1]).to_pydatetime()
        return Signal(
            symbol=symbol,
            direction=direction,
            confidence=regime_state.probability,
            entry_price=latest,
            stop_loss=float(latest - 2 * atr_value),
            take_profit=None,
            position_size_pct=0.0,
            leverage=1.0,
            regime_id=regime_state.state_id,
            regime_name=regime_state.label,
            regime_probability=regime_state.probability,
            timestamp=timestamp,
            reasoning=reasoning,
            strategy_name=self.name,
            metadata={
                "ema9": fast_now,
                "ema21": slow_now,
                "rsi14": rsi_now,
                "atr14": atr_value,
                "trend": fast_now > slow_now,
            },
        )
