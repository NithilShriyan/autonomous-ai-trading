import pandas as pd

from backend.indicators.engine import IndicatorEngine
from backend.market_regime.detector import MarketRegimeDetector
from backend.market_regime.models import MarketRegimeResult


class MarketRegimeEngine:
    """Calculate indicators and classify the latest market regime."""

    def __init__(self):
        self.indicators = IndicatorEngine()
        self.detector = MarketRegimeDetector()

    def analyze(
        self,
        market_data: pd.DataFrame,
    ) -> MarketRegimeResult:

        if market_data.empty:
            raise ValueError("Market data cannot be empty.")

        enriched = self.indicators.calculate_all(
            market_data
        )

        return self.detector.detect(
            enriched,
            len(enriched) - 1,
        )