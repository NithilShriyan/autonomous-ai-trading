import numpy as np

from backend.backtesting.models import BacktestReport


def calculate_metrics(report: BacktestReport) -> dict:
    trades = report.trades

    wins = [t.net_pnl for t in trades if t.net_pnl > 0]
    losses = [t.net_pnl for t in trades if t.net_pnl < 0]

    total_trades = len(trades)

    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))

    profit_factor = (
        gross_profit / gross_loss
        if gross_loss > 0
        else None
    )

    equity = np.asarray(report.equity_curve, dtype=float)

    if len(equity):
        peaks = np.maximum.accumulate(equity)
        drawdowns = (equity - peaks) / peaks
        max_drawdown = abs(float(drawdowns.min()))
    else:
        max_drawdown = 0.0

    returns = (
        np.diff(equity) / equity[:-1]
        if len(equity) > 1
        else np.array([])
    )

    if len(returns) > 1 and np.std(returns) > 0:
        sharpe = float(
            np.mean(returns) / np.std(returns)
        )
    else:
        sharpe = None

    return {
        "net_profit": report.final_equity - report.initial_capital,
        "total_return": (
            report.final_equity / report.initial_capital - 1
        ),
        "win_rate": (
            len(wins) / total_trades
            if total_trades
            else 0.0
        ),
        "profit_factor": profit_factor,
        "max_drawdown": max_drawdown,
        "sharpe_ratio_unannualized": sharpe,
        "average_profit": (
            float(np.mean(wins)) if wins else 0.0
        ),
        "average_loss": (
            float(np.mean(losses)) if losses else 0.0
        ),
        "number_of_trades": total_trades,
        "expectancy": (
            float(np.mean([t.net_pnl for t in trades]))
            if trades
            else 0.0
        ),
        "total_trading_costs": sum(
            trade.trading_costs for trade in trades
        ),
    }
