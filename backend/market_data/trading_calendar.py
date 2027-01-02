"""NSE session-calendar helpers shared by market-data validation and backtests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd


IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class NSETradingCalendar:
    """Weekday NSE calendar with exchange holidays supplied by configuration."""

    holidays: frozenset[date] = frozenset()

    @classmethod
    def from_iso_dates(cls, holidays: list[str] | tuple[str, ...]):
        return cls(frozenset(date.fromisoformat(item) for item in holidays))

    def is_session_day(self, day: date) -> bool:
        return day.weekday() < 5 and day not in self.holidays

    def is_session_timestamp(self, timestamp: datetime | pd.Timestamp) -> bool:
        local = pd.Timestamp(timestamp)
        if local.tzinfo is None:
            raise ValueError("NSE session timestamps must be timezone-aware")
        local = local.tz_convert(IST)
        return (
            self.is_session_day(local.date())
            and time(9, 15) <= local.time().replace(tzinfo=None) <= time(15, 30)
        )

    def next_session_day(self, day: date) -> date:
        candidate = day + timedelta(days=1)
        while not self.is_session_day(candidate):
            candidate += timedelta(days=1)
        return candidate
