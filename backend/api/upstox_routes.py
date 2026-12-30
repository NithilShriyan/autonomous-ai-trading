from datetime import datetime, timedelta, timezone
from decimal import Decimal
import secrets
import uuid

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Request,
    Response,
)
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from backend.brokers.models import LiveOrderApprovalRecord
from backend.brokers.upstox import (
    UpstoxClient,
    UpstoxError,
    UpstoxOrderOutcomeUnknown,
    UpstoxOrderRejected,
)
from backend.core.config import Settings, get_settings
from backend.db.session import SessionLocal
from backend.paper_trading.market_data_validator import (
    MarketDataValidator,
    MarketDataValidationError,
)
from backend.trading_worker.instrument_validation import VerifiedInstrument
from backend.trading_worker.nse_instrument_registry import (
    InstrumentRegistryError,
    NSEInstrumentRegistry,
)
from backend.trading_worker.upstox_instrument_master import (
    UpstoxInstrumentMaster,
    UpstoxInstrumentMasterError,
    UpstoxInstrumentMasterProvider,
)
from backend.trading_worker.upstox_market_data import (
    UpstoxMarketDataError,
)


router = APIRouter(prefix="/api/upstox", tags=["Upstox"])
upstox = UpstoxClient(get_settings())
ORDER_REVIEW_TTL = timedelta(seconds=90)
ACTIVE_LIVE_ORDER_STATUSES = {
    "PENDING_APPROVAL",
    "SUBMITTING",
    "SUBMISSION_UNKNOWN",
    "SUBMITTED",
    "PARTIALLY_FILLED",
    "CANCEL_REQUESTED",
    "CANCEL_UNKNOWN",
    "RECONCILIATION_REQUIRED",
}
_instrument_master_cache: tuple[datetime, UpstoxInstrumentMaster] | None = None


class OrderPreviewRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=30)
    instrument_key: str = Field(min_length=1, max_length=100)
    side: str = Field(pattern="^(BUY|SELL)$")
    quantity: int = Field(gt=0, le=100000)
    limit_price: Decimal | None = Field(default=None, gt=0)


class ConfirmOrderRequest(BaseModel):
    confirm: bool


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


def _get_instrument_master() -> UpstoxInstrumentMaster:
    global _instrument_master_cache

    now = datetime.now(timezone.utc)
    if (
        _instrument_master_cache is None
        or _instrument_master_cache[0] <= now
    ):
        master = UpstoxInstrumentMasterProvider().download()
        _instrument_master_cache = (
            now + timedelta(hours=12),
            master,
        )
    return _instrument_master_cache[1]


def get_nse_instrument_registry() -> NSEInstrumentRegistry:
    return NSEInstrumentRegistry(record_provider=_get_instrument_master().get)


def _serialize_order(record: LiveOrderApprovalRecord) -> dict:
    return {
        "approval_id": record.id,
        "symbol": record.symbol,
        "instrument_key": record.instrument_key,
        "side": record.side,
        "quantity": record.quantity,
        "order_type": "LIMIT",
        "product": "I",
        "validity": "DAY",
        "limit_price": str(record.limit_price),
        "quote_price": str(record.quote_price),
        "quote_timestamp": record.quote_timestamp.isoformat(),
        "notional_value": str(
            Decimal(str(record.limit_price)) * record.quantity
        ),
        "status": record.status,
        "created_at": record.created_at.isoformat(),
        "expires_at": record.expires_at.isoformat(),
        "upstox_order_id": record.upstox_order_id,
        "broker_status": record.broker_status,
        "filled_quantity": record.filled_quantity,
        "pending_quantity": record.pending_quantity,
        "average_price": (
            str(record.average_price)
            if record.average_price is not None
            else None
        ),
        "status_message": record.status_message,
        "error_code": record.error_code,
    }


