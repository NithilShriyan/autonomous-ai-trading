"""CSV OHLCV loader for reviewed historical backtest data."""

from pathlib import Path

import pandas as pd

from backend.market_data.validator import validate_ohlcv


def load_csv_ohlcv(
    path: str | Path,
    *,
    timestamp_column: str = "timestamp",
) -> pd.DataFrame:
    """Load and validate an OHLCV CSV without converting missing data silently."""
    source = Path(path)
    if not source.is_file():
        raise ValueError("CSV_MARKET_DATA_NOT_FOUND")
    frame = pd.read_csv(source)
    required = {"timestamp", "open", "high", "low", "close", "volume"}
    if timestamp_column != "timestamp":
        if timestamp_column not in frame.columns:
            raise ValueError("CSV_TIMESTAMP_COLUMN_MISSING")
        frame = frame.rename(columns={timestamp_column: "timestamp"})
    if not required.issubset(frame.columns):
        raise ValueError("CSV_OHLCV_COLUMNS_MISSING")
    selected = frame[list(required)].copy()
    return validate_ohlcv(selected)
