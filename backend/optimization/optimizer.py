import copy

import optuna
import pandas as pd

from backend.backtesting.engine import BacktestingEngine
from backend.core.trading_settings import configured_initial_capital
from backend.optimization.scoring import evaluate_strategy
from backend.strategies.schema import StrategyDefinition


class StrategyOptimizer:
    """Optimize candidate strategy parameters using Optuna."""

    def __init__(
        self,
        initial_capital: float | None = None,
        seed: int = 42,
    ):
        if initial_capital is None:
            initial_capital = configured_initial_capital()
        if initial_capital <= 0:
            raise ValueError("Initial capital must be positive.")

        self.initial_capital = initial_capital
        self.seed = seed

    def optimize(
        self,
        strategy: StrategyDefinition,
        market_data: pd.DataFrame,
        trials: int = 20,
    ) -> dict:

        if trials < 1:
            raise ValueError("Trials must be positive.")

        if market_data is None or len(market_data) < 300:
            raise ValueError(
                "At least 300 candles are required."
            )

        split = int(len(market_data) * 0.7)

        training_data = market_data.iloc[:split].copy()
        validation_data = market_data.iloc[split:].copy()

        def objective(trial: optuna.Trial) -> float:
            candidate = copy.deepcopy(strategy)

            candidate.risk.stop_loss_percent = trial.suggest_float(
                "stop_loss_percent",
                0.5,
                3.0,
                step=0.5,
            )

            candidate.risk.take_profit_percent = trial.suggest_float(
                "take_profit_percent",
                1.0,
                5.0,
                step=0.5,
            )

            report = BacktestingEngine(
                initial_capital=self.initial_capital
            ).run(candidate, training_data)

            score, _, _ = evaluate_strategy(report.metrics)

            return score

        sampler = optuna.samplers.TPESampler(seed=self.seed)

        study = optuna.create_study(
            direction="maximize",
            sampler=sampler,
        )

        study.optimize(
            objective,
            n_trials=trials,
        )

        best_strategy = copy.deepcopy(strategy)

        best_strategy.risk.stop_loss_percent = (
            study.best_params["stop_loss_percent"]
        )

        best_strategy.risk.take_profit_percent = (
            study.best_params["take_profit_percent"]
        )

        validation_report = BacktestingEngine(
            initial_capital=self.initial_capital
        ).run(best_strategy, validation_data)

        validation_score, eligible, reason = evaluate_strategy(
            validation_report.metrics
        )

        return {
            "best_parameters": study.best_params,
            "training_score": study.best_value,
            "validation_score": validation_score,
            "validation_eligible": eligible,
            "validation_reason": reason,
            "validation_metrics": validation_report.metrics,
        }
