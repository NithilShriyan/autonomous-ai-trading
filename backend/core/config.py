from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.core.trading_settings import configured_initial_capital


class Settings(BaseSettings):
    app_name: str = "Autonomous AI Trading Platform"

    environment: Literal[
        "development", "testing", "production"
    ] = "development"

    market: Literal["NSE_CASH"] = "NSE_CASH"
    broker: Literal["angelone"] = "angelone"

    trading_mode: Literal["DISABLED", "MANUAL", "AUTO"] = "DISABLED"

    live_trading_enabled: bool = False
    angelone_live_enabled: bool = False
    angelone_order_tag_schema_confirmed: bool = False
    angelone_stop_order_schema_confirmed: bool = False
    app_admin_token: str | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None

    angelone_api_key: SecretStr | None = None
    angelone_client_code: str | None = None
    angelone_pin: SecretStr | None = None
    angelone_totp_secret: SecretStr | None = None
    angelone_client_local_ip: str | None = None
    angelone_client_public_ip: str | None = None
    angelone_mac_address: str | None = None
    app_frontend_url: str = "http://localhost:5173"
    max_live_order_value: float = Field(
        default_factory=configured_initial_capital,
        gt=0,
        allow_inf_nan=False,
    )

    initial_capital: float = Field(
        default_factory=configured_initial_capital,
        gt=0,
        allow_inf_nan=False,
    )

    risk_per_trade_percent: float = Field(
        default=0.5,
        gt=0,
        le=100,
        allow_inf_nan=False,
    )

    max_daily_loss_percent: float = Field(
        default=2.0,
        gt=0,
        le=100,
        allow_inf_nan=False,
    )

    max_exposure_percent: float = Field(
        default=100.0,
        gt=0,
        le=100,
        allow_inf_nan=False,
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
    def validate_live_trading(self):
        if self.trading_mode == "AUTO" and not self.live_trading_enabled:
            raise ValueError(
                "AUTO mode requires LIVE_TRADING_ENABLED=true."
            )
        if self.live_trading_enabled and self.trading_mode != "AUTO":
            raise ValueError(
                "LIVE_TRADING_ENABLED requires TRADING_MODE=AUTO."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()