"""Shared-capital walk-forward simulation for multiple NSE instruments."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import floor
from typing import Literal
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from backend.backtesting.costs import CostConfiguration, TradingCostCalculator
from backend.backtesting.walk_forward import WalkForwardBacktester
from backend.core.trading_settings import TradingSettings
from backend.market_data.trading_calendar import NSETradingCalendar
from backend.market_data.validator import validate_ohlcv
from backend.market_regime.feature_engineering import create_regime_features
from backend.market_regime.hmm_engine import HMMRegimeEngine
from backend.market_regime.signal_generator import StrategyOrchestrator


IST = ZoneInfo("Asia/Kolkata")


def intraday_entry_is_allowed(
    timestamp: pd.Timestamp,
    cutoff,
) -> bool:
    """Return whether a next-open intraday entry is strictly before cutoff."""
    local = pd.Timestamp(timestamp).tz_convert(IST)
    return local.time().replace(tzinfo=None) < cutoff


def completed_bar_reaches(
    timestamp: pd.Timestamp,
    boundary,
    interval_minutes: int = 5,
) -> bool:
    """Use the completed candle's close time, not a future candle value."""
    local = pd.Timestamp(timestamp).tz_convert(IST)
    bar_start = local.time().replace(tzinfo=None)
    bar_close = (
        datetime.combine(local.date(), bar_start)
        + timedelta(minutes=interval_minutes)
    ).time()
    return bar_start < boundary <= bar_close


@dataclass(frozen=True)
class PortfolioBacktestResult:
    product: Literal["DELIVERY", "INTRADAY"]
    initial_capital: float
    final_equity: float
    equity_curve: list[float]
    equity_timestamps: list[str]
    trades: list[dict]
    rebalance_events: list[dict]
    risk_events: list[dict]
    regime_history: list[dict]
    allocation_history: list[dict]
    metrics: dict
    benchmark_comparison: dict
    model_metadata: dict
    approval_ready: bool
    readiness_blockers: list[str]