@router.get("/status")
def connection_status(
    settings: Settings = Depends(get_settings),
):
    return {
        "configured": upstox.configured,
        "connected": upstox.connected,
        "live_orders_enabled": upstox.live_orders_ready,
        "live_trading_enabled": settings.live_trading_enabled,
        "admin_token_configured": bool(
            settings.app_admin_token
            and settings.app_admin_token.strip()
        ),
    }


@router.get("/connect", dependencies=[Depends(_require_admin)])
def connect_upstox(response: Response):
    try:
        authorization_url, state = upstox.create_authorization_url()
    except UpstoxError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    response.set_cookie(
        key="upstox_oauth_state",
        value=state,
        max_age=int(UpstoxClient.OAUTH_STATE_TTL.total_seconds()),
        httponly=True,
        secure=upstox.settings.upstox_redirect_uri.startswith("https://"),
        samesite="lax",
        path="/api/upstox/callback",
    )
    return {"authorization_url": authorization_url}


@router.get("/callback")
def upstox_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error:
        return RedirectResponse(
            f"{upstox.settings.app_frontend_url}/?upstox=denied",
            status_code=303,
        )

    state_cookie = request.cookies.get("upstox_oauth_state")
    try:
        if code is None or state is None:
            raise UpstoxError("UPSTOX_OAUTH_CALLBACK_INVALID")
        upstox.exchange_authorization_code(
            code=code,
            state=state,
            state_cookie=state_cookie,
        )
    except UpstoxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    response = RedirectResponse(
        f"{upstox.settings.app_frontend_url}/?upstox=connected",
        status_code=303,
    )
    response.delete_cookie(
        key="upstox_oauth_state",
        path="/api/upstox/callback",
    )
    return response


@router.post("/disconnect", dependencies=[Depends(_require_admin)])
def disconnect_upstox():
    upstox.disconnect()
    return {"connected": False}


@router.get("/profile", dependencies=[Depends(_require_admin)])
def upstox_profile():
    try:
        profile = upstox.get_profile()
    except UpstoxError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "user_name": profile.get("user_name"),
        "is_active": profile.get("is_active"),
        "exchanges": profile.get("exchanges", []),
        "products": profile.get("products", []),
        "order_types": profile.get("order_types", []),
    }


@router.get("/funds", dependencies=[Depends(_require_admin)])
def upstox_funds():
    try:
        funds = upstox.get_funds()
    except UpstoxError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "source": "UPSTOX_REAL_ACCOUNT",
        "available_to_trade": str(funds.available_to_trade),
        "cash_available_to_trade": str(funds.cash_available_to_trade),
        "pledge_available_to_trade": str(funds.pledge_available_to_trade),
        "fetched_at": funds.fetched_at.isoformat(),
    }


