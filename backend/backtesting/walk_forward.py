"""Walk-forward HMM allocation backtests for DELIVERY and INTRADAY."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import floor
from typing import Literal

import numpy as np
import pandas as pd

from backend.backtesting.costs import CostConfiguration, TradingCostCalculator
from backend.core.trading_settings import TradingSettings
from backend.market_regime.feature_engineering import create_regime_features
from backend.market_regime.hmm_engine import HMMRegimeEngine
from backend.market_regime.models import RegimeState
from backend.market_regime.regime_strategies import (
    EMARSIStrategy,
    SMA50TrendStrategy,
)
from backend.market_regime.signal_generator import StrategyOrchestrator
from backend.market_data.validator import validate_ohlcv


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
        strategy_name: Literal[
            "SMA50",
            "EMA_RSI",
        ],
        product: Literal["DELIVERY", "INTRADAY"] = "DELIVERY",
        market_proxy_bars: pd.DataFrame | None = None,
        data_source: str = "UNVERIFIED",
        data_verified: bool = False,
    ) -> WalkForwardResult:
        data = validate_ohlcv(bars)
        if product == "DELIVERY":
            train_window = self.settings.backtest.train_window
            test_window = self.settings.backtest.test_window
            minimum = 1080
        else:
            train_window = 9450
            test_window = 9450
            minimum = 9450
        if len(data) < minimum + test_window:
            raise ValueError(
                f"INSUFFICIENT_BACKTEST_BARS:{len(data)}"
            )

        proxy = validate_ohlcv(market_proxy_bars) if market_proxy_bars is not None else data
        strategy = (
            SMA50TrendStrategy()
            if strategy_name == "SMA50"
            else EMARSIStrategy()
        )
        cash = float(self.settings.backtest.initial_capital)
        quantity = 0
        entry_price = 0.0
        entry_time = None
        stop_loss = 0.0
        trades: list[dict] = []
        equity_curve = [cash]
        target_position = 0.0
        actual_position = 0.0

        warmup = 450 if product == "DELIVERY" else 450
        for window_start in range(
            warmup,
            len(data) - train_window - test_window + 1,
            test_window,
        ):
            train_end = window_start + train_window
            test_end = min(train_end + test_window, len(data))
            proxy_prefix = proxy.iloc[:test_end].reset_index(drop=True)
            features_full = create_regime_features(proxy_prefix).dropna()
            if len(features_full) < train_window:
                continue
            train_features = features_full.iloc[
                max(0, len(features_full) - (test_window + train_window)):
                len(features_full) - test_window
            ]
            proxy_close = proxy_prefix["close"].astype(float)
            raw_returns = proxy_close.pct_change(fill_method=None).fillna(0)
            raw_returns.index = pd.DatetimeIndex(proxy_prefix["timestamp"])
            raw_returns = raw_returns.reindex(train_features.index)
            if len(train_features) < train_window:
                continue
            engine = HMMRegimeEngine(self.settings).fit(
                train_features,
                raw_returns,
                product=product,
                timeframe="1d" if product == "DELIVERY" else "5m",
            )
            orchestrator = StrategyOrchestrator(
                self.settings,
                [strategy],
                engine.regime_infos,
            )
            test_positions = range(train_end, test_end)
            for index in test_positions:
                completed = data.iloc[:index + 1]
                if index >= len(proxy):
                    break
                proxy_completed = proxy.iloc[: index + 1]
                proxy_features = create_regime_features(proxy_completed).dropna()
                if proxy_features.empty:
                    continue
                probabilities = engine.predict_regime_filtered(proxy_features)
                timestamp = pd.Timestamp(proxy["timestamp"].iloc[index])
                state = engine.update_regime_state(probabilities, timestamp.to_pydatetime())
                bars_by_symbol = {symbol: completed}
                signals = orchestrator.generate_signals(
                    [symbol],
                    bars_by_symbol,
                    state,
                    engine.is_flickering(),
                )
                if not signals:
                    equity = cash + quantity * float(completed["close"].iloc[-1])
                    equity_curve.append(equity)
                    continue
                signal = signals[0]
                target_position = 0.0
                if signal.direction == "LONG" and state.is_confirmed:
                    target_position = signal.position_size_pct
                actual_position = quantity * float(completed["close"].iloc[-1]) / max(cash + quantity * float(completed["close"].iloc[-1]), 1)
                rebalance = abs(target_position - actual_position) > self.settings.strategy.rebalance_threshold
                if rebalance and target_position > 0 and quantity == 0:
                    fill_index = index + 1
                    if fill_index >= len(data):
                        continue
                    fill_price = float(data["open"].iloc[fill_index])
                    fill_price = self.costs.apply_slippage(fill_price, "BUY")
                    equity = cash + quantity * float(completed["close"].iloc[-1])
                    allocated = equity * target_position
                    quantity_to_buy = floor(allocated / fill_price)
                    if quantity_to_buy > 0:
                        buy_value = quantity_to_buy * fill_price
                        buy_cost = self.costs.buy_cost(buy_value)
                        cash -= buy_value + buy_cost
                        quantity = quantity_to_buy
                        entry_price = fill_price
                        entry_time = pd.Timestamp(data["timestamp"].iloc[fill_index])
                        stop_loss = signal.stop_loss
                elif quantity > 0 and (
                    signal.direction == "FLAT"
                    or float(data["close"].iloc[index]) <= stop_loss
                ):
                    fill_index = index + 1
                    if fill_index >= len(data):
                        fill_index = index
                    fill_price = float(data["open"].iloc[fill_index])
                    fill_price = self.costs.apply_slippage(fill_price, "SELL")
                    sell_value = quantity * fill_price
                    sell_cost = self.costs.sell_cost(sell_value)
                    cash += sell_value - sell_cost
                    gross_pnl = (fill_price - entry_price) * quantity
                    net_pnl = gross_pnl - (
                        self.costs.buy_cost(quantity * entry_price)
                        + sell_cost
                    )
                    trades.append(
                        {
                            "entry_time": entry_time.isoformat(),
                            "exit_time": pd.Timestamp(data["timestamp"].iloc[fill_index]).isoformat(),
                            "entry_price": entry_price,
                            "exit_price": fill_price,
                            "quantity": quantity,
                            "gross_pnl": gross_pnl,
                            "net_pnl": net_pnl,
                            "trading_costs": (
                                self.costs.buy_cost(quantity * entry_price)
                                + sell_cost
                            ),
                            "signal_price": signal.entry_price,
                            "strategy": strategy_name,
                            "regime": state.label,
                        }
                    )
                    quantity = 0
                    entry_price = 0.0

                equity = cash + quantity * float(completed["close"].iloc[-1])
                equity_curve.append(equity)

        if quantity > 0:
            close_price = float(data["close"].iloc[-1])
            sell_value = quantity * close_price
            sell_cost = self.costs.sell_cost(sell_value)
            cash += sell_value - sell_cost
            gross_pnl = (close_price - entry_price) * quantity
            net_pnl = gross_pnl - (
                self.costs.buy_cost(quantity * entry_price) + sell_cost
            )
            trades.append(
                {
                    "entry_time": entry_time.isoformat(),
                    "exit_time": pd.Timestamp(data["timestamp"].iloc[-1]).isoformat(),
                    "entry_price": entry_price,
                    "exit_price": close_price,
                    "quantity": quantity,
                    "gross_pnl": gross_pnl,
                    "net_pnl": net_pnl,
                    "trading_costs": (
                        self.costs.buy_cost(quantity * entry_price) + sell_cost
                    ),
                    "signal_price": entry_price,
                    "strategy": strategy_name,
                    "regime": "END_OF_DATA",
                }
            )
            quantity = 0

        final_equity = cash
        equity_array = np.asarray(equity_curve, dtype=float)
        returns = np.diff(equity_array) / equity_array[:-1]
        wins = [trade["net_pnl"] for trade in trades if trade["net_pnl"] > 0]
        losses = [trade["net_pnl"] for trade in trades if trade["net_pnl"] < 0]
        peak = np.maximum.accumulate(equity_array)
        drawdown = (equity_array - peak) / peak
        metrics = {
            "total_return": final_equity / self.settings.backtest.initial_capital - 1,
            "win_rate": len(wins) / len(trades) if trades else 0.0,
            "profit_factor": (
                sum(wins) / abs(sum(losses))
                if losses
                else None
            ),
            "max_drawdown": float(abs(drawdown.min())) if len(drawdown) else 0.0,
            "sharpe_ratio_unannualized": (
                float(np.mean(returns) / np.std(returns))
                if len(returns) > 1 and np.std(returns) > 0
                else None
            ),
            "number_of_trades": len(trades),
            "total_trading_costs": float(
                sum(trade["trading_costs"] for trade in trades)
            ),
        }
        buy_hold = float(data["close"].iloc[-1]) / float(data["close"].iloc[0])
        rng = np.random.default_rng(42)
        if len(returns) > 0:
            random_finals = []
            for seed in range(100):
                seed_rng = np.random.default_rng(seed)
                shuffled = seed_rng.permutation(returns)
                random_equity = float(self.settings.backtest.initial_capital)
                random_equity *= float(np.prod(1 + shuffled))
                random_finals.append(random_equity)
            random_mean = float(np.mean(random_finals) / self.settings.backtest.initial_capital - 1)
            random_std = float(
                np.std(
                    np.asarray(random_finals, dtype=float)
                    / self.settings.backtest.initial_capital
                    - 1
                )
            )
        else:
            random_mean = 0.0
            random_std = 0.0
        benchmark_comparison = {
            "buy_and_hold": buy_hold - 1,
            "random_reordering_mean": random_mean,
            "random_reordering_std": random_std,
            "random_reordering_seeds": 100,
        }
        return WalkForwardResult(
            strategy_name=strategy_name,
            product=product,
            data_source=data_source,
            data_verified=data_verified,
            initial_capital=self.settings.backtest.initial_capital,
            final_equity=float(final_equity),
            equity_curve=[float(value) for value in equity_curve],
            trades=trades,
            metrics=metrics,
            benchmark_comparison=benchmark_comparison,
        )
