import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, ValidationError, model_validator

from backend.brokers.angelone import AngelOneClient, AngelOneError
from backend.core.config import Settings, get_settings


router = APIRouter(prefix="/api/angelone", tags=["Angel One"])
angelone = AngelOneClient(get_settings())


class AngelOneLoginRequest(BaseModel):
    client_code: str = Field(min_length=1, max_length=32)
    pin: SecretStr
    totp: SecretStr

    @model_validator(mode="after")
    def validate_auth_secrets(self):
        pin = self.pin.get_secret_value()
        totp = self.totp.get_secret_value()
        if not pin or len(pin) > 32:
            raise ValueError("ANGELONE_PIN_INVALID")
        if len(totp) != 6 or not totp.isascii() or not totp.isdigit():
            raise ValueError("ANGELONE_TOTP_INVALID")
        return self


def _require_admin(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    expected = settings.app_admin_token
    if not expected or not expected.strip():
        raise HTTPException(
            status_code=503,
            detail="APP_ADMIN_TOKEN_NOT_CONFIGURED",
        )

    scheme, separator, supplied = (authorization or "").partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not secrets.compare_digest(supplied, expected)
    ):
        raise HTTPException(status_code=401, detail="ADMIN_AUTH_REQUIRED")


@router.get("/status")
def connection_status():
    return {
        "configured": angelone.configured,
        "connected": angelone.connected,
        "live_orders_enabled": False,
    }


@router.post("/connect", dependencies=[Depends(_require_admin)])
async def connect_angelone(request: Request):
    try:
        login_request = AngelOneLoginRequest.model_validate(
            await request.json()
        )
    except (ValidationError, ValueError):
        raise HTTPException(
            status_code=422,
            detail="ANGELONE_LOGIN_INPUT_INVALID",
        ) from None

    try:
        angelone.login(
            client_code=login_request.client_code,
            pin=login_request.pin.get_secret_value(),
            totp=login_request.totp.get_secret_value(),
        )
    except AngelOneError as exc:
        status_code = (
            401
            if str(exc) == "ANGELONE_LOGIN_REJECTED"
            else 503
            if str(exc) == "ANGELONE_NOT_CONFIGURED"
            else 502
        )
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"connected": True, "live_orders_enabled": False}


@router.get("/profile", dependencies=[Depends(_require_admin)])
def angelone_profile():
    try:
        profile = angelone.get_profile()
    except AngelOneError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    client_code = profile.get("clientcode")
    exchanges = profile.get("exchanges")
    if (
        not isinstance(client_code, str)
        or not isinstance(exchanges, list)
        or any(not isinstance(exchange, str) for exchange in exchanges)
    ):
        raise HTTPException(
            status_code=502,
            detail="ANGELONE_PROFILE_RESPONSE_INVALID",
        )
    return {
        "client_code": client_code,
        "exchanges": exchanges,
        "source": "ANGELONE_SMARTAPI",
        "live_orders_enabled": False,
    }


@router.post("/disconnect", dependencies=[Depends(_require_admin)])
def disconnect_angelone():
    angelone.disconnect()
    return {"connected": False}
