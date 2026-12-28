from fastapi import FastAPI
from backend.api.routes import router
from backend.core.config import get_settings


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
)
app.include_router(router)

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
    return {
        "status": "healthy",
        "trading_mode": settings.trading_mode,
        "live_trading_enabled": settings.live_trading_enabled,
    }