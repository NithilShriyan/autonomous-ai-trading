from collections import defaultdict

from backend.db.models import Trade


class LossAnalysisEngine:
    """Analyse repeated losses across strategies and regimes."""

    def analyze(
        self,
        trades: list[Trade],
    ) -> dict:

        losses = [
            trade
            for trade in trades
            if trade.net_pnl < 0
        ]

        regime_losses = defaultdict(
            lambda: {
                "count": 0,
                "total_loss": 0.0,
            }
        )

        for trade in losses:
            regime = "UNKNOWN"

            if trade.features:
                regime = (
                    trade.features[0].market_regime
                    or "UNKNOWN"
                )

            regime_losses[regime]["count"] += 1

            regime_losses[regime]["total_loss"] += (
                trade.net_pnl
            )

        return {
            "total_trades": len(trades),
            "losing_trades": len(losses),
            "loss_rate": (
                len(losses) / len(trades)
                if trades
                else 0.0
            ),
            "losses_by_regime": dict(regime_losses),
        }