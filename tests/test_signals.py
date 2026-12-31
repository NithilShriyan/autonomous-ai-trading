from datetime import datetime, timedelta

from backend.auto.signals import detect
from backend.trading_worker.live_strategy import IST


def candles(sign):
    start = datetime(2026, 1, 5, 9, 15, tzinfo=IST)
    closes = [100 + sign * (0.1 * i + (0.25 if i % 2 else -0.25)) for i in range(30)]
    closes.append(closes[-1] + sign * 0.8)
    return [[(start + timedelta(minutes=5 * i)).isoformat(), c, c + 0.05, c - 0.05, c,
             5000 if i == 30 else 1000] for i, c in enumerate(closes)], start + timedelta(minutes=155)


def test_bullish_and_bearish():
    for sign, side in ((1, "bullish"), (-1, "bearish")):
        rows, now = candles(sign)
        assert [s["side"] for s in detect({"X-EQ": rows}, now)] == [side]


def test_unfinished_candle_is_ignored():
    rows, now = candles(1)
    assert detect({"X-EQ": rows}, now - timedelta(minutes=1)) == []
