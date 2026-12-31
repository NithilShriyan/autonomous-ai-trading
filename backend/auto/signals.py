"""Research signals on completed 5-minute candles. Places no orders."""
from datetime import datetime, timedelta
from decimal import Decimal

from backend.trading_worker.live_strategy import IST, _ema, _rsi


def detect(data: dict, now: datetime, stop_percent=0.5, reward=2.0, volume_multiple=1.5) -> list[dict]:
    found = []
    for symbol, rows in data.items():
        rows = [r for r in rows if datetime.fromisoformat(r[0]) + timedelta(minutes=5) <= now]
        if len(rows) < 22:
            continue
        last, prior = rows[-1], rows[-21:-1]
        close, volume = float(last[4]), float(last[5])
        average = sum(float(r[5]) for r in prior) / 20
        today = [r for r in rows if r[0][:10] == last[0][:10]]
        traded = sum(float(r[5]) for r in today)
        if average <= 0 or volume <= volume_multiple * average:
            continue
        vwap = sum((float(r[2]) + float(r[3]) + float(r[4])) / 3 * float(r[5]) for r in today) / traded
        closes = [Decimal(str(r[4])) for r in rows]
        fast, slow, rsi = _ema(closes, 9), _ema(closes, 21), float(_rsi(closes, 14))
        if close > max(float(r[2]) for r in prior) and fast > slow and 55 <= rsi <= 70 and close > vwap:
            side, sign = "bullish", 1
        elif close < min(float(r[3]) for r in prior) and fast < slow and 30 <= rsi <= 45 and close < vwap:
            side, sign = "bearish", -1
        else:
            continue
        risk = close * stop_percent / 100
        earlier = [r for r in rows if r[0][:10] < last[0][:10]]
        found.append({
            "symbol": symbol, "side": side, "entry": close,
            "stop": round(close - sign * risk, 2), "target": round(close + sign * risk * reward, 2),
            "change_percent": round((close / float(earlier[-1][4]) - 1) * 100, 2) if earlier else None,
            "volume": int(volume), "time": last[0],
            "status": "Fresh" if now - datetime.fromisoformat(last[0]) <= timedelta(minutes=10) else "Old",
        })
    return found
