"""Breakout scanner, strategy generator and strategy store (Angel One data only)."""
import json, time
from datetime import datetime, timedelta
from pathlib import Path
from sqlalchemy import JSON, Boolean, DateTime, String, select, update
from sqlalchemy.orm import Mapped, mapped_column
from backend.core.config import get_settings
from backend.db.base import Base
from backend.live_trading.config import LiveRunnerConfig
from backend.db.models import utc_now
from backend.db.session import SessionLocal, engine
from backend.live_trading.broker import AngelOneLiveBroker
from backend.trading_worker.live_strategy import IST, LiveStrategyConfig

UNIVERSE = [f"{s}-EQ" for s in ("SBIN ITC TATASTEEL ONGC NTPC POWERGRID WIPRO BEL "
            "COALINDIA BPCL PNB BANKBARODA GAIL IOC TATAPOWER").split()]
SLIPPAGE_PERCENT = 0.05

def cost_percent(stop_percent: float) -> float:
    """Your configured charges as a percent of the order size the risk limit allows."""
    s, charges = get_settings(), float(LiveRunnerConfig().estimated_round_trip_cost)
    if charges <= 0:
        raise ValueError("SET_ANGELONE_ESTIMATED_ROUND_TRIP_COST")
    room = s.initial_capital * s.risk_per_trade_percent / 100 - charges
    if room <= 0:
        raise ValueError("CHARGES_EXCEED_RISK_PER_TRADE")
    notional = min(s.max_live_order_value, s.initial_capital, room / (stop_percent / 100))
    return charges / notional * 100 + SLIPPAGE_PERCENT

class AutoStrategy(Base):
    __tablename__ = "auto_strategies"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(10))  # user | bot
    config: Mapped[dict] = mapped_column(JSON)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

def session():
    Base.metadata.create_all(engine, tables=[AutoStrategy.__table__])
    return SessionLocal()

def save(config: LiveStrategyConfig, source: str, metrics: dict) -> int:
    with session() as db:
        row = AutoStrategy(source=source, config=config.model_dump(mode="json"), metrics=metrics)
        db.add(row); db.commit()
        return row.id

def list_all() -> list[dict]:
    with session() as db:
        return [{"id": r.id, "source": r.source, "config": r.config, "metrics": r.metrics,
                 "active": r.active} for r in db.scalars(select(AutoStrategy).order_by(AutoStrategy.id.desc()))]

def activate(strategy_id: int) -> bool:
    with session() as db:
        if db.get(AutoStrategy, strategy_id) is None:
            return False
        db.execute(update(AutoStrategy).values(active=False))
        db.get(AutoStrategy, strategy_id).active = True
        db.commit()
        return True

def load_active() -> LiveStrategyConfig:
    active = [r for r in list_all() if r["active"]]
    if not active:
        raise ValueError("NO_ACTIVE_STRATEGY")
    return LiveStrategyConfig.model_validate({**active[0]["config"], "enabled": True, "dry_run": False})

def fetch(client, settings, state_dir, days: int) -> dict[str, list]:
    now = datetime.now(IST)
    instruments = AngelOneLiveBroker(client, settings).resolve_instruments(
        UNIVERSE, Path(state_dir), now.date().isoformat())
    result = {}
    for symbol, item in instruments.items():
        result[symbol] = client.get_candles(
            exchange="NSE", symbol_token=item.token, interval="FIVE_MINUTE",
            from_date=(now - timedelta(days=days)).strftime("%Y-%m-%d %H:%M"),
            to_date=now.strftime("%Y-%m-%d %H:%M"))
        time.sleep(0.4)  # stay under candle API rate limit
    return result

def scan(data: dict, config: LiveStrategyConfig, max_price: float, top: int = 5) -> list[dict]:
    """Rank stocks closest to breaking their recent high on rising volume."""
    n, ranked = config.breakout_lookback, []
    now = datetime.now(IST)
    for symbol, candles in data.items():
        candles = [c for c in candles if datetime.fromisoformat(c[0]) + timedelta(minutes=5) <= now]
        if len(candles) < n + 1:
            continue
        last, prior = candles[-1], candles[-n-1:-1]
        close, high = float(last[4]), max(float(c[2]) for c in prior)
        volume = sum(float(c[5]) for c in candles[-3:]) / 3
        average = sum(float(c[5]) for c in prior) / n
        if close > max_price or average <= 0:
            continue
        distance = (high - close) / high * 100
        ranked.append({"symbol": symbol, "distance_percent": round(distance, 2),
                       "volume_ratio": round(volume / average, 2),
                       "score": volume / average - 2 * max(distance, 0)})
    return sorted(ranked, key=lambda r: -r["score"])[:top]

