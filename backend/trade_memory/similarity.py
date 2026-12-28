import math

from backend.db.models import Trade


class SimilarTradeFinder:
    """Find historical trades with similar indicator conditions."""

    def find_similar(
        self,
        trades: list[Trade],
        current_features: dict,
        market_regime: str,
        limit: int = 5,
    ) -> list[Trade]:

        scored = []

        for trade in trades:
            if not trade.features:
                continue

            feature_record = trade.features[0]

            if feature_record.market_regime != market_regime:
                continue

            historical_features = feature_record.indicator_values

            common = (
                set(current_features)
                & set(historical_features)
            )

            if not common:
                continue

            distance = 0.0

            for key in common:
                current = float(current_features[key])
                historical = float(historical_features[key])

                distance += (current - historical) ** 2

            distance = math.sqrt(distance)

            scored.append((distance, trade))

        scored.sort(key=lambda item: item[0])

        return [
            trade
            for _, trade in scored[:limit]
        ]