from datetime import date, time
from decimal import Decimal
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LiveRunnerConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ANGELONE_",
        env_file=".env",
        extra="ignore",
    )

    strategy_file: str = "live_strategy.json"
    state_dir: str = "live_data"
    entry_start: time = time(9, 30)
    entry_end: time = time(14, 45)
    square_off: time = time(15, 0)
    max_trades_per_day: int = Field(default=3, ge=1, le=20)
    quote_max_age_seconds: int = Field(default=5, ge=1, le=30)
    estimated_round_trip_cost: Decimal = Field(
        default=Decimal("0"),
        ge=0,
        allow_inf_nan=False,
    )
    max_entry_deviation_percent: float = Field(
        default=0.5,
        gt=0,
        le=2,
        allow_inf_nan=False,
    )

    holidays: str = ""  # comma-separated YYYY-MM-DD, from the NSE holiday circular

    @property
    def holiday_dates(self) -> set[date]:
        return {date.fromisoformat(d.strip()) for d in self.holidays.split(",") if d.strip()}

    @model_validator(mode="after")
    def validate_session_times(self):
        if not (
            time(9, 15)
            <= self.entry_start
            < self.entry_end
            < self.square_off
            <= time(15, 15)
        ):
            raise ValueError("ANGELONE_SESSION_TIMES_INVALID")
        self.holiday_dates  # a mistyped date must fail at startup
        return self