@router.post(
    "/orders/preview",
    dependencies=[Depends(_require_admin)],
)
def preview_live_order(request: OrderPreviewRequest):
    if not upstox.connected:
        raise HTTPException(status_code=409, detail="UPSTOX_NOT_CONNECTED")

    symbol = request.symbol.strip().upper()
    instrument_key = request.instrument_key.strip()

    try:
        registry = get_nse_instrument_registry()
        instrument = VerifiedInstrument(
            symbol=symbol,
            instrument_key=instrument_key,
            exchange="NSE",
            segment="NSE_EQ",
        )
        registry.verify(instrument)

        snapshot = upstox.get_quote(instrument_key, symbol)
    except (
        UpstoxError,
        UpstoxMarketDataError,
        UpstoxInstrumentMasterError,
        InstrumentRegistryError,
        MarketDataValidationError,
    ) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    price = request.limit_price or snapshot.price
    if not price.is_finite() or price <= 0:
        raise HTTPException(status_code=422, detail="INVALID_LIMIT_PRICE")

    notional = price * request.quantity
    if notional > Decimal(str(upstox.settings.max_live_order_value)):
        raise HTTPException(
            status_code=422,
            detail="MAX_LIVE_ORDER_VALUE_EXCEEDED",
        )

    if request.side == "SELL":
        try:
            positions = upstox.get_positions()
        except UpstoxError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        matching_positions = [
            position
            for position in positions
            if (
                position.get("instrument_token") == instrument_key
                and position.get("product") == "I"
            )
        ]
        try:
            available_quantity = sum(
                int(position["quantity"])
                for position in matching_positions
            )
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise HTTPException(
                status_code=502,
                detail="UPSTOX_POSITION_RESPONSE_INVALID",
            ) from exc
        if available_quantity <= 0:
            raise HTTPException(
                status_code=422,
                detail="NO_LONG_INTRADAY_POSITION_TO_SELL",
            )
        if request.quantity > available_quantity:
            raise HTTPException(
                status_code=422,
                detail="SELL_QUANTITY_EXCEEDS_INTRADAY_POSITION",
            )

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        try:
            session.execute(text("BEGIN IMMEDIATE"))
        except OperationalError as exc:
            session.rollback()
            raise HTTPException(
                status_code=409,
                detail="ORDER_REVIEW_BUSY",
            ) from exc

        existing_orders = session.scalars(
            select(LiveOrderApprovalRecord)
            .where(
                LiveOrderApprovalRecord.instrument_key == instrument_key,
                LiveOrderApprovalRecord.side == request.side,
                LiveOrderApprovalRecord.status.in_(
                    ACTIVE_LIVE_ORDER_STATUSES
                ),
            )
        ).all()
        duplicate_found = False
        for existing in existing_orders:
            existing_expires_at = existing.expires_at
            if existing_expires_at.tzinfo is None:
                existing_expires_at = existing_expires_at.replace(
                    tzinfo=timezone.utc
                )
            if (
                existing.status == "PENDING_APPROVAL"
                and existing_expires_at <= now
            ):
                existing.status = "EXPIRED"
            else:
                duplicate_found = True
                break
        if duplicate_found:
            session.rollback()
            raise HTTPException(
                status_code=409,
                detail="ACTIVE_ORDER_ALREADY_EXISTS_FOR_INSTRUMENT_AND_SIDE",
            )

        record = LiveOrderApprovalRecord(
            id=uuid.uuid4().hex,
            symbol=symbol,
            instrument_key=instrument_key,
            side=request.side,
            quantity=request.quantity,
            limit_price=price,
            quote_price=snapshot.price,
            quote_timestamp=snapshot.timestamp,
            status="PENDING_APPROVAL",
            created_at=now,
            expires_at=now + ORDER_REVIEW_TTL,
        )
        session.add(record)
        session.commit()
        session.refresh(record)
        return _serialize_order(record)


@router.get("/orders", dependencies=[Depends(_require_admin)])
def list_live_orders():
    with SessionLocal() as session:
        records = session.scalars(
            select(LiveOrderApprovalRecord)
            .order_by(LiveOrderApprovalRecord.created_at.desc())
            .limit(50)
        ).all()
        return [_serialize_order(record) for record in records]


@router.post(
    "/orders/{approval_id}/cancel",
    dependencies=[Depends(_require_admin)],
)
def cancel_live_order_review(approval_id: str):
    with SessionLocal() as session:
        record = session.get(LiveOrderApprovalRecord, approval_id)
        if record is None:
            raise HTTPException(status_code=404, detail="ORDER_REVIEW_NOT_FOUND")
        if record.status == "PENDING_APPROVAL":
            record.status = "CANCELLED"
            session.commit()
            return _serialize_order(record)
        if record.status not in {"SUBMITTED", "PARTIALLY_FILLED"}:
            raise HTTPException(status_code=409, detail="ORDER_NOT_CANCELLABLE")
        if not record.upstox_order_id:
            raise HTTPException(
                status_code=409,
                detail="BROKER_ORDER_ID_REQUIRED_FOR_CANCELLATION",
            )
        broker_order_id = record.upstox_order_id
        record.status = "CANCEL_REQUESTED"
        record.error_code = None
        session.commit()

    try:
        upstox.cancel_order(broker_order_id)
    except UpstoxOrderRejected as exc:
        with SessionLocal() as session:
            record = session.get(LiveOrderApprovalRecord, approval_id)
            if record is not None:
                record.status = (
                    "PARTIALLY_FILLED"
                    if record.filled_quantity > 0
                    else "SUBMITTED"
                )
                record.error_code = str(exc)
                session.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (UpstoxOrderOutcomeUnknown, UpstoxError) as exc:
        with SessionLocal() as session:
            record = session.get(LiveOrderApprovalRecord, approval_id)
            if record is not None:
                record.status = "CANCEL_UNKNOWN"
                record.error_code = "RECONCILE_BROKER_ORDER_BEFORE_RETRY"
                session.commit()
        raise HTTPException(
            status_code=502,
            detail="CANCEL_OUTCOME_UNKNOWN_RECONCILE_BEFORE_RETRY",
        ) from exc

    with SessionLocal() as session:
        record = session.get(LiveOrderApprovalRecord, approval_id)
        if record is None:
            raise HTTPException(status_code=500, detail="ORDER_RECORD_MISSING")
        session.refresh(record)
        return _serialize_order(record)


