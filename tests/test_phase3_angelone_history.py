from datetime import datetime
from zoneinfo import ZoneInfo

from backend.market_data.angelone_history import load_angelone_history
from backend.market_data.models import Timeframe


class ReadOnlyHistoryClient:
    connected = True

    def __init__(self):
        self.candle_calls = []

    def search_scrip(self, *, exchange, search_text):
        assert exchange == "NSE"
        return [{"tradingsymbol": search_text, "symboltoken": "3045"}]

    def get_candles(self, **kwargs):
        self.candle_calls.append(kwargs)
        timestamp = datetime.strptime(
            kwargs["from_date"],
            "%Y-%m-%d %H:%M",
        )
        return [[timestamp.strftime("%Y-%m-%d %H:%M"), 100, 102, 99, 101, 1000]]


def test_angelone_history_uses_read_only_chunked_candle_endpoints():
    client = ReadOnlyHistoryClient()
    zone = ZoneInfo("Asia/Kolkata")
    bars = load_angelone_history(
        client,
        symbol="SBIN-EQ",
        start=datetime(2024, 1, 1, 9, 15, tzinfo=zone),
        end=datetime(2024, 3, 5, 15, 15, tzinfo=zone),
        timeframe=Timeframe.MINUTE_5,
    )

    assert len(client.candle_calls) == 3
    assert all(call["interval"] == "FIVE_MINUTE" for call in client.candle_calls)
    assert all(call["exchange"] == "NSE" for call in client.candle_calls)
    assert bars["timestamp"].is_monotonic_increasing
    assert bars["timestamp"].dt.tz is not None
