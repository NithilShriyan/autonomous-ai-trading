import pytest

from backend.optimization.scoring import evaluate_strategy
from backend.optimization.tournament import StrategyTournament


def test_reject_insufficient_trades():
    _, eligible, reason = evaluate_strategy(
        {
            "number_of_trades": 2,
            "max_drawdown": 0.05,
            "profit_factor": 2.0,
            "total_return": 0.10,
        }
    )

    assert eligible is False
    assert reason == "INSUFFICIENT_TRADES"


def test_reject_excessive_drawdown():
    _, eligible, reason = evaluate_strategy(
        {
            "number_of_trades": 20,
            "max_drawdown": 0.40,
            "profit_factor": 2.0,
            "total_return": 0.10,
        }
    )

    assert eligible is False
    assert reason == "EXCESSIVE_DRAWDOWN"


def test_reject_low_profit_factor():
    _, eligible, reason = evaluate_strategy(
        {
            "number_of_trades": 20,
            "max_drawdown": 0.05,
            "profit_factor": 0.8,
            "total_return": 0.10,
        }
    )

    assert eligible is False
    assert reason == "LOW_PROFIT_FACTOR"


def test_accept_research_candidate():
    score, eligible, reason = evaluate_strategy(
        {
            "number_of_trades": 20,
            "max_drawdown": 0.05,
            "profit_factor": 1.5,
            "total_return": 0.10,
        }
    )

    assert eligible is True
    assert score > 0
    assert reason == "ELIGIBLE_FOR_RESEARCH"


def test_tournament_ranking():
    tournament = StrategyTournament()

    ranked = tournament.rank(
        [
            {
                "strategy_name": "Strategy A",
                "metrics": {
                    "number_of_trades": 20,
                    "max_drawdown": 0.05,
                    "profit_factor": 1.5,
                    "total_return": 0.10,
                },
            },
            {
                "strategy_name": "Strategy B",
                "metrics": {
                    "number_of_trades": 20,
                    "max_drawdown": 0.10,
                    "profit_factor": 1.2,
                    "total_return": 0.03,
                },
            },
        ]
    )

    assert ranked[0]["strategy_name"] == "Strategy A"


def test_invalid_trial_count():
    from backend.optimization.optimizer import StrategyOptimizer
    from backend.discovery.generator import AutonomousStrategyGenerator

    strategy = AutonomousStrategyGenerator().generate(1)[0]

    with pytest.raises(ValueError):
        StrategyOptimizer().optimize(
            strategy,
            market_data=None,
            trials=0,
        )