from dataclasses import dataclass
from typing import Callable, TypeVar

from sqlalchemy import text
from sqlalchemy.orm import Session

T = TypeVar("T")


class CycleAlreadyRunning(Exception):
    """Raised when another worker owns the trading cycle."""


@dataclass(frozen=True)
class CycleGuardResult:
    completed: bool


class PersistentCycleGuard:
    """
    Serialize paper-trading cycles using SQLite write locking.

    The lock is held for the duration of the cycle.

    PAPER TRADING ONLY.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session],
    ):
        self.session_factory = session_factory

    def run_once(
        self,
        cycle: Callable[[], T],
    ) -> T:

        with self.session_factory() as session:
            if session.get_bind().dialect.name != "sqlite":
                raise RuntimeError(
                    "SQLITE_REQUIRED"
                )

            if session.in_transaction():
                raise RuntimeError(
                    "SESSION_ALREADY_IN_TRANSACTION"
                )

            try:
                session.execute(text("BEGIN IMMEDIATE"))
            except Exception as exc:
                session.rollback()
                raise CycleAlreadyRunning(
                    "CYCLE_DATABASE_LOCK_UNAVAILABLE"
                ) from exc

            try:
                result = cycle()
                session.commit()
                return result
            except Exception:
                session.rollback()
                raise
