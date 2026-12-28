from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Autonomous AI Trading Platform"

    environment: Literal[
        "development", "testing", "production"
    ] = "development"

    market: Literal["NSE_CASH"] = "NSE_CASH"
    broker: Literal["upstox"] = "upstox"

    trading_mode: Literal["PAPER", "LIVE"] = "PAPER"

    live_trading_enabled: bool = False

    initial_capital: float = Field(default=5000, gt=0)

    risk_per_trade_percent: float = Field(
        default=0.5, gt=0, le=100
    )

    max_daily_loss_percent: float = Field(
        default=2.0, gt=0, le=100
    )

    max_open_positions: int = Field(default=1, ge=1)

    leverage_enabled: bool = False
    short_selling_enabled: bool = False

    database_url: str = "sqlite:///./trading.db"

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )

    @model_validator(mode="after")
    def block_live_trading(self):
        if self.trading_mode == "LIVE":
            raise ValueError(
                "Live trading is not implemented or authorized."
            )

        if self.live_trading_enabled:
            raise ValueError(
                "Live trading cannot be enabled in this build."
            )

        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()