def backtest(data: dict, c: LiveStrategyConfig) -> dict:
    n, returns = c.breakout_lookback, []
    stop_pct, target_r = float(c.stop_loss_percent) / 100, float(c.target_r_multiple)
    cost = cost_percent(float(c.stop_loss_percent))
    for candles in data.values():
        entry = None
        for i in range(n, len(candles) - 1):
            row = candles[i]
            at = datetime.fromisoformat(row[0])
            if entry:
                stop, target = entry * (1 - stop_pct), entry * (1 + stop_pct * target_r)
                exit_price = None
                if float(row[3]) <= stop:  # stop assumed first if both hit
                    exit_price = min(stop, float(row[1]))
                elif float(row[2]) >= target:
                    exit_price = target
                elif at.time() >= c.square_off_at or candles[i+1][0][:10] != row[0][:10]:
                    exit_price = float(row[4])
                if exit_price:
                    returns.append((opened, row[0], (exit_price / entry - 1) * 100 - cost))
                    entry = None
                continue
            if not (9 * 60 + 25 <= at.hour * 60 + at.minute and at.time() < c.no_new_entries_after):
                continue
            prior = candles[i-n:i]
            if (float(row[4]) > max(float(x[2]) for x in prior)
                    and float(row[5]) > float(c.volume_multiplier) * sum(float(x[5]) for x in prior) / n
                    and candles[i+1][0][:10] == row[0][:10]):
                entry = float(candles[i+1][1])
                opened = candles[i+1][0]
                # ponytail: entry-bar stop/target checked from the following bar
    # Same limits as live: one position at a time, limited entries per day.
    limit, free_at, per_day, taken = LiveRunnerConfig().max_trades_per_day, "", {}, []
    for opened, closed, result in sorted(returns):
        day = opened[:10]
        if opened > free_at and per_day.get(day, 0) < limit:
            taken.append(result)
            free_at, per_day[day] = closed, per_day.get(day, 0) + 1
    returns = taken
    total = peak = drawdown = 0.0
    for r in returns:  # closed-trade equity, in percent of position size
        total += r; peak = max(peak, total); drawdown = max(drawdown, peak - total)
    loss = -sum(r for r in returns if r < 0)
    return {"max_drawdown_percent": round(drawdown, 2),
            "profit_factor": round(sum(r for r in returns if r > 0) / loss, 2) if loss else None,
            "expectancy_percent": round(total / len(returns), 3) if returns else 0,
            "trades": len(returns), "net_percent": round(sum(returns), 2),
            "win_rate": round(100 * sum(r > 0 for r in returns) / len(returns), 1) if returns else 0}

def generate(data: dict) -> tuple[LiveStrategyConfig, dict]:
    """Pick parameters on the first 70% of candles; accept only if the last 30% also profits."""
    train = {s: r[:int(len(r) * .7)] for s, r in data.items()}
    test = {s: r[int(len(r) * .7):] for s, r in data.items()}
    best = None
    for lookback in (12, 20, 30):
        for volume in (1.5, 2.0):
            for stop in (0.5, 0.8):
                for r in (1.5, 2.0):
                    config = LiveStrategyConfig(
                        name=f"Bot breakout {lookback}/{volume}x/{stop}%/{r}R", kind="breakout",
                        breakout_lookback=lookback, volume_multiplier=volume,
                        stop_loss_percent=str(stop), target_r_multiple=str(r))
                    result = backtest(train, config)
                    if result["trades"] >= 20 and (not best or result["net_percent"] > best[0]["net_percent"]):
                        best = result, config
    if not best:
        raise ValueError("NOT_ENOUGH_TRADES")
    out = backtest(test, best[1])
    if best[0]["net_percent"] <= 0 or out["net_percent"] <= 0 or out["trades"] < 10:
        raise ValueError(f"NO_PROFITABLE_STRATEGY (train {best[0]['net_percent']}%, test {out['net_percent']}%)")
    return best[1], {"train": best[0], "test": out}

class AutoTrade(Base):
    __tablename__ = "auto_trades"
    id: Mapped[int] = mapped_column(primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)

def record_trade(data: dict) -> None:
    Base.metadata.create_all(engine, tables=[AutoTrade.__table__])
    with SessionLocal() as db:
        db.add(AutoTrade(data=data)); db.commit()

def history() -> dict:
    Base.metadata.create_all(engine, tables=[AutoTrade.__table__])
    with SessionLocal() as db:
        trades = [r.data for r in db.scalars(select(AutoTrade).order_by(AutoTrade.id))]
    wins = sum(t["pnl"] for t in trades if t["pnl"] > 0)
    losses = -sum(t["pnl"] for t in trades if t["pnl"] < 0)
    total = peak = drawdown = 0.0
    for t in trades:
        total += t["pnl"]; peak = max(peak, total); drawdown = max(drawdown, peak - total)
    active = [r for r in list_all() if r["active"]]
    return {"trades": trades, "active": active[0]["config"] if active else None,
            "summary": {"count": len(trades), "net": round(total, 2),
                        "win_rate": round(100 * sum(t["pnl"] > 0 for t in trades) / len(trades), 1) if trades else 0,
                        "max_drawdown": round(drawdown, 2),
                        "profit_factor": round(wins / losses, 2) if losses else None,
                        "expectancy": round(total / len(trades), 2) if trades else 0}}