@router.get(
    "/orders/{approval_id}/status",
    dependencies=[Depends(_require_admin)],
)
def refresh_live_order_status(approval_id: str):
    with SessionLocal() as session:
        record = session.get(LiveOrderApprovalRecord, approval_id)
        if record is None:
            raise HTTPException(status_code=404, detail="ORDER_REVIEW_NOT_FOUND")
        if not record.upstox_order_id:
            raise HTTPException(
                status_code=409,
                detail="BROKER_ORDER_ID_NOT_AVAILABLE",
            )
        broker_order_id = record.upstox_order_id

    try:
        details = upstox.get_order_details(broker_order_id)
    except UpstoxError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    with SessionLocal() as session:
        record = session.get(LiveOrderApprovalRecord, approval_id)
        if record is None:
            raise HTTPException(status_code=404, detail="ORDER_REVIEW_NOT_FOUND")
        if (
            details.instrument_key != record.instrument_key
            or details.side != record.side
            or details.quantity != record.quantity
            or details.product != "I"
        ):
            record.status = "RECONCILIATION_REQUIRED"
            record.error_code = "BROKER_ORDER_IDENTITY_MISMATCH"
            session.commit()
            raise HTTPException(
                status_code=409,
                detail="BROKER_ORDER_IDENTITY_MISMATCH",
            )

        record.broker_status = details.status
        record.filled_quantity = details.filled_quantity
        record.pending_quantity = details.pending_quantity
        record.average_price = details.average_price
        record.status_message = (
            details.status_message[:500]
            if details.status_message is not None
            else None
        )
        record.error_code = None
        if details.status in {"COMPLETE", "COMPLETED", "FILLED"}:
            record.status = "FILLED"
        elif details.status in {"CANCELLED", "CANCELED"}:
            record.status = "CANCELLED"
        elif details.status == "REJECTED":
            record.status = "REJECTED"
        elif details.status in {
            "CANCEL PENDING",
            "CANCEL_PENDING",
            "CANCEL REQUESTED",
        }:
            record.status = "CANCEL_REQUESTED"
        elif details.filled_quantity > 0:
            record.status = "PARTIALLY_FILLED"
        else:
            record.status = "SUBMITTED"
        session.commit()
        session.refresh(record)
        return _serialize_order(record)


