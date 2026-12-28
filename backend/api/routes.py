from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.api.state import paper_engine
from backend.discovery.generator import AutonomousStrategyGenerator
from backend.market_data.models import Timeframe
from backend.market_data.simulator import SimulatedMarketDataProvider
from backend.market_regime.engine import MarketRegimeEngine


router = APIRouter(prefix="/api", tags=["Trading Research"])


class MarketRegimeRequest(BaseModel):
    instrument: str = Field(min_length=1)
    timeframe: Timeframe = Timeframe.MINUTE_5


@router.get("/account")
def account_status():
    account = paper_engine.account

    return {
        "mode": "PAPER",
        "initial_capital": str(account.initial_capital),
        "cash": str(account.cash),
        "open_positions": len(account.positions),
        "closed_trades": len(account.closed_trades),
    }


@router.get("/positions")
def get_positions():
    return [
        {
            "symbol": position.symbol,
            "quantity": position.quantity,
            "entry_price": str(position.entry_price),
            "entry_time": position.entry_time.isoformat(),
        }
        for position in paper_engine.account.positions.values()
    ]


@router.get("/trades")
def get_trades():
    return [
        {
            "symbol": trade.symbol,
            "quantity": trade.quantity,
            "entry_price": str(trade.entry_price),
            "exit_price": str(trade.exit_price),
            "net_pnl": str(trade.net_pnl),
            "exit_reason": trade.exit_reason,
        }
        for trade in paper_engine.account.closed_trades
    ]


@router.get("/strategies/generate")
def generate_strategies(count: int = 5):
    if count < 1 or count > 20:
        raise HTTPException(
            status_code=400,
            detail="Count must be between 1 and 20.",
        )

    generator = AutonomousStrategyGenerator(seed=42)

    strategies = generator.generate(count=count)

    return [
        strategy.model_dump(mode="json")
        for strategy in strategies
    ]


@router.post("/market-regime")
def analyze_market_regime(request: MarketRegimeRequest):
    provider = SimulatedMarketDataProvider(seed=42)

    data = provider.get_historical_data(
        instrument=request.instrument,
        timeframe=request.timeframe,
        start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        end=datetime(2026, 1, 5, tzinfo=timezone.utc),
    )

    result = MarketRegimeEngine().analyze(data)

    return {
        "data_source": "SIMULATED",
        "instrument": request.instrument,
        "trend": result.trend.value,
        "volatility": result.volatility.value,
        "breakout": bool(result.breakout),
        "confidence": result.confidence,
        "explanation": result.explanation,
    }


@router.post("/emergency-stop")
def emergency_stop():
    paper_engine.risk_engine.emergency_stop()

    return {
        "status": "STOPPED",
        "message": "New paper-trade entries are disabled.",
    }