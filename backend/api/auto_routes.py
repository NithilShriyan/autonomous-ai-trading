import os
import json
import logging
from datetime import datetime
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from backend.api.angelone_routes import _require_admin, angelone
from backend.auto import core
from backend.auto.signals import detect
from backend.brokers.angelone import AngelOneError
from backend.core.config import get_settings
from backend.live_trading.authorization import (
    AUTHORIZATION_CONFIRMATION,
    authorization_is_active,
    create_auto_authorization,
)
from backend.live_trading.config import LiveRunnerConfig
from backend.trading_worker.live_strategy import IST, LiveStrategyConfig

router = APIRouter(prefix="/api/auto", tags=["Auto trading"], dependencies=[Depends(_require_admin)])
log = logging.getLogger(__name__)


class AuthorizationRequest(BaseModel):
    confirmation: str
    duration_minutes: int = Field(default=30, ge=1, le=120)


class ResumeRequest(BaseModel):
    confirmation: str


def _guard(action):
    try:
        return action()
    except (AngelOneError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.get("/status")
def status():
    directory = Path(LiveRunnerConfig().state_dir)
    state = directory / "state.json"
    raw_state = state.read_text(encoding="utf-8") if state.exists() else None
    try:
        state_data = json.loads(raw_state) if raw_state is not None else None
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="LIVE_STATE_INVALID") from exc
    settings = get_settings()
    authorization = directory / "auto_authorization.json"
    return {
        "stopped": (directory / "STOP").exists(),
        "mode": settings.trading_mode,
        "live_enabled": settings.live_trading_enabled,
        "authorized": authorization_is_active(authorization),
        "state": raw_state,
        "halted": state_data.get("halted") if state_data else None,
    }

@router.post("/stop")
def stop(stopped: bool):
    path = Path(LiveRunnerConfig().state_dir) / "STOP"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch() if stopped else path.unlink(missing_ok=True)
    return {"stopped": stopped}


def _append_audit(directory: Path, event: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "audit.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, separators=(",", ":"), sort_keys=True))
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


@router.post("/authorize")
def authorize(request: AuthorizationRequest):
    settings = get_settings()
    if not (
        settings.trading_mode == "AUTO"
        and settings.live_trading_enabled
        and settings.angelone_live_enabled
        and settings.broker == "angelone"
        and settings.angelone_order_tag_schema_confirmed
        and settings.angelone_stop_order_schema_confirmed
    ):
        raise HTTPException(status_code=409, detail="AUTO_MODE_NOT_ARMED")
    if request.confirmation != AUTHORIZATION_CONFIRMATION:
        raise HTTPException(status_code=400, detail="CONFIRMATION_PHRASE_INVALID")
    directory = Path(LiveRunnerConfig().state_dir)
    try:
        expires_at = create_auto_authorization(
            directory / "auto_authorization.json",
            request.duration_minutes,
        )
        _append_audit(
            directory,
            {
                "action": "auto_authorization_granted",
                "mode": "AUTO",
                "authorized_at": datetime.now().astimezone().isoformat(),
                "expires_at": expires_at.isoformat(),
                "duration_minutes": request.duration_minutes,
            },
        )
    except (OSError, ValueError) as exc:
        try:
            (directory / "auto_authorization.json").unlink(missing_ok=True)
        except OSError as cleanup_error:
            log.exception("Failed to revoke authorization after audit failure")
            raise HTTPException(
                status_code=500,
                detail="AUTO_AUTHORIZATION_STATE_UNCERTAIN",
            ) from cleanup_error
        raise HTTPException(status_code=500, detail="AUTO_AUTHORIZATION_WRITE_FAILED") from exc
    return {"authorized": True, "expires_at": expires_at.isoformat()}


@router.post("/resume")
def request_resume(request: ResumeRequest):
    if request.confirmation != "RECONCILE AND RESUME":
        raise HTTPException(status_code=400, detail="CONFIRMATION_PHRASE_INVALID")
    settings = get_settings()
    directory = Path(LiveRunnerConfig().state_dir)
    if not (
        settings.trading_mode == "AUTO"
        and settings.live_trading_enabled
        and authorization_is_active(directory / "auto_authorization.json")
    ):
        raise HTTPException(status_code=409, detail="AUTO_AUTHORIZATION_REQUIRED")
    command = directory / "RESUME"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        _append_audit(
            directory,
            {
                "action": "reconcile_and_resume_requested",
                "requested_at": datetime.now().astimezone().isoformat(),
            },
        )
        with command.open("x", encoding="utf-8") as stream:
            json.dump(
                {
                    "requested_at": datetime.now().astimezone().isoformat(),
                    "requested_mode": settings.trading_mode,
                },
                stream,
            )
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail="RESUME_ALREADY_PENDING") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="RESUME_REQUEST_WRITE_FAILED") from exc
    return {"resume_requested": True}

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
