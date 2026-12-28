from dataclasses import dataclass


@dataclass(frozen=True)
class RankingConfiguration:
    min_trades: int = 10
    max_drawdown: float = 0.20
    min_profit_factor: float = 1.10
    min_total_return: float = 0.0


def evaluate_strategy(metrics: dict) -> tuple[float, bool, str]:
    """Evaluate a strategy using research ranking criteria."""

    config = RankingConfiguration()

    trades = metrics.get("number_of_trades", 0)
    drawdown = metrics.get("max_drawdown", 1.0)
    profit_factor = metrics.get("profit_factor")
    total_return = metrics.get("total_return", -1.0)

    if trades < config.min_trades:
        return -1000.0, False, "INSUFFICIENT_TRADES"

    if drawdown > config.max_drawdown:
        return -1000.0, False, "EXCESSIVE_DRAWDOWN"

    if profit_factor is None:
        return -1000.0, False, "INVALID_PROFIT_FACTOR"

    if profit_factor < config.min_profit_factor:
        return -1000.0, False, "LOW_PROFIT_FACTOR"

    if total_return <= config.min_total_return:
        return -1000.0, False, "NON_POSITIVE_RETURN"

    score = (
        total_return * 100
        + profit_factor * 10
        - drawdown * 100
    )

    return score, True, "ELIGIBLE_FOR_RESEARCH"
