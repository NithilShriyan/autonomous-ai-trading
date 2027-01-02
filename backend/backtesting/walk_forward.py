"""Causal, next-bar walk-forward HMM backtests with account-level risk gates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import floor
from typing import Literal
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from backend.backtesting.costs import CostConfiguration, TradingCostCalculator
from backend.core.trading_settings import TradingSettings
from backend.market_data.validator import validate_ohlcv
from backend.market_data.trading_calendar import NSETradingCalendar
from backend.market_regime.feature_engineering import create_regime_features
from backend.market_regime.hmm_engine import HMMRegimeEngine
from backend.market_regime.regime_strategies import (
    EMARSIStrategy,
    SMA50TrendStrategy,
)
from backend.market_regime.signal_generator import StrategyOrchestrator


@dataclass(frozen=True)
class WalkForwardResult:
    strategy_name: str
    product: Literal["DELIVERY", "INTRADAY"]
    data_source: str
    data_verified: bool
    initial_capital: float
    final_equity: float
    equity_curve: list[float]
    trades: list[dict]
    metrics: dict
    benchmark_comparison: dict
    equity_timestamps: list[str]
    regime_history: list[dict]
    exposure_history: list[dict]
    stress_report: dict


class WalkForwardBacktester:
    def __init__(
        self,
        settings: TradingSettings,
        *,
        costs: TradingCostCalculator | None = None,
    ):
        self.settings = settings
        self.costs = costs or TradingCostCalculator(
            CostConfiguration(slippage_rate=settings.backtest.slippage_pct)
        )

    def run(
        self,
        bars: pd.DataFrame,
        *,
        symbol: str,
        strategy_name: Literal["SMA50", "EMA_RSI"],
        product: Literal["DELIVERY", "INTRADAY"] = "DELIVERY",
        market_proxy_bars: pd.DataFrame | None = None,
        market_proxy_volume_bars: pd.DataFrame | None = None,
        data_source: str = "UNVERIFIED",
        data_verified: bool = False,
    ) -> WalkForwardResult:
        data = validate_ohlcv(bars)
        timeframe = "1d" if product == "DELIVERY" else "5m"
        calendar = NSETradingCalendar.from_iso_dates(
            self.settings.market_holidays
        )
        local_dates = (
            data["timestamp"]
            .dt.tz_convert(ZoneInfo("Asia/Kolkata"))
            .dt.date
        )
        if any(not calendar.is_session_day(day) for day in local_dates):
            raise ValueError("BACKTEST_DATA_CONTAINS_NON_TRADING_SESSION")
        if (
            product == "DELIVERY"
            and self.settings.backtest.delivery_execution_model
            == "PRE_CLOSE_5M_NEXT_OPEN"
        ):
            raise ValueError(
                "DELIVERY_PRECLOSE_5M_MODEL_REQUIRES_INTRADAY_EXECUTION_DATA"
            )
        if product == "DELIVERY":
            train_window = self.settings.backtest.train_window
            test_window = self.settings.backtest.test_window
            minimum = max(1080, train_window + test_window + 450)
        else:
            train_window = self.settings.hmm.min_intraday_train_bars
            test_window = self.settings.hmm.min_intraday_train_bars
            minimum = train_window + test_window + 450
        if self.settings.backtest.step_size != self.settings.backtest.test_window:
            raise ValueError("BACKTEST_STEP_SIZE_MUST_EQUAL_TEST_WINDOW")
        if len(data) < minimum:
            raise ValueError(f"INSUFFICIENT_BACKTEST_BARS:{len(data)}")

        proxy = (
            validate_ohlcv(market_proxy_bars)
            if market_proxy_bars is not None
            else data
        )
        if not pd.DatetimeIndex(data["timestamp"]).equals(
            pd.DatetimeIndex(proxy["timestamp"])
        ):
            raise ValueError("BACKTEST_PROXY_TIMESTAMPS_MUST_ALIGN")
        features = create_regime_features(
            proxy,
            market_proxy_volume_bars,
            window=self.settings.hmm.standardization_window,
            timeframe=timeframe,
        ).dropna()
        if len(features) < train_window + test_window:
            raise ValueError(
                f"INSUFFICIENT_BACKTEST_FEATURE_BARS:{len(features)}"
            )
        proxy_close = proxy.set_index("timestamp")["close"].astype(float)
        raw_returns = proxy_close.pct_change(fill_method=None)
        if product == "INTRADAY":
            session = pd.Series(
                proxy["timestamp"].dt.tz_convert(
                    ZoneInfo("Asia/Kolkata")
                ).dt.date.to_numpy(),
                index=proxy["timestamp"],
            )
            raw_returns = raw_returns.mask(session.ne(session.shift()), 0.0)
        raw_returns = raw_returns.reindex(features.index).fillna(0.0)

        strategy = (
            SMA50TrendStrategy()
            if strategy_name == "SMA50"
            else EMARSIStrategy()
        )
        initial = float(self.settings.backtest.initial_capital)
        cash = initial
        quantity = 0
        position: dict | None = None
        pending: dict | None = None
        trades: list[dict] = []
        equity_curve: list[float] = []
        equity_timestamps: list[str] = []
        regime_history: list[dict] = []
        exposure_history: list[dict] = []
        fills_per_day: dict[date, int] = {}
        daily_start = initial
        weekly_start = initial
        active_day: date | None = None
        active_week: tuple[int, int] | None = None
        daily_halted = False
        weekly_halted = False
        peak_equity = initial
        halt_from_peak = False
        drawdown_halts: list[dict] = []
        current_direction = "FLAT"
        current_raw_target = 0.0
        current_capped_target = 0.0
        current_regime = "UNAVAILABLE"
        current_confidence = 0.0
        valid_features = features.index
        raw_index = pd.Series(
            np.arange(len(data)),
            index=pd.DatetimeIndex(data["timestamp"]),
        )
        timestamp_to_feature = {
            pd.Timestamp(value): idx for idx, value in enumerate(valid_features)
        }
        raw_open = data["open"].to_numpy(dtype=float)
        raw_low = data["low"].to_numpy(dtype=float)
        raw_close = data["close"].to_numpy(dtype=float)
        raw_timestamps = pd.DatetimeIndex(data["timestamp"])
        test_feature_start = train_window
        processed_until = -1

        def close_position(
            *,
            raw_price: float,
            signal_price: float | None,
            signal_time: str | None,
            timestamp: pd.Timestamp,
            reason: str,
            gap_stop: bool = False,
        ) -> None:
            nonlocal cash, quantity, position
            if position is None or quantity <= 0:
                return
            execution_price = self.costs.apply_slippage(raw_price, "SELL")
            sale_value = quantity * execution_price
            sell_cost = self.costs.sell_cost(sale_value)
            cash += sale_value - sell_cost
            buy_cost = float(position["buy_cost"])
            gross_pnl = (
                execution_price - float(position["execution_price"])
            ) * quantity
            trades.append(
                {
                    "symbol": symbol,
                    "entry_time": position["entry_time"],
                    "entry_signal_time": position["signal_time"],
                    "exit_time": timestamp.isoformat(),
                    "exit_signal_time": signal_time,
                    "entry_signal_price": position["signal_price"],
                    "entry_raw_execution_price": position["raw_execution_price"],
                    "entry_execution_price": position["execution_price"],
                    "entry_slippage": (
                        position["execution_price"]
                        - position["raw_execution_price"]
                    ),
                    "exit_signal_price": signal_price,
                    "exit_raw_execution_price": raw_price,
                    "exit_execution_price": execution_price,
                    "exit_slippage": execution_price - raw_price,
                    "entry_stop_loss": position["stop_loss"],
                    "entry_atr14": position["atr14"],
                    "entry_raw_target_pct": position["raw_target_pct"],
                    "entry_capped_target_pct": position["capped_target_pct"],
                    "quantity": quantity,
                    "gross_pnl": gross_pnl,
                    "net_pnl": gross_pnl - buy_cost - sell_cost,
                    "trading_costs": buy_cost + sell_cost,
                    "holding_bars": int(
                        raw_index.loc[timestamp]
                        - raw_index.loc[
                            pd.Timestamp(position["entry_time"])
                        ]
                    ),
                    "strategy": strategy_name,
                    "regime": position["regime"],
                    "entry_confidence": position["confidence"],
                    "exit_reason": reason,
                    "gap_stop": gap_stop,
                }
            )
            quantity = 0
            position = None

        for feature_start in range(
            test_feature_start,
            len(features),
            test_window,
        ):
            train_features = features.iloc[
                feature_start - train_window:feature_start
            ]
            test_features = features.iloc[
                feature_start:min(feature_start + test_window, len(features))
            ]
            if len(train_features) < train_window or test_features.empty:
                continue
            engine = HMMRegimeEngine(self.settings).fit(
                train_features,
                raw_returns.reindex(train_features.index),
                product=product,
                timeframe=timeframe,
            )
            engine.predict_regime_filtered(train_features)
            orchestrator = StrategyOrchestrator(
                self.settings,
                [strategy],
                engine.regime_infos,
                select_by_regime=False,
            )
            test_end_timestamp = test_features.index[-1]
            raw_start = int(raw_index.loc[train_features.index[-1]]) + 1
            raw_end = int(raw_index.loc[test_end_timestamp])
            for raw_idx in range(max(raw_start, processed_until + 1), raw_end + 1):
                timestamp = raw_timestamps[raw_idx]
                local_time = timestamp.tz_convert(ZoneInfo("Asia/Kolkata"))
                today = local_time.date()
                local_clock = local_time.time().replace(tzinfo=None)
                iso_week = (local_time.isocalendar().year, local_time.isocalendar().week)
                if active_day != today:
                    if equity_curve:
                        daily_start = equity_curve[-1]
                    active_day = today
                    daily_halted = False
                if active_week != iso_week:
                    if equity_curve:
                        weekly_start = equity_curve[-1]
                    active_week = iso_week
                    weekly_halted = False
                open_equity = cash + quantity * raw_open[raw_idx]
                peak_equity = max(peak_equity, open_equity)
                day_loss = max(0.0, 1 - open_equity / max(daily_start, 1e-9))
                week_loss = max(0.0, 1 - open_equity / max(weekly_start, 1e-9))
                peak_loss = max(0.0, 1 - open_equity / max(peak_equity, 1e-9))
                if (
                    day_loss >= self.settings.risk.daily_dd_halt
                    and not daily_halted
                ):
                    daily_halted = True
                    drawdown_halts.append(
                        {
                            "timestamp": timestamp.isoformat(),
                            "drawdown": day_loss,
                            "reason": "DAILY_DRAWDOWN_HALT",
                        }
                    )
                if (
                    week_loss >= self.settings.risk.weekly_dd_halt
                    and not weekly_halted
                ):
                    weekly_halted = True
                    drawdown_halts.append(
                        {
                            "timestamp": timestamp.isoformat(),
                            "drawdown": week_loss,
                            "reason": "WEEKLY_DRAWDOWN_HALT",
                        }
                    )
                if (
                    peak_loss >= self.settings.risk.max_dd_from_peak
                    and not halt_from_peak
                ):
                    halt_from_peak = True
                    drawdown_halts.append(
                        {
                            "timestamp": timestamp.isoformat(),
                            "drawdown": peak_loss,
                            "reason": "MAX_DRAWDOWN_FROM_PEAK",
                        }
                    )
                squareoff_at = self.settings.backtest.intraday_square_off
                bar_close_time = (
                    (
                        datetime.combine(local_time.date(), local_clock)
                        + timedelta(minutes=5)
                    ).time()
                    if product == "INTRADAY"
                    else local_clock
                )
                mandatory_squareoff_at_open = (
                    product == "INTRADAY"
                    and local_clock >= squareoff_at
                )
                mandatory_squareoff_at_close = (
                    product == "INTRADAY"
                    and local_clock < squareoff_at
                    and bar_close_time >= squareoff_at
                )
                if mandatory_squareoff_at_open or mandatory_squareoff_at_close:
                    pending = None
                    if position is not None:
                        squareoff_timestamp = (
                            timestamp
                            if mandatory_squareoff_at_open
                            else timestamp + timedelta(minutes=5)
                        )
                        squareoff_price = (
                            raw_open[raw_idx]
                            if mandatory_squareoff_at_open
                            else raw_close[raw_idx]
                        )
                        close_position(
                            raw_price=squareoff_price,
                            signal_price=squareoff_price,
                            signal_time=squareoff_timestamp.isoformat(),
                            timestamp=squareoff_timestamp,
                            reason="INTRADAY_MANDATORY_SQUARE_OFF",
                        )
                        fills_per_day[today] = (
                            fills_per_day.get(today, 0) + 1
                        )
                if position is not None and (
                    halt_from_peak
                    or daily_halted
                    or weekly_halted
                ):
                    close_position(
                        raw_price=raw_open[raw_idx],
                        signal_price=raw_open[raw_idx],
                        signal_time=timestamp.isoformat(),
                        timestamp=timestamp,
                        reason="RISK_BREAKER",
                    )
                    fills_per_day[today] = fills_per_day.get(today, 0) + 1

                if pending is not None:
                    order = pending
                    pending = None
                    if order["side"] == "SELL" and position is not None:
                        close_position(
                            raw_price=raw_open[raw_idx],
                            signal_price=order["signal_price"],
                            signal_time=order["signal_time"],
                            timestamp=timestamp,
                            reason=order["reason"],
                        )
                        fills_per_day[today] = fills_per_day.get(today, 0) + 1
                    elif (
                        order["side"] == "BUY"
                        and position is None
                        and not halt_from_peak
                        and not daily_halted
                        and not weekly_halted
                        and (
                            product != "INTRADAY"
                            or local_clock
                            < self.settings.backtest.intraday_entry_cutoff
                        )
                    ):
                        if (
                            day_loss >= self.settings.risk.daily_dd_halt
                            or week_loss >= self.settings.risk.weekly_dd_halt
                            or fills_per_day.get(today, 0)
                            >= self.settings.risk.max_daily_trades
                        ):
                            drawdown_halts.append(
                                {
                                    "timestamp": timestamp.isoformat(),
                                    "drawdown": max(day_loss, week_loss),
                                    "reason": "DAILY_WEEKLY_OR_TRADE_LIMIT",
                                }
                            )
                        else:
                            target = min(
                                float(order["target_pct"]),
                                self.settings.risk.max_single_position,
                                self.settings.risk.max_exposure,
                            )
                            if (
                                day_loss >= self.settings.risk.daily_dd_reduce
                                or week_loss >= self.settings.risk.weekly_dd_reduce
                            ):
                                target *= 0.5
                            raw_price = raw_open[raw_idx]
                            stop_loss = float(order["stop_loss"])
                            execution_price = self.costs.apply_slippage(
                                raw_price,
                                "BUY",
                            )
                            stop_execution_price = self.costs.apply_slippage(
                                stop_loss,
                                "SELL",
                            )
                            risk_per_share = (
                                execution_price
                                - stop_execution_price
                                + self.costs.buy_cost(execution_price)
                                + self.costs.sell_cost(stop_execution_price)
                            )
                            if target > 0 and risk_per_share > 0:
                                current_equity = cash + quantity * raw_price
                                risk_quantity = floor(
                                    current_equity
                                    * self.settings.risk.max_risk_per_trade
                                    / risk_per_share
                                )
                                allocation_quantity = floor(
                                    current_equity * target / raw_price
                                )
                                affordable_quantity = floor(
                                    cash
                                    / (
                                        execution_price
                                        * (1 + self.costs.config.slippage_rate)
                                    )
                                )
                                quantity = min(
                                    risk_quantity,
                                    allocation_quantity,
                                    affordable_quantity,
                                )
                                if quantity > 0:
                                    buy_value = quantity * execution_price
                                    buy_cost = self.costs.buy_cost(buy_value)
                                    if buy_value + buy_cost > cash:
                                        quantity = 0
                                    else:
                                        cash -= buy_value + buy_cost
                                        position = {
                                            "entry_time": timestamp.isoformat(),
                                            "signal_price": order["signal_price"],
                                            "signal_time": order["signal_time"],
                                            "raw_execution_price": raw_price,
                                            "execution_price": execution_price,
                                            "stop_loss": stop_loss,
                                            "buy_cost": buy_cost,
                                            "regime": order["regime"],
                                            "confidence": order["confidence"],
                                            "atr14": order["atr14"],
                                            "raw_target_pct": order["raw_target_pct"],
                                            "capped_target_pct": target,
                                        }
                                        fills_per_day[today] = (
                                            fills_per_day.get(today, 0) + 1
                                        )

                if position is not None:
                    stop = float(position["stop_loss"])
                    if raw_open[raw_idx] <= stop:
                        close_position(
                            raw_price=raw_open[raw_idx],
                            signal_price=stop,
                            signal_time=timestamp.isoformat(),
                            timestamp=timestamp,
                            reason="STOP_LOSS",
                            gap_stop=True,
                        )
                        fills_per_day[today] = fills_per_day.get(today, 0) + 1
                    elif raw_low[raw_idx] <= stop:
                        close_position(
                            raw_price=stop,
                            signal_price=stop,
                            signal_time=timestamp.isoformat(),
                            timestamp=timestamp,
                            reason="STOP_LOSS",
                        )
                        fills_per_day[today] = fills_per_day.get(today, 0) + 1

                close_equity = cash + quantity * raw_close[raw_idx]
                peak_equity = max(peak_equity, close_equity)
                close_day_loss = max(
                    0.0,
                    1 - close_equity / max(daily_start, 1e-9),
                )
                close_week_loss = max(
                    0.0,
                    1 - close_equity / max(weekly_start, 1e-9),
                )
                close_peak_loss = max(
                    0.0,
                    1 - close_equity / max(peak_equity, 1e-9),
                )
                if (
                    close_day_loss >= self.settings.risk.daily_dd_halt
                    and not daily_halted
                ):
                    daily_halted = True
                    drawdown_halts.append(
                        {
                            "timestamp": timestamp.isoformat(),
                            "drawdown": close_day_loss,
                            "reason": "DAILY_DRAWDOWN_HALT",
                        }
                    )
                if (
                    close_week_loss >= self.settings.risk.weekly_dd_halt
                    and not weekly_halted
                ):
                    weekly_halted = True
                    drawdown_halts.append(
                        {
                            "timestamp": timestamp.isoformat(),
                            "drawdown": close_week_loss,
                            "reason": "WEEKLY_DRAWDOWN_HALT",
                        }
                    )
                if (
                    close_peak_loss >= self.settings.risk.max_dd_from_peak
                    and not halt_from_peak
                ):
                    halt_from_peak = True
                    drawdown_halts.append(
                        {
                            "timestamp": timestamp.isoformat(),
                            "drawdown": close_peak_loss,
                            "reason": "MAX_DRAWDOWN_FROM_PEAK",
                        }
                    )

                feature_offset = timestamp_to_feature.get(timestamp)
                if feature_offset is not None:
                    upto_features = features.iloc[
                        feature_start - train_window:feature_offset + 1
                    ]
                    probabilities = engine.predict_regime_filtered(upto_features)
                    state = engine.update_regime_state(
                        probabilities,
                        timestamp.to_pydatetime(),
                    )
                    current_regime = state.label
                    current_confidence = state.probability
                    regime_history.append(
                        {
                            "timestamp": timestamp.isoformat(),
                            "regime": state.label,
                            "regime_id": state.state_id,
                            "confidence": state.probability,
                            "confirmed": state.is_confirmed,
                        }
                    )
                    if (
                        raw_idx < len(data) - 1
                        and not (
                            product == "INTRADAY"
                            and local_clock
                            >= self.settings.backtest.intraday_entry_cutoff
                        )
                        and not (
                            product == "INTRADAY"
                            and (
                                mandatory_squareoff_at_open
                                or mandatory_squareoff_at_close
                            )
                        )
                    ):
                        completed = data.iloc[:raw_idx + 1]
                        signal_list = orchestrator.generate_signals(
                            [symbol],
                            {symbol: completed},
                            state,
                            engine.is_flickering(),
                        )
                        if signal_list:
                            signal = signal_list[0]
                            current_direction = signal.direction
                            current_raw_target = float(
                                signal.metadata.get(
                                    "raw_target_pct",
                                    signal.position_size_pct,
                                )
                            )
                            target_pct = (
                                signal.position_size_pct
                                if signal.direction == "LONG"
                                and state.is_confirmed
                                else 0.0
                            )
                            reported_target_pct = target_pct
                            signal_day_loss = max(
                                0.0,
                                1 - close_equity / max(daily_start, 1e-9),
                            )
                            signal_week_loss = max(
                                0.0,
                                1 - close_equity / max(weekly_start, 1e-9),
                            )
                            if (
                                halt_from_peak
                                or daily_halted
                                or weekly_halted
                            ):
                                reported_target_pct = 0.0
                            elif (
                                signal_day_loss
                                >= self.settings.risk.daily_dd_reduce
                                or signal_week_loss
                                >= self.settings.risk.weekly_dd_reduce
                            ):
                                reported_target_pct *= 0.5
                            current_capped_target = reported_target_pct
                            if quantity > 0 and (
                                signal.direction == "FLAT"
                                or not state.is_confirmed
                            ):
                                pending = {
                                    "side": "SELL",
                                    "signal_price": signal.entry_price,
                                    "signal_time": signal.timestamp.isoformat(),
                                    "reason": "STRATEGY_EXIT",
                                }
                            elif (
                                quantity == 0
                                and signal.direction == "LONG"
                                and state.is_confirmed
                                and not halt_from_peak
                                and not daily_halted
                                and not weekly_halted
                                and target_pct > 0
                            ):
                                pending = {
                                    "side": "BUY",
                                    "signal_price": signal.entry_price,
                                    "signal_time": signal.timestamp.isoformat(),
                                    "target_pct": target_pct,
                                    "stop_loss": signal.stop_loss,
                                    "regime": state.label,
                                    "confidence": state.probability,
                                    "atr14": float(
                                        signal.metadata.get("atr14", 0.0)
                                    ),
                                    "raw_target_pct": float(
                                        signal.metadata.get(
                                            "raw_target_pct",
                                            signal.position_size_pct,
                                        )
                                    ),
                                }

                equity = cash + quantity * raw_close[raw_idx]
                exposure_history.append(
                    {
                        "timestamp": timestamp.isoformat(),
                        "symbol": symbol,
                        "direction": current_direction,
                        "raw_target_pct": current_raw_target,
                        "capped_target_pct": current_capped_target,
                        "actual_exposure_pct": (
                            quantity * raw_close[raw_idx]
                            / max(equity, 1e-9)
                        ),
                        "regime": current_regime,
                        "confidence": current_confidence,
                    }
                )
                equity_curve.append(float(equity))
                equity_timestamps.append(timestamp.isoformat())
            processed_until = raw_end

        if not equity_curve:
            raise ValueError("BACKTEST_HAS_NO_TEST_OBSERVATIONS")
        if quantity > 0:
            final_timestamp = raw_timestamps[-1]
            close_position(
                raw_price=raw_close[-1],
                signal_price=raw_close[-1],
                signal_time=final_timestamp.isoformat(),
                timestamp=final_timestamp,
                reason=(
                    "INTRADAY_MANDATORY_SQUARE_OFF"
                    if product == "INTRADAY"
                    else "END_OF_DATA"
                ),
            )
            equity_curve[-1] = float(cash)
        final_equity = float(cash)
        metrics = self._metrics(
            initial,
            final_equity,
            equity_curve,
            equity_timestamps,
            trades,
            product,
            regime_history,
            self.settings.backtest.risk_free_rate,
        )
        benchmark = self._benchmarks(
            initial,
            data,
            trades,
            equity_curve,
            equity_timestamps,
        )
        stress_report = self._stress_report(
            initial,
            equity_curve,
            trades,
            drawdown_halts,
            regime_history,
            exposure_history,
        )
        return WalkForwardResult(
            strategy_name=strategy_name,
            product=product,
            data_source=data_source,
            data_verified=data_verified,
            initial_capital=initial,
            final_equity=final_equity,
            equity_curve=equity_curve,
            trades=trades,
            metrics=metrics,
            benchmark_comparison=benchmark,
            equity_timestamps=equity_timestamps,
            regime_history=regime_history,
            exposure_history=exposure_history,
            stress_report=stress_report,
        )

    @staticmethod
    def _metrics(
        initial: float,
        final: float,
        equity: list[float],
        timestamps: list[str],
        trades: list[dict],
        product: str,
        regime_history: list[dict] | None = None,
        risk_free_rate: float | None = None,
    ) -> dict:
        values = np.asarray(equity, dtype=float)
        returns = np.diff(np.r_[initial, values]) / np.maximum(
            np.r_[initial, values[:-1]],
            1e-9,
        )
        local_timestamps = pd.DatetimeIndex(
            pd.to_datetime(timestamps, utc=True)
        ).tz_convert(ZoneInfo("Asia/Kolkata"))
        daily_equity = pd.Series(
            values,
            index=local_timestamps.date,
        ).groupby(level=0).last()
        daily_returns = daily_equity.pct_change(fill_method=None)
        if len(daily_returns):
            daily_returns.iloc[0] = daily_equity.iloc[0] / initial - 1
        daily_returns = daily_returns.dropna()
        daily_periods = pd.PeriodIndex(
            pd.to_datetime(daily_returns.index),
            freq="D",
        )
        daily_returns.index = daily_periods
        weekly_returns = daily_returns.groupby(
            daily_returns.index.asfreq("W")
        ).apply(lambda values: float(np.prod(1 + values) - 1))
        monthly_returns = daily_returns.groupby(
            daily_returns.index.asfreq("M")
        ).apply(lambda values: float(np.prod(1 + values) - 1))
        peak = np.maximum.accumulate(np.r_[initial, values])
        drawdowns = (np.r_[initial, values] - peak) / np.maximum(peak, 1e-9)
        max_drawdown = float(abs(drawdowns.min())) if len(drawdowns) else 0.0
        elapsed_years = 0.0
        max_drawdown_days = 0.0
        if len(timestamps) > 1:
            date_values = pd.to_datetime(timestamps, utc=True)
            elapsed_years = max(
                (date_values[-1] - date_values[0]).total_seconds()
                / (365.25 * 86400),
                0.0,
            )
            underwater_start = None
            for drawdown, moment in zip(drawdowns[1:], date_values):
                if drawdown < 0 and underwater_start is None:
                    underwater_start = moment
                elif drawdown >= 0 and underwater_start is not None:
                    max_drawdown_days = max(
                        max_drawdown_days,
                        (moment - underwater_start).total_seconds() / 86400,
                    )
                    underwater_start = None
            if underwater_start is not None:
                max_drawdown_days = max(
                    max_drawdown_days,
                    (date_values[-1] - underwater_start).total_seconds()
                    / 86400,
                )
        cagr = (
            (final / initial) ** (1 / elapsed_years) - 1
            if elapsed_years > 0 and final > 0
            else None
        )
        periods_per_year = 252 if product == "DELIVERY" else 252 * 75
        std = float(np.std(returns, ddof=1)) if len(returns) > 1 else 0.0
        period_risk_free = (
            (1 + risk_free_rate) ** (1 / periods_per_year) - 1
            if risk_free_rate is not None
            else None
        )
        excess_returns = (
            returns - period_risk_free
            if period_risk_free is not None
            else None
        )
        downside = (
            np.minimum(excess_returns, 0)
            if excess_returns is not None
            else None
        )
        downside_std = (
            float(np.sqrt(np.mean(np.square(downside))))
            if downside is not None and len(downside)
            else 0.0
        )
        sharpe = (
            float(
                np.mean(excess_returns)
                / np.std(excess_returns, ddof=1)
                * np.sqrt(periods_per_year)
            )
            if excess_returns is not None
            and len(excess_returns) > 1
            and np.std(excess_returns, ddof=1) > 0
            else None
        )
        sortino = (
            float(
                np.mean(excess_returns)
                / downside_std
                * np.sqrt(periods_per_year)
            )
            if excess_returns is not None and downside_std > 0
            else None
        )
        wins = [trade["net_pnl"] for trade in trades if trade["net_pnl"] > 0]
        losses = [trade["net_pnl"] for trade in trades if trade["net_pnl"] < 0]
        regime_trades: dict[str, list[dict]] = {}
        confidence_trades: dict[str, list[dict]] = {}
        confidence_ranges = (
            (0.0, 0.5, "<50%"),
            (0.5, 0.6, "50-60%"),
            (0.6, 0.7, "60-70%"),
            (0.7, 1.01, "70%+"),
        )
        for trade in trades:
            regime = str(trade["regime"])
            regime_trades.setdefault(regime, []).append(trade)
            confidence_bucket = next(
                name
                for low, high, name in confidence_ranges
                if low <= trade["entry_confidence"] < high
            )
            confidence_trades.setdefault(confidence_bucket, []).append(trade)

        def trade_summary(items: list[dict]) -> dict:
            pnl = np.asarray([item["net_pnl"] for item in items], dtype=float)
            trade_returns = np.asarray(
                [
                    item["net_pnl"]
                    / max(item["entry_execution_price"] * item["quantity"], 1e-9)
                    for item in items
                ],
                dtype=float,
            )
            return {
                "trades": len(items),
                "win_rate": float((pnl > 0).mean()) if len(pnl) else 0.0,
                "average_net_pnl": float(pnl.mean()) if len(pnl) else 0.0,
                "total_net_pnl": float(pnl.sum()) if len(pnl) else 0.0,
                "sharpe_ratio_unannualized": (
                    float(trade_returns.mean() / trade_returns.std(ddof=1))
                    if len(trade_returns) > 1
                    and trade_returns.std(ddof=1) > 0
                    else None
                ),
            }

        regime_time: dict[str, int] = {}
        for item in regime_history or []:
            label = str(item["regime"])
            regime_time[label] = regime_time.get(label, 0) + 1
        regime_total = sum(regime_time.values())
        regime_attribution = {}
        for label in sorted(set(regime_time) | set(regime_trades)):
            summary = trade_summary(regime_trades.get(label, []))
            summary["time_in_market_pct"] = (
                regime_time.get(label, 0) / regime_total
                if regime_total
                else 0.0
            )
            summary["return_contribution"] = (
                summary["total_net_pnl"] / initial
            )
            regime_attribution[label] = summary
        confidence_attribution = {
            label: trade_summary(items)
            for label, items in confidence_trades.items()
        }
        losing_streak = 0
        max_losing_streak = 0
        for trade in trades:
            losing_streak = losing_streak + 1 if trade["net_pnl"] < 0 else 0
            max_losing_streak = max(max_losing_streak, losing_streak)
        holding_days = [
            (
                pd.Timestamp(trade["exit_time"])
                - pd.Timestamp(trade["entry_time"])
            ).total_seconds() / 86400
            for trade in trades
        ]
        return {
            "total_return": final / initial - 1,
            "cagr": cagr,
            "win_rate": len(wins) / len(trades) if trades else 0.0,
            "profit_factor": sum(wins) / abs(sum(losses)) if losses else None,
            "average_win": float(np.mean(wins)) if wins else 0.0,
            "average_loss": float(np.mean(losses)) if losses else 0.0,
            "max_drawdown": max_drawdown,
            "max_drawdown_duration_days": max_drawdown_days,
            "longest_underwater_days": max_drawdown_days,
            "sharpe_ratio_annualized": sharpe,
            "sortino_ratio_annualized": sortino,
            "calmar_ratio": cagr / max_drawdown if cagr is not None and max_drawdown else None,
            "average_holding_bars": (
                float(np.mean([trade["holding_bars"] for trade in trades]))
                if trades else 0.0
            ),
            "average_holding_days": (
                float(np.mean(holding_days)) if holding_days else 0.0
            ),
            "number_of_trades": len(trades),
            "max_consecutive_losses": max_losing_streak,
            "total_trading_costs": float(
                sum(trade["trading_costs"] for trade in trades)
            ),
            "worst_trade_net_pnl": min(
                (trade["net_pnl"] for trade in trades),
                default=0.0,
            ),
            "worst_period_return": float(returns.min()) if len(returns) else 0.0,
            "worst_daily_return": (
                float(daily_returns.min()) if len(daily_returns) else 0.0
            ),
            "worst_weekly_return": (
                float(weekly_returns.min()) if len(weekly_returns) else 0.0
            ),
            "worst_monthly_return": (
                float(monthly_returns.min()) if len(monthly_returns) else 0.0
            ),
            "daily_return_p05": (
                float(daily_returns.quantile(0.05))
                if len(daily_returns)
                else 0.0
            ),
            "risk_free_rate_annual": risk_free_rate,
            "risk_free_rate_assumption": (
                "Configured annual rate applied as compounded per-period "
                "excess return."
                if risk_free_rate is not None
                else "Annual risk-free rate is unset; Sharpe and Sortino are unavailable."
            ),
            "regime_attribution": regime_attribution,
            "confidence_attribution": confidence_attribution,
        }

    def _benchmarks(
        self,
        initial: float,
        bars: pd.DataFrame,
        trades: list[dict],
        equity: list[float],
        timestamps: list[str],
    ) -> dict:
        start_at = pd.Timestamp(timestamps[0])
        end_at = pd.Timestamp(timestamps[-1])
        test_mask = (
            (bars["timestamp"] >= start_at)
            & (bars["timestamp"] <= end_at)
        )
        test_bars = bars.loc[test_mask].reset_index(drop=True)
        if len(test_bars) < 2:
            raise ValueError("BACKTEST_BENCHMARK_REQUIRES_TWO_BARS")
        buy_hold = (
            float(test_bars["close"].iloc[-1])
            / float(test_bars["close"].iloc[0])
            - 1
        )
        sma200 = bars["close"].rolling(200, min_periods=200).mean()
        sma200_return = self._run_sma200_benchmark(
            bars.loc[test_mask].reset_index(drop=True),
            sma200.loc[test_mask].reset_index(drop=True),
            initial,
        )
        avg_holding = max(
            1,
            int(np.mean([trade["holding_bars"] for trade in trades]))
            if trades else 1,
        )
        prices = test_bars["open"].to_numpy(dtype=float)
        lows = test_bars["low"].to_numpy(dtype=float)
        test_length = min(len(equity), len(prices))
        average_stop_pct = (
            float(
                np.mean(
                    [
                        max(
                            0.0,
                            trade["entry_raw_execution_price"]
                            - trade["entry_stop_loss"],
                        )
                        / trade["entry_raw_execution_price"]
                        for trade in trades
                    ]
                )
            )
            if trades
            else 0.02
        )
        local_dates = pd.DatetimeIndex(test_bars["timestamp"]).tz_convert(
            ZoneInfo("Asia/Kolkata")
        ).date
        random_returns = []
        for seed in range(100):
            rng = np.random.default_rng(seed)
            capital = initial
            occupied_until = 0
            peak = initial
            halted = False
            fills_per_day: dict[date, int] = {}
            attempts = max(1, len(trades))
            candidates = np.sort(
                rng.integers(
                    0,
                    max(1, min(test_length, len(prices) - avg_holding - 1)),
                    size=attempts,
                )
            )
            for start in candidates:
                if halted:
                    break
                entry_idx = int(start) + 1
                planned_exit_idx = min(entry_idx + avg_holding, len(prices) - 1)
                exit_idx = planned_exit_idx
                if entry_idx <= occupied_until or exit_idx <= entry_idx:
                    continue
                entry_day = local_dates[entry_idx]
                exit_day = local_dates[exit_idx]
                if (
                    fills_per_day.get(entry_day, 0) + 1
                    > self.settings.risk.max_daily_trades
                    or fills_per_day.get(exit_day, 0) + 1
                    > self.settings.risk.max_daily_trades
                ):
                    continue
                raw_entry = prices[entry_idx]
                entry = self.costs.apply_slippage(raw_entry, "BUY")
                stop_price = raw_entry * (1 - average_stop_pct)
                stop_execution = self.costs.apply_slippage(
                    stop_price,
                    "SELL",
                )
                risk_per_share = (
                    entry
                    - stop_execution
                    + self.costs.buy_cost(entry)
                    + self.costs.sell_cost(stop_execution)
                )
                position_value = min(
                    capital * self.settings.risk.max_single_position,
                    capital * self.settings.risk.max_exposure,
                )
                risk_quantity = (
                    floor(capital * self.settings.risk.max_risk_per_trade / risk_per_share)
                    if risk_per_share > 0
                    else 0
                )
                shares = min(
                    floor(position_value / entry),
                    risk_quantity,
                    floor(capital / entry),
                )
                if shares <= 0:
                    continue
                exit_raw = prices[exit_idx]
                for candidate_exit in range(entry_idx + 1, planned_exit_idx + 1):
                    if prices[candidate_exit] <= stop_price:
                        exit_idx = candidate_exit
                        exit_raw = prices[candidate_exit]
                        break
                    if lows[candidate_exit] <= stop_price:
                        exit_idx = candidate_exit
                        exit_raw = stop_price
                        break
                exit_price = self.costs.apply_slippage(exit_raw, "SELL")
                pnl = shares * (exit_price - entry)
                pnl -= self.costs.buy_cost(shares * entry)
                pnl -= self.costs.sell_cost(shares * exit_price)
                capital += pnl
                occupied_until = exit_idx
                fills_per_day[entry_day] = fills_per_day.get(entry_day, 0) + 1
                fills_per_day[local_dates[exit_idx]] = (
                    fills_per_day.get(local_dates[exit_idx], 0) + 1
                )
                peak = max(peak, capital)
                halted = (
                    1 - capital / max(peak, 1e-9)
                    >= self.settings.risk.max_dd_from_peak
                )
            random_returns.append(capital / initial - 1)
        return {
            "buy_and_hold": buy_hold,
            "sma200_trend": sma200_return,
            "random_entry_mean": float(np.mean(random_returns)),
            "random_entry_std": float(np.std(random_returns)),
            "random_entry_p05": float(np.percentile(random_returns, 5)),
            "random_entry_p95": float(np.percentile(random_returns, 95)),
            "random_entry_seeds": len(random_returns),
            "random_entry_method": (
                "Independent random entry timing with the observed average "
                "holding duration, per-trade risk sizing, position and daily "
                "trade caps, peak-drawdown stop, protective stop, and costs."
            ),
        }

    def _run_sma200_benchmark(
        self,
        bars: pd.DataFrame,
        sma200: pd.Series,
        initial: float,
    ) -> float:
        cash = initial
        quantity = 0
        pending: str | None = None
        fills_per_day: dict[date, int] = {}
        peak = initial
        halted = False
        for index, row in bars.iterrows():
            timestamp = pd.Timestamp(row["timestamp"])
            today = timestamp.tz_convert(ZoneInfo("Asia/Kolkata")).date()
            open_price = float(row["open"])
            if pending == "BUY":
                equity = cash + quantity * open_price
                if (
                    not halted
                    and fills_per_day.get(today, 0)
                    < self.settings.risk.max_daily_trades
                ):
                    allocation = min(
                        equity * self.settings.risk.max_single_position,
                        equity * self.settings.risk.max_exposure,
                    )
                    execution = self.costs.apply_slippage(open_price, "BUY")
                    shares = floor(allocation / execution)
                    while shares > 0:
                        cost = self.costs.buy_cost(shares * execution)
                        if shares * execution + cost <= cash:
                            break
                        shares -= 1
                    if shares:
                        quantity = shares
                        cash -= shares * execution + self.costs.buy_cost(
                            shares * execution
                        )
                        fills_per_day[today] = fills_per_day.get(today, 0) + 1
            elif pending == "SELL" and quantity:
                execution = self.costs.apply_slippage(open_price, "SELL")
                cash += (
                    quantity * execution
                    - self.costs.sell_cost(quantity * execution)
                )
                quantity = 0
                fills_per_day[today] = fills_per_day.get(today, 0) + 1
            pending = None
            equity = cash + quantity * float(row["close"])
            peak = max(peak, equity)
            if 1 - equity / max(peak, 1e-9) >= self.settings.risk.max_dd_from_peak:
                halted = True
                if quantity:
                    execution = self.costs.apply_slippage(open_price, "SELL")
                    cash += (
                        quantity * execution
                        - self.costs.sell_cost(quantity * execution)
                    )
                    quantity = 0
            if index < len(bars) - 1 and sma200.iloc[index] == sma200.iloc[index]:
                if quantity == 0 and row["close"] > sma200.iloc[index]:
                    pending = "BUY"
                elif quantity and row["close"] < sma200.iloc[index]:
                    pending = "SELL"
        if quantity:
            execution = self.costs.apply_slippage(
                float(bars["close"].iloc[-1]),
                "SELL",
            )
            cash += quantity * execution - self.costs.sell_cost(quantity * execution)
        return cash / initial - 1

    def _stress_report(
        self,
        initial: float,
        equity: list[float],
        trades: list[dict],
        risk_halts: list[dict],
        regime_history: list[dict] | None = None,
        exposure_history: list[dict] | None = None,
    ) -> dict:
        values = np.asarray([initial, *equity], dtype=float)
        peak_index = int(np.argmax(values))
        shock_index = min(peak_index + 1, len(values) - 1)
        shocked = values.copy()
        shocked[shock_index:] *= 0.90
        shocked_drawdown = float(
            np.max(
                1 - shocked / np.maximum.accumulate(shocked)
            )
        )
        rng = np.random.default_rng(2025)
        simulation_drawdowns = []
        breaker_count = 0
        shock_count = min(10, max(1, len(values) - 1))
        for _ in range(100):
            simulated = values.copy()
            shock_indices = rng.choice(
                np.arange(1, len(values)),
                size=shock_count,
                replace=False,
            )
            shock_sizes = rng.uniform(0.05, 0.15, len(shock_indices))
            for index, size in zip(np.sort(shock_indices), shock_sizes):
                simulated[index:] *= 1 - size
            simulated_drawdown = float(
                np.max(
                    1 - simulated / np.maximum.accumulate(simulated)
                )
            )
            simulation_drawdowns.append(simulated_drawdown)
            breaker_count += int(
                simulated_drawdown >= self.settings.risk.max_dd_from_peak
            )
        gap_scenarios = {}
        stopped_trades = [
            trade for trade in trades
            if trade["exit_reason"] == "STOP_LOSS"
        ]
        expected_stop_loss = sum(
            max(
                0.0,
                trade["entry_execution_price"]
                - trade["entry_stop_loss"],
            )
            * trade["quantity"]
            for trade in stopped_trades
        )
        actual_stop_loss = sum(
            max(0.0, -trade["net_pnl"])
            for trade in stopped_trades
        )
        for multiplier in (2, 5):
            additional = [
                max(0.0, trade.get("entry_atr14", 0.0))
                * multiplier
                * trade["quantity"]
                for trade in trades
                if trade["exit_reason"] == "STOP_LOSS"
            ]
            gap_scenarios[f"{multiplier}x_atr"] = {
                "expected_stop_loss": float(expected_stop_loss),
                "observed_stop_exit_loss": float(actual_stop_loss),
                "additional_loss_vs_stop": float(sum(additional)),
                "stressed_total_loss": float(
                    expected_stop_loss + sum(additional)
                ),
                "affected_trades": len(additional),
            }
        regime_targets: dict[str, list[float]] = {}
        for item in exposure_history or []:
            target = float(item.get("capped_target_pct", 0.0))
            if target > 0:
                regime_targets.setdefault(str(item["regime"]), []).append(target)
        target_by_regime = {
            label: float(np.mean(targets))
            for label, targets in regime_targets.items()
        }
        misclassification_drawdowns = []
        if len(target_by_regime) > 1 and trades:
            labels = sorted(target_by_regime)
            targets = [target_by_regime[label] for label in labels]
            for seed in range(100):
                shuffled = np.random.default_rng(seed).permutation(targets)
                remapped = dict(zip(labels, shuffled))
                simulated_equity = [initial]
                for trade in trades:
                    original_target = max(
                        float(trade["entry_capped_target_pct"]),
                        1e-9,
                    )
                    mapped_target = min(
                        float(
                            remapped.get(
                                trade["regime"],
                                original_target,
                            )
                        ),
                        self.settings.risk.max_single_position,
                    )
                    simulated_equity.append(
                        max(
                            0.0,
                            simulated_equity[-1]
                            + trade["net_pnl"] * mapped_target / original_target,
                        )
                    )
                simulation = np.asarray(simulated_equity)
                misclassification_drawdowns.append(
                    float(
                        np.max(
                            1 - simulation / np.maximum.accumulate(simulation)
                        )
                    )
                )
        return {
            "crash_shock": {
                "assumption": "10% one-bar portfolio loss at the first post-peak bar",
                "max_drawdown_after_shock": shocked_drawdown,
                "max_drawdown_limit": self.settings.risk.max_dd_from_peak,
                "limit_would_be_breached": (
                    shocked_drawdown >= self.settings.risk.max_dd_from_peak
                ),
            },
            "monte_carlo_crash_injection": {
                "runs": 100,
                "random_gaps_per_run": shock_count,
                "gap_range": [-0.15, -0.05],
                "mean_max_drawdown": float(np.mean(simulation_drawdowns)),
                "worst_max_drawdown": float(np.max(simulation_drawdowns)),
                "breaker_fired_pct": breaker_count,
            },
            "atr_gap_risk": {
                "assumption": "Exit gaps 2x or 5x ATR below the protective stop",
                "scenarios": gap_scenarios,
            },
            "regime_misclassification": {
                "runs": len(misclassification_drawdowns),
                "method": (
                    "Randomly permutes observed regime allocation targets and "
                    "rescales realized trade P&L; this is an allocation-only "
                    "approximation, not a full signal replay."
                ),
                "mean_max_drawdown": (
                    float(np.mean(misclassification_drawdowns))
                    if misclassification_drawdowns
                    else None
                ),
                "worst_max_drawdown": (
                    float(np.max(misclassification_drawdowns))
                    if misclassification_drawdowns
                    else None
                ),
            },
            "observed_risk_halts": risk_halts,
        }
