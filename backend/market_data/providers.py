from abc import ABC, abstractmethod
from datetime import datetime

import pandas as pd

from backend.market_data.models import Timeframe


class MarketDataProvider(ABC):
    """Interface shared by all market data providers."""

    @abstractmethod
    def get_historical_data(
        self,
        instrument: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        """Return validated historical candles."""