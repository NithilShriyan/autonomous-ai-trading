from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from sqlalchemy import text, update
from sqlalchemy.exc import SQLAlchemyError

from backend.api.angelone_routes import router as angelone_router
from backend.api.research_routes import router as research_router
from backend.api.upstox_routes import router as upstox_router
from backend.api.routes import router
from backend.api.auto_routes import router as auto_router
from backend.brokers.models import LiveOrderApprovalRecord
from backend.core.config import get_settings
from backend.db.base import Base
from backend.db.session import SessionLocal, engine


settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.environment != "production":
        import backend.db.models
        import backend.paper_trading.execution_ledger_models
        import backend.paper_trading.persistence_models
        import backend.trading_worker.cycle_state_models
        import backend.trading_worker.instrument_binding_models

        Base.metadata.create_all(bind=engine)
    with SessionLocal() as session:
        session.execute(
            update(LiveOrderApprovalRecord)
            .where(LiveOrderApprovalRecord.status == "SUBMITTING")
            .values(
                status="SUBMISSION_UNKNOWN",
                error_code="CHECK_UPSTOX_BEFORE_RETRY",
            )
        )
        session.commit()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
)
app.include_router(router)
app.include_router(auto_router)
app.include_router(upstox_router)
app.include_router(angelone_router)
app.include_router(research_router)


@app.get("/")
def home():
    return {
        "application": settings.app_name,
        "market": settings.market,
        "broker": settings.broker,
        "mode": settings.trading_mode,
        "status": "running",
    }


@app.get("/health")
def health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail="DATABASE_UNAVAILABLE",
        ) from exc

    return {
        "status": "healthy",
        "database": "healthy",
        "trading_mode": settings.trading_mode,
        "live_trading_enabled": settings.live_trading_enabled,
    }