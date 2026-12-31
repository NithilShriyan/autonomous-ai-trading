from datetime import datetime
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from backend.api.angelone_routes import _require_admin, angelone
from backend.auto import core
from backend.auto.signals import detect
from backend.brokers.angelone import AngelOneError
from backend.core.config import get_settings
from backend.live_trading.config import LiveRunnerConfig
from backend.trading_worker.live_strategy import IST, LiveStrategyConfig

router = APIRouter(prefix="/api/auto", tags=["Auto trading"], dependencies=[Depends(_require_admin)])

def _guard(action):
    try:
        return action()
    except (AngelOneError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.get("/status")
def status():
    directory = Path(LiveRunnerConfig().state_dir)
    state = directory / "state.json"
    return {"stopped": (directory / "STOP").exists(),
            "live_enabled": get_settings().live_trading_enabled,
            "state": state.read_text() if state.exists() else None}

@router.post("/stop")
def stop(stopped: bool):
    path = Path(LiveRunnerConfig().state_dir) / "STOP"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch() if stopped else path.unlink(missing_ok=True)
    return {"stopped": stopped}

@router.get("/strategies")
def strategies():
    return core.list_all()

@router.post("/strategies")
def add(config: LiveStrategyConfig):
    return {"id": core.save(config, "user", {})}

@router.post("/strategies/{strategy_id}/activate")
def activate(strategy_id: int):
    if not core.activate(strategy_id):
        raise HTTPException(status_code=404, detail="NOT_FOUND")
    return {"active": strategy_id}

def _data(days):
    if not angelone.connected and angelone.automatic_login_configured:
        angelone.login_from_settings()
    return core.fetch(angelone, get_settings(), LiveRunnerConfig().state_dir, days)

@router.post("/scan")
def scan():
    config = LiveStrategyConfig(name="scan", kind="breakout")
    return _guard(lambda: core.scan(_data(5), config, get_settings().max_live_order_value))

@router.post("/generate")
def generate():
    def run():
        config, metrics = core.generate(_data(90))
        return {"id": core.save(config, "bot", metrics), "metrics": metrics}
    return _guard(run)

@router.get("/history")
def history():
    return core.history()

@router.post("/signals")
def signals():
    return _guard(lambda: detect(_data(5), datetime.now(IST)))
