from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, TypeVar
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.trading_worker.cycle_state_models import (
    TradingCycleStateRecord,
)

T = TypeVar("T")


class CycleAlreadyRunning(Exception):
    """Raised when another worker owns the trading cycle."""


class CycleLeaseLost(Exception):
    """Raised when this worker no longer owns the persistent cycle lease."""


class CycleStatePersistenceError(Exception):
    """Raised when cycle ownership or completion cannot be persisted."""


@dataclass(frozen=True)
class CycleGuardResult:
    completed: bool


@dataclass(frozen=True)
class PersistentCycleStatus:
    running: bool
    status: str
    started_at: datetime | None
    last_completed_at: datetime | None
    last_error: str | None


class PersistentCycleGuard:
    """
    Serialize trading cycles with a short-lived SQLite lease.

    The lease is committed before the callback runs, so external API calls
    never hold a SQLite write transaction.
    """

    STATE_ID = 1

    def __init__(
        self,
        session_factory: Callable[[], Session],
        lease_seconds: int = 300,
        clock: Callable[[], datetime] | None = None,
    ):
        if lease_seconds < 1:
            raise ValueError("Lease duration must be positive.")
        self.session_factory = session_factory
        self.lease_duration = timedelta(seconds=lease_seconds)
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def status(self) -> PersistentCycleStatus:
        now = self._now()
        with self.session_factory() as session:
            self._require_sqlite(session)
            state = session.get(TradingCycleStateRecord, self.STATE_ID)
            if state is None:
                return PersistentCycleStatus(
                    running=False,
                    status="IDLE",
                    started_at=None,
                    last_completed_at=None,
                    last_error=None,
                )
            lease_until = self._as_utc(state.lease_until)
            return PersistentCycleStatus(
                running=(
                    state.owner_token is not None
                    and lease_until is not None
                    and lease_until > now
                ),
                status=state.status,
                started_at=state.started_at,
                last_completed_at=state.last_completed_at,
                last_error=state.last_error,
            )

    def run_once(self, cycle: Callable[[], T]) -> T:
        owner_token = uuid4().hex
        self._claim(owner_token)

        try:
            result = cycle()
        except Exception as exc:
            try:
                self._finish(
                    owner_token,
                    status="FAILED",
                    error=type(exc).__name__,
                )
            except Exception as finish_error:
                raise CycleStatePersistenceError(
                    "CYCLE_FAILURE_STATE_COULD_NOT_BE_SAVED"
                ) from finish_error
            raise

        self._finish(
            owner_token,
            status="COMPLETED",
            error=None,
        )
        return result

    def _claim(self, owner_token: str) -> None:
        now = self._now()
        with self.session_factory() as session:
            self._require_sqlite(session)
            if session.in_transaction():
                raise RuntimeError("SESSION_ALREADY_IN_TRANSACTION")

            try:
                session.execute(text("BEGIN IMMEDIATE"))
                state = session.get(
                    TradingCycleStateRecord,
                    self.STATE_ID,
                )
                lease_until = (
                    self._as_utc(state.lease_until)
                    if state is not None
                    else None
                )
                if (
                    state is not None
                    and state.owner_token is not None
                    and lease_until is not None
                    and lease_until > now
                ):
                    session.rollback()
                    raise CycleAlreadyRunning(
                        "TRADING_CYCLE_ALREADY_RUNNING"
                    )

                if state is None:
                    state = TradingCycleStateRecord(
                        id=self.STATE_ID,
                        status="RUNNING",
                    )
                    session.add(state)

                state.owner_token = owner_token
                state.lease_until = now + self.lease_duration
                state.status = "RUNNING"
                state.started_at = now
                state.last_error = None
                session.commit()
            except CycleAlreadyRunning:
                raise
            except Exception as exc:
                session.rollback()
                raise CycleAlreadyRunning(
                    "CYCLE_LEASE_UNAVAILABLE"
                ) from exc

    def _finish(
        self,
        owner_token: str,
        *,
        status: str,
        error: str | None,
    ) -> None:
        with self.session_factory() as session:
            self._require_sqlite(session)
            if session.in_transaction():
                raise RuntimeError("SESSION_ALREADY_IN_TRANSACTION")
            try:
                session.execute(text("BEGIN IMMEDIATE"))
                state = session.get(
                    TradingCycleStateRecord,
                    self.STATE_ID,
                )
                if state is None or state.owner_token != owner_token:
                    session.rollback()
                    raise CycleLeaseLost("TRADING_CYCLE_LEASE_LOST")

                state.owner_token = None
                state.lease_until = None
                state.status = status
                state.last_completed_at = self._now()
                state.last_error = error
                session.commit()
            except CycleLeaseLost:
                raise
            except Exception as exc:
                session.rollback()
                raise CycleStatePersistenceError(
                    "CYCLE_COMPLETION_STATE_COULD_NOT_BE_SAVED"
                ) from exc

    @staticmethod
    def _require_sqlite(session: Session) -> None:
        if session.get_bind().dialect.name != "sqlite":
            raise RuntimeError("SQLITE_REQUIRED")

    def _now(self) -> datetime:
        now = self.clock()
        if now.tzinfo is None:
            raise ValueError("Cycle clock must return timezone-aware time.")
        return now.astimezone(timezone.utc)

    @staticmethod
    def _as_utc(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