@router.post(
    "/orders/{approval_id}/place",
    dependencies=[Depends(_require_admin)],
)
def place_reviewed_order(
    approval_id: str,
    request: ConfirmOrderRequest,
):
    if not request.confirm:
        raise HTTPException(status_code=400, detail="EXPLICIT_CONFIRMATION_REQUIRED")
    if not upstox.live_orders_ready:
        raise HTTPException(status_code=403, detail="LIVE_ORDER_SUBMISSION_DISABLED")
    if not upstox.connected:
        raise HTTPException(status_code=409, detail="UPSTOX_NOT_CONNECTED")

    with SessionLocal() as session:
        preview = session.get(LiveOrderApprovalRecord, approval_id)
        if preview is None:
            raise HTTPException(status_code=404, detail="ORDER_REVIEW_NOT_FOUND")
        if preview.status == "SUBMITTED":
            return _serialize_order(preview)
        if preview.status != "PENDING_APPROVAL":
            raise HTTPException(status_code=409, detail=preview.status)
        if (
            Decimal(str(preview.limit_price)) * preview.quantity
            > Decimal(str(upstox.settings.max_live_order_value))
        ):
            raise HTTPException(
                status_code=422,
                detail="MAX_LIVE_ORDER_VALUE_EXCEEDED",
            )
        symbol = preview.symbol
        instrument_key = preview.instrument_key
    try:
        get_nse_instrument_registry().verify(
            VerifiedInstrument(
                symbol=symbol,
                instrument_key=instrument_key,
                exchange="NSE",
                segment="NSE_EQ",
            )
        )
        current_snapshot = upstox.get_quote(instrument_key, symbol)
        MarketDataValidator().validate_instrument(
            current_snapshot,
            expected_instrument_key=instrument_key,
        )
    except (
        UpstoxError,
        UpstoxMarketDataError,
        UpstoxInstrumentMasterError,
        InstrumentRegistryError,
        MarketDataValidationError,
    ) as exc:
        raise HTTPException(
            status_code=409,
            detail="FRESH_ORDER_QUOTE_REQUIRED",
        ) from exc
    if current_snapshot.symbol.strip().upper() != symbol:
        raise HTTPException(
            status_code=409,
            detail="ORDER_QUOTE_SYMBOL_MISMATCH",
        )

    with SessionLocal() as session:
        try:
            session.execute(text("BEGIN IMMEDIATE"))
        except OperationalError as exc:
            session.rollback()
            raise HTTPException(
                status_code=409,
                detail="ORDER_REVIEW_BUSY",
            ) from exc

        record = session.get(LiveOrderApprovalRecord, approval_id)
        if record is None:
            session.rollback()
            raise HTTPException(status_code=404, detail="ORDER_REVIEW_NOT_FOUND")
        if record.status == "SUBMITTED":
            session.commit()
            return _serialize_order(record)
        if record.status != "PENDING_APPROVAL":
            session.rollback()
            raise HTTPException(status_code=409, detail=record.status)
        expires_at = record.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            record.status = "EXPIRED"
            session.commit()
            raise HTTPException(status_code=410, detail="ORDER_REVIEW_EXPIRED")

        record.status = "SUBMITTING"
        record.submitted_at = datetime.now(timezone.utc)
        session.commit()
        order_fields = {
            "approval_id": record.id,
            "instrument_key": record.instrument_key,
            "side": record.side,
            "quantity": record.quantity,
            "limit_price": float(record.limit_price),
        }

    try:
        broker_order_id = upstox.place_limit_order(**order_fields)
    except UpstoxOrderRejected as exc:
        with SessionLocal() as session:
            record = session.get(LiveOrderApprovalRecord, approval_id)
            if record is not None:
                record.status = "REJECTED"
                record.error_code = str(exc)
                session.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (UpstoxOrderOutcomeUnknown, UpstoxError) as exc:
        with SessionLocal() as session:
            record = session.get(LiveOrderApprovalRecord, approval_id)
            if record is not None:
                record.status = "SUBMISSION_UNKNOWN"
                record.error_code = "CHECK_UPSTOX_BEFORE_RETRY"
                session.commit()
        raise HTTPException(
            status_code=502,
            detail="ORDER_OUTCOME_UNKNOWN_CHECK_UPSTOX_BEFORE_RETRY",
        ) from exc

    with SessionLocal() as session:
        record = session.get(LiveOrderApprovalRecord, approval_id)
        if record is None:
            raise HTTPException(status_code=500, detail="ORDER_RECORD_MISSING")
        record.status = "SUBMITTED"
        record.upstox_order_id = broker_order_id
        record.pending_quantity = record.quantity
        record.error_code = None
        session.commit()
        session.refresh(record)
        return _serialize_order(record)