class PortfolioWalkForwardBacktester:
    """Run a synchronized, shared-cash simulation with portfolio-level risk."""

    def __init__(
        self,
        settings: TradingSettings,
        *,
        costs: TradingCostCalculator | None = None,
    ):
        self.settings = settings
        self.costs = costs or TradingCostCalculator(
            CostConfiguration(
                slippage_rate=settings.backtest.slippage_pct
            )
        )

    def run(
        self,
        bars_by_symbol: dict[str, pd.DataFrame],
        *,
        market_proxy_bars: pd.DataFrame,
        market_proxy_volume_bars: pd.DataFrame | None = None,
        product: Literal["DELIVERY", "INTRADAY"] = "DELIVERY",
        data_source: str = "UNVERIFIED",
        data_verified: bool = False,
    ) -> PortfolioBacktestResult:
        if not bars_by_symbol:
            raise ValueError("BACKTEST_WATCHLIST_EMPTY")
        symbols = list(bars_by_symbol)
        bars = {
            symbol: validate_ohlcv(frame)
            for symbol, frame in bars_by_symbol.items()
        }
        proxy = validate_ohlcv(market_proxy_bars)
        timestamps = pd.DatetimeIndex(proxy["timestamp"])
        if any(
            not pd.DatetimeIndex(frame["timestamp"]).equals(timestamps)
            for frame in bars.values()
        ):
            raise ValueError("PORTFOLIO_BAR_TIMESTAMPS_MUST_ALIGN")

        delivery_preclose = (
            product == "DELIVERY"
            and self.settings.backtest.delivery_execution_model
            == "PRE_CLOSE_5M_NEXT_OPEN"
        )
        uses_intraday_bars = product == "INTRADAY" or delivery_preclose
        timeframe = "5m" if uses_intraday_bars else "1d"
        model_product = "INTRADAY" if uses_intraday_bars else product
        calendar = NSETradingCalendar.from_iso_dates(
            self.settings.market_holidays
        )
        local_dates = timestamps.tz_convert(IST).date
        if any(not calendar.is_session_day(day) for day in local_dates):
            raise ValueError("BACKTEST_DATA_CONTAINS_NON_TRADING_SESSION")
        if product == "INTRADAY":
            self._validate_intraday_squareoff_bars(timestamps)
        if uses_intraday_bars:
            for frame in [proxy, *bars.values()]:
                self._validate_intraday_sessions(frame)

        if not uses_intraday_bars:
            train_window = self.settings.backtest.train_window
            test_window = self.settings.backtest.test_window
            minimum = max(
                1080,
                train_window + test_window + 450,
            )
        else:
            train_window = self.settings.hmm.min_intraday_train_bars
            test_window = self.settings.hmm.min_intraday_train_bars
            minimum = train_window + test_window + 450
        if self.settings.backtest.step_size != self.settings.backtest.test_window:
            raise ValueError("BACKTEST_STEP_SIZE_MUST_EQUAL_TEST_WINDOW")

        features = create_regime_features(
            proxy,
            market_proxy_volume_bars,
            window=self.settings.hmm.standardization_window,
            timeframe=timeframe,
        ).dropna()
        if len(timestamps) < minimum:
            raise ValueError(
                f"INSUFFICIENT_BACKTEST_BARS:{len(timestamps)}"
            )
        if len(features) < train_window + test_window:
            raise ValueError(
                f"INSUFFICIENT_BACKTEST_FEATURE_BARS:{len(features)}"
            )

        proxy_close = proxy.set_index("timestamp")["close"].astype(float)
        raw_returns = proxy_close.pct_change(fill_method=None)
        if uses_intraday_bars:
            session = pd.Series(
                timestamps.tz_convert(IST).date,
                index=timestamps,
            )
            raw_returns = raw_returns.mask(
                session.ne(session.shift()),
                0.0,
            )
        raw_returns = raw_returns.reindex(features.index).fillna(0.0)

        index_by_timestamp = pd.Series(
            np.arange(len(timestamps)),
            index=timestamps,
        )
        feature_by_timestamp = {
            pd.Timestamp(value): offset
            for offset, value in enumerate(features.index)
        }
        opens = {
            symbol: frame["open"].to_numpy(dtype=float)
            for symbol, frame in bars.items()
        }
        lows = {
            symbol: frame["low"].to_numpy(dtype=float)
            for symbol, frame in bars.items()
        }
        closes = {
            symbol: frame["close"].to_numpy(dtype=float)
            for symbol, frame in bars.items()
        }
        initial = float(self.settings.backtest.initial_capital)
        cash = initial
        positions: dict[str, dict] = {}
        pending: dict[str, dict] = {}
        equity_curve: list[float] = []
        equity_timestamps: list[str] = []
        trades: list[dict] = []
        rebalance_events: list[dict] = []
        risk_events: list[dict] = []
        regime_history: list[dict] = []
        allocation_history: list[dict] = []
        fills_per_day: dict[date, int] = {}
        active_day: date | None = None
        active_week: tuple[int, int] | None = None
        daily_start = initial
        weekly_start = initial
        peak_equity = initial
        daily_halted = False
        weekly_halted = False
        peak_halted = False
        pending_liquidation: str | None = None
        latest_regime = "UNAVAILABLE"
        latest_probabilities: dict[str, float] = {}
        latest_model_metadata: dict = {}
        processed_until = -1
        current_bar_index = -1
        step_size = test_window

        def portfolio_equity(prices: dict[str, float]) -> float:
            return cash + sum(
                int(position["quantity"]) * prices[symbol]
                for symbol, position in positions.items()
            )

        def current_exposure(prices: dict[str, float]) -> float:
            return sum(
                int(position["quantity"]) * prices[symbol]
                for symbol, position in positions.items()
            )

        def close_shares(
            symbol: str,
            quantity: int,
            raw_price: float,
            timestamp: pd.Timestamp,
            reason: str,
            signal_time: str | None = None,
        ) -> None:
            nonlocal cash
            position = positions[symbol]
            quantity = min(quantity, int(position["quantity"]))
            if quantity <= 0:
                return
            execution = self.costs.apply_slippage(raw_price, "SELL")
            proceeds = quantity * execution
            sell_cost = self.costs.sell_cost(proceeds)
            entry_cost = (
                float(position["entry_cost"])
                * quantity
                / int(position["quantity"])
            )
            gross_pnl = (
                execution - float(position["average_entry"])
            ) * quantity
            net_pnl = gross_pnl - entry_cost - sell_cost
            cash += proceeds - sell_cost
            trades.append(
                {
                    "symbol": symbol,
                    "entry_time": position["entry_time"],
                    "entry_signal_time": position["entry_signal_time"],
                    "exit_signal_time": signal_time,
                    "exit_time": timestamp.isoformat(),
                    "holding_bars": max(
                        1,
                        current_bar_index - int(position["entry_index"]),
                    ),
                    "entry_execution_price": position["average_entry"],
                    "entry_stop_loss": position["stop_loss"],
                    "exit_raw_execution_price": raw_price,
                    "exit_execution_price": execution,
                    "quantity": quantity,
                    "gross_pnl": gross_pnl,
                    "trading_costs": entry_cost + sell_cost,
                    "net_pnl": net_pnl,
                    "regime": position["regime"],
                    "strategy": position["strategy"],
                    "strategy_version": "hmm-tier-strategy-v1",
                    "hmm_model_version": position["hmm_model_version"],
                    "regime_probabilities": position["regime_probabilities"],
                    "entry_confidence": position["confidence"],
                    "exit_reason": reason,
                    "product": product,
                }
            )
            position["quantity"] -= quantity
            position["entry_cost"] -= entry_cost
            fills_per_day[timestamp.tz_convert(IST).date()] = (
                fills_per_day.get(timestamp.tz_convert(IST).date(), 0) + 1
            )
            rebalance_events.append(
                {
                    "timestamp": timestamp.isoformat(),
                    "symbol": symbol,
                    "side": "SELL",
                    "quantity": quantity,
                    "reason": reason,
                    "execution_price": execution,
                    "costs": sell_cost,
                }
            )
            if position["quantity"] == 0:
                del positions[symbol]

        def check_breakers(
            timestamp: pd.Timestamp,
            equity: float,
        ) -> tuple[float, float, float]:
            nonlocal daily_halted, weekly_halted, peak_halted
            nonlocal peak_equity, pending_liquidation
            daily_loss = max(0.0, 1 - equity / max(daily_start, 1e-9))
            weekly_loss = max(0.0, 1 - equity / max(weekly_start, 1e-9))
            peak_loss = max(0.0, 1 - equity / max(peak_equity, 1e-9))
            peak_equity = max(peak_equity, equity)
            triggers = (
                (
                    daily_loss >= self.settings.risk.daily_dd_halt
                    and not daily_halted,
                    "DAILY_DRAWDOWN_HALT",
                    daily_loss,
                ),
                (
                    weekly_loss >= self.settings.risk.weekly_dd_halt
                    and not weekly_halted,
                    "WEEKLY_DRAWDOWN_HALT",
                    weekly_loss,
                ),
                (
                    peak_loss >= self.settings.risk.max_dd_from_peak
                    and not peak_halted,
                    "MAX_DRAWDOWN_FROM_PEAK",
                    peak_loss,
                ),
            )
            for triggered, reason, drawdown in triggers:
                if not triggered:
                    continue
                if reason == "DAILY_DRAWDOWN_HALT":
                    daily_halted = True
                elif reason == "WEEKLY_DRAWDOWN_HALT":
                    weekly_halted = True
                else:
                    peak_halted = True
                risk_events.append(
                    {
                        "timestamp": timestamp.isoformat(),
                        "reason": reason,
                        "drawdown": drawdown,
                        "daily_pnl": equity - daily_start,
                        "weekly_pnl": equity - weekly_start,
                        "daily_drawdown": daily_loss,
                        "weekly_drawdown": weekly_loss,
                        "equity": equity,
                        "regime": latest_regime,
                        "symbols_held": sorted(positions),
                        "liquidation_policy": (
                            self.settings.risk.breaker_liquidation_policy
                        ),
                    }
                )
                if (
                    self.settings.risk.breaker_liquidation_policy
                    == "CLOSE_ALL"
                ):
                    pending_liquidation = reason
            return daily_loss, weekly_loss, peak_loss

        for feature_start in range(train_window, len(features), step_size):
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
                product=model_product,
                timeframe=timeframe,
            )
            engine.predict_regime_filtered(train_features)
            orchestrator = StrategyOrchestrator(
                self.settings,
                [],
                engine.regime_infos,
                select_by_regime=True,
            )
            latest_model_metadata = dict(engine.training_metadata)
            first_raw = int(index_by_timestamp.loc[train_features.index[-1]]) + 1
            last_raw = int(index_by_timestamp.loc[test_features.index[-1]])
            for raw_idx in range(max(first_raw, processed_until + 1), last_raw + 1):
                current_bar_index = raw_idx
                timestamp = timestamps[raw_idx]
                local = timestamp.tz_convert(IST)
                today = local.date()
                week = (local.isocalendar().year, local.isocalendar().week)
                if active_day != today:
                    if equity_curve:
                        daily_start = equity_curve[-1]
                    active_day = today
                    daily_halted = False
                if active_week != week:
                    if equity_curve:
                        weekly_start = equity_curve[-1]
                    active_week = week
                    weekly_halted = False

                open_prices = {
                    symbol: float(opens[symbol][raw_idx])
                    for symbol in symbols
                }
                open_equity = portfolio_equity(open_prices)
                day_loss, week_loss, _ = check_breakers(
                    timestamp,
                    open_equity,
                )
                if pending_liquidation is not None:
                    reason = pending_liquidation
                    for symbol in list(positions):
                        close_shares(
                            symbol,
                            int(positions[symbol]["quantity"]),
                            open_prices[symbol],
                            timestamp,
                            reason,
                        )
                    pending_liquidation = None

                intraday_clock = local.time().replace(tzinfo=None)
                bar_close_time = intraday_clock
                if uses_intraday_bars:
                    bar_close_time = (
                        datetime.combine(local.date(), intraday_clock)
                        + timedelta(minutes=5)
                    ).time()
                squareoff = self.settings.backtest.intraday_square_off
                cutoff = self.settings.backtest.intraday_entry_cutoff
                is_intraday_squareoff_open = (
                    product == "INTRADAY"
                    and intraday_clock >= squareoff
                )
                for symbol in list(pending):
                    order = pending[symbol]
                    if order["target_pct"] <= 0:
                        if symbol in positions:
                            close_shares(
                                symbol,
                                int(positions[symbol]["quantity"]),
                                open_prices[symbol],
                                timestamp,
                                order["reason"],
                                order.get("signal_time"),
                            )
                        del pending[symbol]
                if daily_halted or weekly_halted or peak_halted:
                    for symbol in list(pending):
                        order = pending[symbol]
                        if order["target_pct"] > 0:
                            rebalance_events.append(
                                {
                                    "timestamp": timestamp.isoformat(),
                                    "symbol": symbol,
                                    "side": "BUY",
                                    "quantity": 0,
                                    "reason": "PORTFOLIO_BREAKER_ACTIVE",
                                }
                            )
                            del pending[symbol]
                if is_intraday_squareoff_open:
                    pending.clear()
                    for symbol in list(positions):
                        close_shares(
                            symbol,
                            int(positions[symbol]["quantity"]),
                            open_prices[symbol],
                            timestamp,
                            "INTRADAY_MANDATORY_SQUARE_OFF",
                        )
                elif not (
                    daily_halted or weekly_halted or peak_halted
                ):
                    buys = [
                        symbol for symbol, order in pending.items()
                        if order["target_pct"] > 0
                    ]
                    for symbol in sorted(buys):
                        order = pending.pop(symbol)
                        if daily_halted or weekly_halted or peak_halted:
                            rebalance_events.append(
                                {
                                    "timestamp": timestamp.isoformat(),
                                    "symbol": symbol,
                                    "side": "BUY",
                                    "quantity": 0,
                                    "reason": "PORTFOLIO_BREAKER_ACTIVE",
                                }
                            )
                            continue
                        if (
                            product == "INTRADAY"
                            and not intraday_entry_is_allowed(timestamp, cutoff)
                        ):
                            rebalance_events.append(
                                {
                                    "timestamp": timestamp.isoformat(),
                                    "symbol": symbol,
                                    "side": "BUY",
                                    "quantity": 0,
                                    "reason": "ENTRY_CUTOFF",
                                    "target_allocation_pct": order["target_pct"],
                                }
                            )
                            continue
                        if (
                            fills_per_day.get(today, 0)
                            >= self.settings.risk.max_daily_trades
                        ):
                            risk_events.append(
                                {
                                    "timestamp": timestamp.isoformat(),
                                    "reason": "MAX_DAILY_TRADES",
                                    "symbol": symbol,
                                    "regime": latest_regime,
                                }
                            )
                            continue
                        if (
                            symbol not in positions
                            and len(positions)
                            >= self.settings.risk.max_concurrent
                        ):
                            risk_events.append(
                                {
                                    "timestamp": timestamp.isoformat(),
                                    "reason": "MAX_CONCURRENT_POSITIONS",
                                    "symbol": symbol,
                                    "regime": latest_regime,
                                    "open_symbols": sorted(positions),
                                }
                            )
                            continue

                        equity = portfolio_equity(open_prices)
                        exposure = current_exposure(open_prices)
                        target_pct = min(
                            float(order["target_pct"]),
                            self.settings.risk.max_single_position,
                        )
                        if (
                            day_loss >= self.settings.risk.daily_dd_reduce
                            or week_loss >= self.settings.risk.weekly_dd_reduce
                        ):
                            target_pct *= 0.5
                        remaining_exposure = max(
                            0.0,
                            equity * self.settings.risk.max_exposure
                            - exposure,
                        )
                        target_value = min(
                            equity * target_pct,
                            remaining_exposure
                            + (
                                int(positions[symbol]["quantity"])
                                * open_prices[symbol]
                                if symbol in positions
                                else 0.0
                            ),
                        )
                        raw_price = open_prices[symbol]
                        execution = self.costs.apply_slippage(
                            raw_price,
                            "BUY",
                        )
                        stop = float(order["stop_loss"])
                        stop_execution = self.costs.apply_slippage(
                            stop,
                            "SELL",
                        )
                        risk_per_share = (
                            execution
                            - stop_execution
                            + self.costs.buy_cost(execution)
                            + self.costs.sell_cost(stop_execution)
                        )
                        if risk_per_share <= 0:
                            continue
                        risk_quantity = floor(
                            equity
                            * self.settings.risk.max_risk_per_trade
                            / risk_per_share
                        )
                        target_quantity = floor(target_value / execution)
                        current_quantity = (
                            int(positions[symbol]["quantity"])
                            if symbol in positions else 0
                        )
                        desired_quantity = min(
                            target_quantity,
                            risk_quantity,
                        )
                        if desired_quantity < current_quantity:
                            close_shares(
                                symbol,
                                current_quantity - desired_quantity,
                                raw_price,
                                timestamp,
                                "ALLOCATION_REBALANCE",
                            )
                            current_quantity = desired_quantity
                        additional_quantity = max(
                            0,
                            desired_quantity - current_quantity,
                        )
                        while additional_quantity > 0:
                            value = additional_quantity * execution
                            fee = self.costs.buy_cost(value)
                            if value + fee <= cash:
                                break
                            additional_quantity -= 1
                        if additional_quantity > 0:
                            value = additional_quantity * execution
                            fee = self.costs.buy_cost(value)
                            cash -= value + fee
                            if symbol in positions:
                                existing = positions[symbol]
                                old_quantity = int(existing["quantity"])
                                positions[symbol]["average_entry"] = (
                                    old_quantity * float(existing["average_entry"])
                                    + additional_quantity * execution
                                ) / (old_quantity + additional_quantity)
                                positions[symbol]["entry_cost"] += fee
                                positions[symbol]["quantity"] = (
                                    old_quantity + additional_quantity
                                )
                                positions[symbol]["stop_loss"] = max(
                                    float(existing["stop_loss"]),
                                    stop,
                                )
                            else:
                                positions[symbol] = {
                                    "quantity": additional_quantity,
                                    "average_entry": execution,
                                    "entry_cost": fee,
                                    "entry_time": timestamp.isoformat(),
                                    "entry_index": current_bar_index,
                                    "stop_loss": stop,
                                    "regime": order["regime"],
                                    "regime_probabilities": dict(
                                        latest_probabilities
                                    ),
                                    "hmm_model_version": latest_model_metadata.get(
                                        "model_version"
                                    ),
                                    "confidence": order["confidence"],
                                    "strategy": order["strategy"],
                                    "entry_signal_time": order["signal_time"],
                                    "target_pct": target_pct,
                                }
                            fills_per_day[today] = (
                                fills_per_day.get(today, 0) + 1
                            )
                            rebalance_events.append(
                                {
                                    "timestamp": timestamp.isoformat(),
                                    "symbol": symbol,
                                    "side": "BUY",
                                    "quantity": additional_quantity,
                                    "reason": order["reason"],
                                    "execution_price": execution,
                                    "costs": fee,
                                    "target_allocation_pct": target_pct,
                                    "target_quantity": target_quantity,
                                    "actual_quantity": (
                                        positions[symbol]["quantity"]
                                    ),
                                    "available_capital": cash,
                                }
                            )
                            day_loss, week_loss, _ = check_breakers(
                                timestamp,
                                portfolio_equity(open_prices),
                            )

                for symbol in list(positions):
                    position = positions[symbol]
                    stop = float(position["stop_loss"])
                    if open_prices[symbol] <= stop:
                        close_shares(
                            symbol,
                            int(position["quantity"]),
                            open_prices[symbol],
                            timestamp,
                            "STOP_LOSS_GAP",
                        )
                    elif lows[symbol][raw_idx] <= stop:
                        close_shares(
                            symbol,
                            int(position["quantity"]),
                            stop,
                            timestamp,
                            "STOP_LOSS",
                        )

                close_prices = {
                    symbol: float(closes[symbol][raw_idx])
                    for symbol in symbols
                }
                close_equity = portfolio_equity(close_prices)
                close_day_loss, close_week_loss, _ = check_breakers(
                    timestamp,
                    close_equity,
                )
                if (
                    product == "INTRADAY"
                    and completed_bar_reaches(timestamp, squareoff)
                ):
                    for symbol in list(positions):
                        close_shares(
                            symbol,
                            int(positions[symbol]["quantity"]),
                            close_prices[symbol],
                            timestamp + timedelta(minutes=5),
                            "INTRADAY_MANDATORY_SQUARE_OFF",
                        )

                feature_offset = feature_by_timestamp.get(timestamp)
                delivery_signal_ready = (
                    not delivery_preclose
                    or bar_close_time
                    >= self.settings.backtest.delivery_preclose_cutoff
                )
                if (
                    feature_offset is not None
                    and delivery_signal_ready
                    and not is_intraday_squareoff_open
                    and not (
                        product == "INTRADAY"
                        and not intraday_entry_is_allowed(
                            timestamp + timedelta(minutes=5),
                            cutoff,
                        )
                    )
                ):
                    upto = features.iloc[
                        feature_start - train_window:feature_offset + 1
                    ]
                    probabilities = engine.predict_regime_filtered(upto)
                    state = engine.update_regime_state(
                        probabilities,
                        timestamp.to_pydatetime(),
                    )
                    latest_regime = state.label
                    latest_probabilities = dict(state.state_probabilities)
                    regime_history.append(
                        {
                            "timestamp": timestamp.isoformat(),
                            "regime": state.label,
                            "regime_id": state.state_id,
                            "probability": state.probability,
                            "state_probabilities": latest_probabilities,
                            "confirmed": state.is_confirmed,
                            "strategy_tier": next(
                                (
                                    item.recommended_strategy_type
                                    for item in engine.regime_infos
                                    if item.regime_id == state.state_id
                                ),
                                None,
                            ),
                            "model_version": engine.training_metadata.get(
                                "model_version"
                            ),
                        }
                    )
                    if raw_idx < len(timestamps) - 1:
                        for symbol in symbols:
                            symbol_bars = bars[symbol].iloc[:raw_idx + 1]
                            signals = orchestrator.generate_signals(
                                [symbol],
                                {symbol: symbol_bars},
                                state,
                                engine.is_flickering(),
                            )
                            if not signals:
                                continue
                            signal = signals[0]
                            target_pct = (
                                signal.position_size_pct
                                if signal.direction == "LONG"
                                and state.is_confirmed
                                else 0.0
                            )
                            prices = {
                                item: float(closes[item][raw_idx])
                                for item in symbols
                            }
                            equity = portfolio_equity(prices)
                            actual_pct = (
                                int(positions[symbol]["quantity"])
                                * prices[symbol]
                                / max(equity, 1e-9)
                                if symbol in positions else 0.0
                            )
                            threshold = (
                                self.settings.strategy.rebalance_threshold
                            )
                            if (
                                self.settings.strategy.rebalance_threshold_mode
                                == "relative"
                            ):
                                deviation = (
                                    abs(target_pct - actual_pct)
                                    / max(abs(actual_pct), 1e-9)
                                )
                            else:
                                deviation = abs(target_pct - actual_pct)
                            should_rebalance = (
                                target_pct == 0
                                or symbol not in positions
                                or deviation > threshold
                            )
                            if should_rebalance:
                                pending[symbol] = {
                                    "target_pct": target_pct,
                                    "stop_loss": signal.stop_loss,
                                    "regime": state.label,
                                    "confidence": state.probability,
                                    "strategy": signal.strategy_name,
                                    "signal_time": signal.timestamp.isoformat(),
                                    "reason": (
                                        "SIGNAL_EXIT"
                                        if target_pct == 0
                                        else "ALLOCATION_REBALANCE"
                                    ),
                                }
                            elif (
                                symbol in positions
                                and signal.stop_loss
                                > float(positions[symbol]["stop_loss"])
                            ):
                                positions[symbol]["stop_loss"] = float(
                                    signal.stop_loss
                                )
                            allocation_history.append(
                                {
                                    "timestamp": timestamp.isoformat(),
                                    "symbol": symbol,
                                    "strategy": signal.strategy_name,
                                    "regime": state.label,
                                    "regime_id": state.state_id,
                                    "regime_probability": state.probability,
                                    "regime_probabilities": latest_probabilities,
                                    "target_allocation_pct": target_pct,
                                    "current_allocation_pct": actual_pct,
                                    "target_quantity": floor(
                                        equity * target_pct
                                        / max(prices[symbol], 1e-9)
                                    ),
                                    "actual_quantity": (
                                        int(positions[symbol]["quantity"])
                                        if symbol in positions else 0
                                    ),
                                    "available_capital": cash,
                                    "market_value": (
                                        int(positions[symbol]["quantity"])
                                        * prices[symbol]
                                        if symbol in positions else 0.0
                                    ),
                                    "allocation_deviation": deviation,
                                    "rebalance_threshold_mode": (
                                        self.settings.strategy
                                        .rebalance_threshold_mode
                                    ),
                                }
                            )

                equity = portfolio_equity(close_prices)
                equity_curve.append(float(equity))
                equity_timestamps.append(timestamp.isoformat())
            processed_until = last_raw

        if not equity_curve:
            raise ValueError("BACKTEST_HAS_NO_TEST_OBSERVATIONS")
        if positions and product == "INTRADAY":
            last_index = int(index_by_timestamp.loc[timestamps[-1]])
            last_close_time = timestamps[-1].tz_convert(IST).time().replace(
                tzinfo=None
            )
            if last_close_time < self.settings.backtest.intraday_square_off:
                raise ValueError(
                    "INTRADAY_DATA_ENDS_BEFORE_MANDATORY_SQUARE_OFF"
                )
            for symbol in list(positions):
                close_shares(
                    symbol,
                    int(positions[symbol]["quantity"]),
                    closes[symbol][last_index],
                    timestamps[-1],
                    "INTRADAY_MANDATORY_SQUARE_OFF",
                )
            equity_curve[-1] = cash
        elif positions:
            for symbol in list(positions):
                close_shares(
                    symbol,
                    int(positions[symbol]["quantity"]),
                    closes[symbol][-1],
                    timestamps[-1],
                    "END_OF_DATA",
                )
            equity_curve[-1] = cash

        final_equity = float(cash)
        metrics = WalkForwardBacktester._metrics(
            initial,
            final_equity,
            equity_curve,
            equity_timestamps,
            trades,
            product,
            regime_history,
            self.settings.backtest.risk_free_rate,
        )
        benchmark_comparison = self._random_benchmark(
            initial,
            trades,
            equity_curve,
            equity_timestamps,
            product,
        )
        blockers = self._readiness_blockers(
            data_source,
            data_verified,
            product,
        )
        return PortfolioBacktestResult(
            product=product,
            initial_capital=initial,
            final_equity=final_equity,
            equity_curve=equity_curve,
            equity_timestamps=equity_timestamps,
            trades=trades,
            rebalance_events=rebalance_events,
            risk_events=risk_events,
            regime_history=regime_history,
            allocation_history=allocation_history,
            metrics=metrics,
            benchmark_comparison=benchmark_comparison,
            model_metadata=latest_model_metadata,
            approval_ready=not blockers,
            readiness_blockers=blockers,
        )

    def _validate_intraday_squareoff_bars(
        self,
        timestamps: pd.DatetimeIndex,
    ) -> None:
        local = timestamps.tz_convert(IST)
        dates = pd.Series(local.date)
        clocks = pd.Series(local.time).map(lambda value: value.replace(tzinfo=None))
        cutoff = self.settings.backtest.intraday_square_off
        closes = self.settings.backtest.intraday_square_off
        for day in dates.unique():
            day_clocks = clocks[dates == day]
            has_squareoff_price = (
                (day_clocks >= cutoff).any()
                or any(
                    clock < closes
                    and (datetime.combine(day, clock) + timedelta(minutes=5)).time()
                    >= closes
                    for clock in day_clocks
                )
            )
            if not has_squareoff_price:
                raise ValueError(
                    f"INTRADAY_SESSION_MISSING_SQUARE_OFF_PRICE:{day}"
                )

    @staticmethod
    def _validate_intraday_sessions(frame: pd.DataFrame) -> None:
        local = frame["timestamp"].dt.tz_convert(IST)
        minute = local.dt.hour * 60 + local.dt.minute
        open_minute = 9 * 60 + 15
        close_minute = 15 * 60 + 25
        if (
            local.dt.day_of_week.ge(5).any()
            or minute.lt(open_minute).any()
            or minute.gt(close_minute).any()
            or ((minute - open_minute) % 5 != 0).any()
        ):
            raise ValueError("BACKTEST_INTRADAY_BAR_OUTSIDE_NSE_SESSION")

    def _readiness_blockers(
        self,
        data_source: str,
        data_verified: bool,
        product: str,
    ) -> list[str]:
        blockers = []
        if not self.settings.backtest.initial_capital_confirmed:
            blockers.append("STARTING_CAPITAL_NOT_CONFIRMED")
        if not self.settings.active_symbols:
            blockers.append("WATCHLIST_EMPTY")
        if (
            self.settings.backtest.risk_free_rate is None
            or not self.settings.backtest.risk_free_rate_confirmed
        ):
            blockers.append("RISK_FREE_RATE_NOT_CONFIRMED")
        if (
            product == "DELIVERY"
            and not self.settings.backtest.delivery_execution_model_confirmed
        ):
            blockers.append("DELIVERY_EXECUTION_MODEL_NOT_CONFIRMED")
        if not data_verified or data_source != "ANGELONE":
            blockers.append("DATA_SOURCE_NOT_BROKER_VERIFIED")
        return blockers

    def _random_benchmark(
        self,
        initial: float,
        trades: list[dict],
        equity: list[float],
        timestamps: list[str],
        product: str,
    ) -> dict:
        seed_count = self.settings.backtest.random_benchmark_seeds
        base_seed = self.settings.backtest.random_benchmark_seed
        returns: list[float] = []
        drawdowns: list[float] = []
        winning_trades = 0
        simulated_trades = 0
        trade_counts: list[int] = []
        skipped_counts: list[int] = []
        all_skipped_reasons: dict[str, int] = {}
        opportunities = sorted(trades, key=lambda row: row["entry_time"])
        for seed in range(base_seed, base_seed + seed_count):
            rng = np.random.default_rng(seed)
            gross_returns = [
                float(trade["gross_pnl"])
                / max(
                    float(trade["entry_execution_price"])
                    * int(trade["quantity"]),
                    1e-9,
                )
                for trade in opportunities
            ]
            payoff_permutation = (
                rng.permutation(gross_returns)
                if gross_returns else np.asarray([], dtype=float)
            )
            state = {
                "capital": initial,
                "peak": initial,
                "daily_start": initial,
                "weekly_start": initial,
                "active_day": None,
                "active_week": None,
                "daily_halted": False,
                "weekly_halted": False,
                "peak_halted": False,
            }
            active_positions: list[dict] = []
            fills_per_day: dict[date, int] = {}
            reserved_exit_fills: dict[date, int] = {}
            curve = [initial]
            accepted = 0
            skipped = 0
            skipped_reasons: dict[str, int] = {}

            def skip(reason: str) -> None:
                nonlocal skipped
                skipped += 1
                skipped_reasons[reason] = skipped_reasons.get(reason, 0) + 1

            def prepare_period(moment: pd.Timestamp) -> None:
                local = moment.tz_convert(IST)
                today = local.date()
                week = (local.isocalendar().year, local.isocalendar().week)
                if state["active_day"] != today:
                    state["daily_start"] = state["capital"]
                    state["daily_halted"] = False
                    state["active_day"] = today
                if state["active_week"] != week:
                    state["weekly_start"] = state["capital"]
                    state["weekly_halted"] = False
                    state["active_week"] = week

            def update_breakers() -> None:
                capital = float(state["capital"])
                state["peak"] = max(float(state["peak"]), capital)
                if capital <= float(state["daily_start"]) * (
                    1 - self.settings.risk.daily_dd_halt
                ):
                    state["daily_halted"] = True
                if capital <= float(state["weekly_start"]) * (
                    1 - self.settings.risk.weekly_dd_halt
                ):
                    state["weekly_halted"] = True
                if capital <= float(state["peak"]) * (
                    1 - self.settings.risk.max_dd_from_peak
                ):
                    state["peak_halted"] = True

            def settle_due(until: pd.Timestamp) -> None:
                nonlocal winning_trades, simulated_trades
                due = sorted(
                    (
                        position
                        for position in active_positions
                        if position["exit_time"] <= until
                    ),
                    key=lambda position: position["exit_time"],
                )
                for position in due:
                    active_positions.remove(position)
                    exit_time = position["exit_time"]
                    prepare_period(exit_time)
                    state["capital"] = max(
                        0.0,
                        float(state["capital"]) + position["net_pnl"],
                    )
                    exit_day = exit_time.tz_convert(IST).date()
                    fills_per_day[exit_day] = (
                        fills_per_day.get(exit_day, 0) + 1
                    )
                    reserved_exit_fills[exit_day] = max(
                        0,
                        reserved_exit_fills.get(exit_day, 0) - 1,
                    )
                    curve.append(float(state["capital"]))
                    simulated_trades += 1
                    winning_trades += int(position["net_pnl"] > 0)
                    update_breakers()

            for trade, randomized_pnl in zip(
                opportunities,
                payoff_permutation,
            ):
                entry_time = pd.Timestamp(trade["entry_time"])
                settle_due(entry_time)
                prepare_period(entry_time)
                local_entry = entry_time.tz_convert(IST)
                exit_time = pd.Timestamp(trade["exit_time"])
                local_exit = exit_time.tz_convert(IST)
                today = local_entry.date()
                exit_day = local_exit.date()
                if (
                    product == "INTRADAY"
                    and local_entry.time().replace(tzinfo=None)
                    >= self.settings.backtest.intraday_entry_cutoff
                ):
                    skip("ENTRY_CUTOFF")
                    continue
                if any(
                    position["symbol"] == trade["symbol"]
                    for position in active_positions
                ):
                    skip("SYMBOL_ALREADY_OPEN")
                    continue
                if len(active_positions) >= self.settings.risk.max_concurrent:
                    skip("MAX_CONCURRENT_POSITIONS")
                    continue
                if any(
                    state[key]
                    for key in (
                        "daily_halted",
                        "weekly_halted",
                        "peak_halted",
                    )
                ):
                    skip("BREAKER_ACTIVE")
                    continue
                update_breakers()
                if any(
                    state[key]
                    for key in (
                        "daily_halted",
                        "weekly_halted",
                        "peak_halted",
                    )
                ):
                    skip("BREAKER_ACTIVE")
                    continue

                fills_today = fills_per_day.get(today, 0)
                reserved_exit = reserved_exit_fills.get(exit_day, 0)
                if (
                    fills_today + 1 > self.settings.risk.max_daily_trades
                    or fills_per_day.get(exit_day, 0)
                    + reserved_exit
                    + 1
                    > self.settings.risk.max_daily_trades
                ):
                    skip("MAX_DAILY_TRADES")
                    continue

                price = float(trade["entry_execution_price"])
                exit_price = float(trade["exit_execution_price"])
                original_notional = price * int(trade["quantity"])
                if (
                    price <= 0
                    or exit_price <= 0
                    or original_notional <= 0
                    or exit_time <= entry_time
                ):
                    skip("INVALID_TRADE_NOTIONAL")
                    continue
                capital = float(state["capital"])
                open_positions_value = sum(
                    float(position["notional"])
                    + float(position["entry_fee"])
                    for position in active_positions
                )
                open_notional = sum(
                    float(position["notional"])
                    for position in active_positions
                )
                available_cash = max(0.0, capital - open_positions_value)
                exposure_capacity = max(
                    0.0,
                    capital * self.settings.risk.max_exposure
                    - open_notional,
                )
                single_position_limit = (
                    capital * self.settings.risk.max_single_position
                )
                stop = float(trade.get("entry_stop_loss") or 0.0)
                size = min(
                    original_notional,
                    available_cash,
                    exposure_capacity,
                    single_position_limit,
                )
                daily_drawdown = max(
                    0.0,
                    1 - capital / max(float(state["daily_start"]), 1e-9),
                )
                weekly_drawdown = max(
                    0.0,
                    1 - capital / max(float(state["weekly_start"]), 1e-9),
                )
                if (
                    daily_drawdown >= self.settings.risk.daily_dd_reduce
                    or weekly_drawdown >= self.settings.risk.weekly_dd_reduce
                ):
                    size *= 0.5
                quantity = floor(size / price)
                risk_budget = (
                    capital * self.settings.risk.max_risk_per_trade
                )
                stop_execution = (
                    self.costs.apply_slippage(stop, "SELL")
                    if stop > 0
                    else 0.0
                )
                if stop_execution > 0:
                    estimated_risk_per_share = (
                        max(0.0, price - stop_execution)
                        + self.costs.buy_cost(price)
                        + self.costs.sell_cost(stop_execution)
                    )
                    quantity = min(
                        quantity,
                        floor(risk_budget / estimated_risk_per_share),
                    )
                while quantity > 0:
                    buy_value = quantity * price
                    entry_fee = self.costs.buy_cost(buy_value)
                    stop_value = quantity * stop_execution
                    stop_cost = (
                        self.costs.sell_cost(stop_value)
                        if stop_execution > 0
                        else 0.0
                    )
                    stop_risk = (
                        quantity * max(0.0, price - stop_execution)
                        + entry_fee
                        + stop_cost
                    )
                    if (
                        buy_value + entry_fee <= available_cash
                        and (stop <= 0 or stop_risk <= risk_budget)
                    ):
                        break
                    quantity -= 1
                if quantity <= 0:
                    skip("INSUFFICIENT_CAPITAL_OR_RISK_BUDGET")
                    continue
                notional = quantity * price
                buy_value = notional
                entry_fee = self.costs.buy_cost(buy_value)
                exit_value = quantity * exit_price
                exit_fee = self.costs.sell_cost(exit_value)
                gross_pnl = float(randomized_pnl) * notional
                active_positions.append(
                    {
                        "symbol": trade["symbol"],
                        "exit_time": exit_time,
                        "notional": notional,
                        "entry_fee": entry_fee,
                        "net_pnl": gross_pnl - entry_fee - exit_fee,
                    }
                )
                fills_per_day[today] = fills_per_day.get(today, 0) + 1
                reserved_exit_fills[exit_day] = (
                    reserved_exit_fills.get(exit_day, 0) + 1
                )
                accepted += 1

            settle_due(pd.Timestamp.max.tz_localize("UTC"))
            capital = float(state["capital"])
            returns.append(capital / initial - 1)
            running_peak = np.maximum.accumulate(np.asarray(curve))
            drawdowns.append(
                float(
                    np.max(
                        1 - np.asarray(curve) / np.maximum(running_peak, 1e-9)
                    )
                )
                if curve else 0.0
            )
            trade_counts.append(accepted)
            skipped_counts.append(skipped)
            for reason, count in skipped_reasons.items():
                all_skipped_reasons[reason] = (
                    all_skipped_reasons.get(reason, 0) + count
                )
        actual_returns = [item["net_pnl"] for item in trades]
        benchmark_returns = np.asarray(returns, dtype=float)
        actual_metrics = WalkForwardBacktester._metrics(
            initial,
            equity[-1],
            equity,
            timestamps,
            trades,
            product,
            [],
            self.settings.backtest.risk_free_rate,
        )
        return {
            "method": (
                "Seeded permutation of gross returns across the strategy's "
                "completed entry/exit opportunity timestamps. The simulation "
                "enforces shared cash, max exposure, max single-name allocation, "
                "risk-per-trade sizing, concurrent positions, daily fills, and "
                "daily/weekly/peak breakers at realized exits. It permutes gross "
                "returns and recalculates brokerage, taxes, and charges for the "
                "sized benchmark fills. This null benchmark does not "
                "replay intratrade prices, so drawdown and close-all behavior "
                "between exits are approximate."
            ),
            "seed_start": base_seed,
            "seed_count": seed_count,
            "average_return": float(benchmark_returns.mean()),
            "median_return": float(np.median(benchmark_returns)),
            "standard_deviation": float(benchmark_returns.std()),
            "best_return": float(benchmark_returns.max()),
            "worst_return": float(benchmark_returns.min()),
            "trade_win_rate": (
                winning_trades / simulated_trades
                if simulated_trades else 0.0
            ),
            "win_rate_across_runs": float(
                np.mean([value > 0 for value in benchmark_returns])
            ),
            "maximum_drawdown_mean": float(np.mean(drawdowns)),
            "maximum_drawdown_worst": float(np.max(drawdowns)),
            "average_trades": float(np.mean(trade_counts)) if trade_counts else 0.0,
            "skipped_trades": int(sum(skipped_counts)),
            "strategy_trade_count": len(trades),
            "trade_count_difference": (
                float(np.mean(trade_counts)) - len(trades)
                if trade_counts else -len(trades)
            ),
            "strategy_total_net_pnl": float(sum(actual_returns)),
            "strategy_return": actual_metrics["total_return"],
            "strategy_win_rate": actual_metrics["win_rate"],
            "strategy_max_drawdown": actual_metrics["max_drawdown"],
            "skipped_reasons": all_skipped_reasons,
        }
