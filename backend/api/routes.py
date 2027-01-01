from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.api.angelone_routes import _require_admin
from backend.api.state import get_or_create_paper_account
from backend.db.session import get_db
from backend.discovery.generator import AutonomousStrategyGenerator
from backend.market_data.models import Timeframe
from backend.market_data.simulator import SimulatedMarketDataProvider
from backend.market_regime.engine import MarketRegimeEngine
from backend.paper_trading.atomic_execution import AtomicPaperExecution
from backend.paper_trading.persistence_models import (
    PaperPositionRecord,
    PaperTradeRecord,
    PaperTradingLockRecord,
)
from backend.paper_trading.repository import PaperTradingRepository
from backend.paper_trading.safety_lock import PaperTradingSafetyLock


router = APIRouter(prefix="/api", tags=["Trading Research"],
                   dependencies=[Depends(_require_admin)])


class MarketRegimeRequest(BaseModel):
    instrument: str = Field(min_length=1)
    timeframe: Timeframe = Timeframe.MINUTE_5


@router.get("/account")
def account_status(session: Session = Depends(get_db)):
    account = get_or_create_paper_account(session)
    positions = list(
        session.scalars(
            select(PaperPositionRecord).where(
                PaperPositionRecord.account_id == account.id
            )
        ).all()
    )
    trade_count = session.scalar(
        select(func.count(PaperTradeRecord.id)).where(
            PaperTradeRecord.account_id == account.id
        )
    ) or 0
    realized_pnl = session.scalar(
        select(func.coalesce(func.sum(PaperTradeRecord.net_pnl), 0)).where(
            PaperTradeRecord.account_id == account.id
        )
    )
    lock = session.scalar(
        select(PaperTradingLockRecord).where(
            PaperTradingLockRecord.account_id == account.id
        )
    )

    return {
        "mode": "PAPER",
        "initial_capital": str(account.initial_capital),
        "cash": str(account.cash),
        "open_positions": len(positions),
        "closed_trades": trade_count,
        "position_book_value": str(sum(
            (position.entry_price * position.quantity for position in positions),
            Decimal("0"),
        )),
        "realized_pnl": str(realized_pnl or Decimal("0")),
        "daily_realized_pnl": str(
            AtomicPaperExecution(session).get_daily_realized_pnl(account.id)
        ),
        "emergency_stopped": account.emergency_stopped,
        "safety_locked": lock is None or lock.locked,
        "safety_lock_reason": (
            lock.reason if lock is not None else "LOCK_RECORD_MISSING"
        ),
    }


@router.get("/positions")
def get_positions(session: Session = Depends(get_db)):
    account = get_or_create_paper_account(session)
    positions = session.scalars(
        select(PaperPositionRecord)
        .where(PaperPositionRecord.account_id == account.id)
        .order_by(PaperPositionRecord.entry_time)
    ).all()
    return [
        {
            "symbol": position.symbol,
            "quantity": position.quantity,
            "entry_price": str(position.entry_price),
            "entry_cost": str(position.entry_cost),
            "entry_time": position.entry_time.isoformat(),
        }
        for position in positions
    ]


@router.get("/trades")
def get_trades(session: Session = Depends(get_db)):
    account = get_or_create_paper_account(session)
    trades = session.scalars(
        select(PaperTradeRecord)
        .where(PaperTradeRecord.account_id == account.id)
        .order_by(PaperTradeRecord.closed_at.desc())
    ).all()
    return [
        {
            "symbol": trade.symbol,
            "quantity": trade.quantity,
            "entry_price": str(trade.entry_price),
            "exit_price": str(trade.exit_price),
            "net_pnl": str(trade.net_pnl),
            "gross_pnl": str(trade.gross_pnl),
            "entry_cost": str(trade.entry_cost),
            "exit_cost": str(trade.exit_cost),
            "closed_at": trade.closed_at.isoformat(),
            "exit_reason": "NOT_RECORDED",
        }
        for trade in trades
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
def emergency_stop(session: Session = Depends(get_db)):
    account = get_or_create_paper_account(session)
    PaperTradingRepository(session).set_emergency_stop(
        account.id,
        True,
    )
    PaperTradingSafetyLock(session).lock(
        account.id,
        "EMERGENCY_STOP",
    )

    return {
        "status": "STOPPED",
        "message": "New paper-trade entries are disabled.",
    }