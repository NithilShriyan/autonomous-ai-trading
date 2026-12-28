from backend.optimization.scoring import evaluate_strategy


class StrategyTournament:
    """Rank research strategy candidates."""

    def rank(self, candidates: list[dict]) -> list[dict]:
        results = []

        for candidate in candidates:
            score, eligible, reason = evaluate_strategy(
                candidate["metrics"]
            )

            results.append(
                {
                    "strategy_name": candidate["strategy_name"],
                    "score": score,
                    "eligible": eligible,
                    "reason": reason,
                    "metrics": candidate["metrics"],
                }
            )

        return sorted(
            results,
            key=lambda item: (
                item["eligible"],
                item["score"],
            ),
            reverse=True,
        )
