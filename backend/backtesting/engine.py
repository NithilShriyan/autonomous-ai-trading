import math

import pandas as pd

from backend.backtesting.costs import TradingCostCalculator
from backend.backtesting.metrics import calculate_metrics
from backend.backtesting.models import BacktestReport, BacktestTrade
from backend.core.trading_settings import configured_initial_capital
from backend.indicators.engine import IndicatorEngine
from backend.strategies.evaluator import StrategyRuleEvaluator
from backend.strategies.rules import SignalType
from backend.strategies.schema import StrategyDefinition


class BacktestingEngine:
    """
    Long-only historical trading simulator.

    Signals are generated from completed candles.
    Market entries execute at the next candle's open.
    """

    def __init__(
        self,
        initial_capital: float | None = None,
        risk_per_trade: float = 0.005,
    ):
        if initial_capital is None:
            initial_capital = configured_initial_capital()
        if initial_capital <= 0:
            raise ValueError("Initial capital must be positive.")

        if not 0 < risk_per_trade <= 1:
            raise ValueError("Invalid risk per trade.")

        self.initial_capital = initial_capital
        self.risk_per_trade = risk_per_trade

        self.indicators = IndicatorEngine()
        self.evaluator = StrategyRuleEvaluator()
        self.costs = TradingCostCalculator()

    def run(
        self,
        strategy: StrategyDefinition,
        market_data: pd.DataFrame,
        start_index: int = 1,
    ) -> BacktestReport:

        if start_index < 1 or start_index >= len(market_data):
            raise ValueError("Invalid backtest start index.")

        data = self.indicators.calculate_all(market_data)
        session_dates = (
            pd.to_datetime(data["timestamp"], utc=True)
            .dt.tz_convert("Asia/Kolkata")
            .dt.date
        )

        cash = self.initial_capital
        quantity = 0
        entry_price = 0.0
        entry_time = None

        stop_loss = 0.0
        take_profit = 0.0

        report = BacktestReport(
            initial_capital=self.initial_capital,
            final_equity=self.initial_capital,
        )

        if start_index > 1:
            report.equity_curve.append(self.initial_capital)

        for i in range(start_index, len(data)):
            previous_index = i - 1
            current = data.iloc[i]

            # The previous candle is completed.
            signal = self.evaluator.generate_signal(
                strategy,
                data,
                previous_index,
            )

            open_price = float(current["open"])
            high_price = float(current["high"])
            low_price = float(current["low"])
            close_price = float(current["close"])

            exit_price = None
            exit_reason = None

            if quantity == 0 and signal == SignalType.BUY:
                fill_price = self.costs.apply_slippage(
                    open_price,
                    "BUY",
                )
                stop_distance = (
                    fill_price
                    * strategy.risk.stop_loss_percent
                    / 100
                )

                risk_budget = cash * self.risk_per_trade

                risk_quantity = math.floor(
                    risk_budget / stop_distance
                )

                affordable_quantity = math.floor(
                    cash / fill_price
                )

                quantity = min(
                    risk_quantity,
                    affordable_quantity,
                )

                if quantity > 0:
                    entry_price = fill_price
                    entry_time = current["timestamp"]

                    stop_loss = (
                        entry_price - stop_distance
                    )

                    take_profit = (
                        entry_price
                        * (
                            1
                            + strategy.risk.take_profit_percent
                            / 100
                        )
                    )

                    cash -= quantity * entry_price

            elif quantity > 0:
                if low_price <= stop_loss:
                    exit_price = stop_loss
                    exit_reason = "STOP_LOSS"

                elif high_price >= take_profit:
                    exit_price = take_profit
                    exit_reason = "TAKE_PROFIT"

                elif signal == SignalType.SELL:
                    exit_price = open_price
                    exit_reason = "STRATEGY_EXIT"

            is_session_end = (
                i == len(data) - 1
                or session_dates.iloc[i + 1] != session_dates.iloc[i]
            )
            if quantity > 0 and is_session_end and exit_price is None:
                exit_price = close_price
                exit_reason = "END_OF_DAY"

            if quantity > 0 and exit_price is not None:
                exit_price = self.costs.apply_slippage(
                    exit_price,
                    "SELL",
                )
                buy_value = quantity * entry_price
                sell_value = quantity * exit_price

                trading_costs = self.costs.calculate(
                    buy_value,
                    sell_value,
                )

                gross_pnl = (
                    exit_price - entry_price
                ) * quantity

                net_pnl = gross_pnl - trading_costs

                cash += sell_value - trading_costs

                report.trades.append(
                    BacktestTrade(
                        entry_time=entry_time,
                        exit_time=current["timestamp"],
                        entry_price=entry_price,
                        exit_price=exit_price,
                        quantity=quantity,
                        gross_pnl=gross_pnl,
                        trading_costs=trading_costs,
                        net_pnl=net_pnl,
                        exit_reason=exit_reason,
                    )
                )

                quantity = 0

            equity = cash + quantity * close_price
            report.equity_curve.append(equity)

        report.final_equity = (
            report.equity_curve[-1]
            if report.equity_curve
            else self.initial_capital
        )

        report.metrics = calculate_metrics(report)

        return report