"""Validated, non-secret settings for the HMM regime-trading system."""

from pathlib import Path
from datetime import date, time
import re
from typing import Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


def configured_initial_capital() -> float:
    """Read the single documented capital placeholder from settings.yaml."""
    settings_path = Path(__file__).resolve().parents[2] / "config" / "settings.yaml"
    with settings_path.open("r", encoding="utf-8") as source:
        raw_settings = yaml.safe_load(source)
    try:
        return float(raw_settings["backtest"]["initial_capital"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            "CONFIGURED_INITIAL_CAPITAL_MUST_BE_SET_IN_SETTINGS_YAML"
        ) from exc


class BrokerSettings(BaseModel):
    """Market and product selection; broker credentials are environment-only."""

    model_config = ConfigDict(extra="forbid")

    provider: Literal["angelone"] = "angelone"
    product: Literal["DELIVERY", "INTRADAY"] = "DELIVERY"
    symbols: list[str] = Field(default_factory=list)
    timeframe: Literal["1d", "5m"] = "1d"
    market_proxy: str = "NIFTY 50"
    volume_proxy: str = "NIFTYBEES-EQ"

    @model_validator(mode="after")
    def validate_product_timeframe(self):
        expected = "1d" if self.product == "DELIVERY" else "5m"
        if self.timeframe != expected:
            raise ValueError(
                f"{self.product} requires timeframe {expected!r}"
            )
        if any(not symbol.strip() for symbol in self.symbols):
            raise ValueError("Symbols cannot be blank")
        if len(self.symbols) != len(set(self.symbols)):
            raise ValueError("Symbols must be unique")
        return self


class WatchlistInstrument(BaseModel):
    """A configured, non-secret exchange-qualified trading instrument."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1, max_length=30)
    exchange: Literal["NSE", "BSE"] = "NSE"
    active: bool = True

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not re.fullmatch(r"[A-Z0-9&-]{1,30}", normalized):
            raise ValueError("Watchlist symbols must be exchange-safe identifiers")
        return normalized


class HMMSettings(BaseModel):
    """Candidate and causal-filter settings for future HMM training."""

    model_config = ConfigDict(extra="forbid")

    n_candidates: int = Field(default=5, ge=3, le=7)
    n_init: int = Field(default=10, ge=1)
    covariance_type: Literal["full"] = "full"
    min_train_bars: int = Field(default=504, ge=504)
    min_intraday_train_bars: int = Field(default=9450, ge=9450)
    min_bars_per_state: int = Field(default=28, ge=1)
    min_covar: float = Field(default=0.001, gt=0)
    standardization_window: int = Field(default=252, ge=2)
    stability_bars: int = Field(default=3, ge=1)
    flicker_window: int = Field(default=20, ge=2)
    flicker_threshold: int = Field(default=4, ge=1)
    min_confidence: float = Field(default=0.55, gt=0, le=1)
    max_iter: int = Field(default=500, ge=1)


class StrategySettings(BaseModel):
    """Regime allocation targets and leverage preferences."""

    model_config = ConfigDict(extra="forbid")

    low_vol_allocation: float = Field(default=0.95, gt=0, le=1)
    mid_vol_allocation_trend: float = Field(default=0.95, gt=0, le=1)
    mid_vol_allocation_no_trend: float = Field(default=0.60, gt=0, le=1)
    high_vol_allocation: float = Field(default=0.60, gt=0, le=1)
    low_vol_leverage: float = Field(default=1.25, ge=1, le=1.25)
    allow_low_vol_leverage: bool = False
    rebalance_threshold: float = Field(default=0.10, ge=0, le=1)
    rebalance_threshold_mode: Literal[
        "percentage_points",
        "relative",
    ] = "percentage_points"
    uncertainty_size_mult: float = Field(default=0.50, gt=0, le=1)


class RiskSettings(BaseModel):
    """Portfolio risk limits represented as fractions unless noted otherwise."""

    model_config = ConfigDict(extra="forbid")

    max_risk_per_trade: float = Field(default=0.01, gt=0, le=1)
    max_exposure: float = Field(default=0.80, gt=0, le=1)
    max_leverage: float = Field(default=1.25, ge=1, le=1.25)
    max_single_position: float = Field(default=0.15, gt=0, le=1)
    max_concurrent: int = Field(default=5, ge=1)
    max_daily_trades: int = Field(default=20, ge=1)
    daily_dd_reduce: float = Field(default=0.02, gt=0, le=1)
    daily_dd_halt: float = Field(default=0.03, gt=0, le=1)
    weekly_dd_reduce: float = Field(default=0.05, gt=0, le=1)
    weekly_dd_halt: float = Field(default=0.07, gt=0, le=1)
    max_dd_from_peak: float = Field(default=0.10, gt=0, le=1)
    breaker_liquidation_policy: Literal["CLOSE_ALL", "KEEP_POSITIONS"] = (
        "CLOSE_ALL"
    )
    max_sector_exposure: float = Field(default=0.30, gt=0, le=1)
    max_orders_per_day: int = Field(default=20, ge=1)
    min_position_inr: float = Field(default=100.0, ge=0)
    max_bid_ask_spread_pct: float = Field(default=0.005, gt=0, le=1)
    duplicate_order_seconds: int = Field(default=60, ge=0)
    correlation_reduce: float = Field(default=0.70, gt=0, le=1)
    correlation_reject: float = Field(default=0.85, gt=0, le=1)
    correlation_window_days: int = Field(default=60, ge=2)
    sector_map: dict[str, str] = Field(default_factory=dict)
    halt_lock_path: str = "trading_halted.lock"

    @model_validator(mode="after")
    def validate_drawdown_thresholds(self):
        if self.daily_dd_reduce >= self.daily_dd_halt:
            raise ValueError("daily_dd_reduce must be below daily_dd_halt")
        if self.weekly_dd_reduce >= self.weekly_dd_halt:
            raise ValueError("weekly_dd_reduce must be below weekly_dd_halt")
        return self


class BacktestSettings(BaseModel):
    """Walk-forward windows and cost assumptions for research only."""

    model_config = ConfigDict(extra="forbid")

    slippage_pct: float = Field(default=0.0005, ge=0, le=1)
    initial_capital: float = Field(
        default_factory=configured_initial_capital,
        gt=0,
    )
    train_window: int = Field(default=504, ge=1)
    test_window: int = Field(default=126, ge=1)
    step_size: int = Field(default=126, ge=1)
    risk_free_rate: float | None = Field(default=None, ge=0, le=1)
    currency: Literal["INR"] = "INR"
    initial_capital_confirmed: bool = False
    delivery_execution_model: Literal[
        "COMPLETED_DAILY_NEXT_OPEN",
        "PRE_CLOSE_5M_NEXT_OPEN",
    ] = "COMPLETED_DAILY_NEXT_OPEN"
    delivery_execution_model_confirmed: bool = False
    delivery_preclose_cutoff: time | None = None
    intraday_entry_cutoff: time = time(14, 45)
    intraday_square_off: time = time(15, 0)
    risk_free_rate_confirmed: bool = False
    random_benchmark_seeds: int = Field(default=100, ge=1, le=10000)
    random_benchmark_seed: int = 2025

    @model_validator(mode="after")
    def validate_execution_configuration(self):
        if self.intraday_entry_cutoff >= self.intraday_square_off:
            raise ValueError(
                "INTRADAY_ENTRY_CUTOFF_MUST_PRECEDE_SQUARE_OFF"
            )
        if self.delivery_execution_model == "PRE_CLOSE_5M_NEXT_OPEN":
            if self.delivery_preclose_cutoff is None:
                raise ValueError("DELIVERY_PRECLOSE_CUTOFF_REQUIRED")
            if not time(9, 15) < self.delivery_preclose_cutoff < time(15, 30):
                raise ValueError("DELIVERY_PRECLOSE_CUTOFF_OUTSIDE_NSE_SESSION")
        return self


class MonitoringSettings(BaseModel):
    """Dashboard refresh and alert rate-limit settings."""

    model_config = ConfigDict(extra="forbid")

    dashboard_refresh_seconds: int = Field(default=5, ge=1)
    alert_rate_limit_minutes: int = Field(default=15, ge=1)


class TradingSettings(BaseModel):
    """Complete non-secret configuration for the HMM trading system."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["DISABLED", "MANUAL", "AUTO"] = "DISABLED"
    watchlist: list[WatchlistInstrument] = Field(default_factory=list)
    market_holidays: list[str] = Field(default_factory=list)
    broker: BrokerSettings = Field(default_factory=BrokerSettings)
    hmm: HMMSettings = Field(default_factory=HMMSettings)
    strategy: StrategySettings = Field(default_factory=StrategySettings)
    risk: RiskSettings = Field(default_factory=RiskSettings)
    backtest: BacktestSettings = Field(default_factory=BacktestSettings)
    monitoring: MonitoringSettings = Field(default_factory=MonitoringSettings)

    @model_validator(mode="after")
    def validate_watchlist(self):
        identities = [
            (instrument.exchange, instrument.symbol)
            for instrument in self.watchlist
        ]
        if len(identities) != len(set(identities)):
            raise ValueError("WATCHLIST_INSTRUMENTS_MUST_BE_UNIQUE")
        for holiday in self.market_holidays:
            try:
                date.fromisoformat(holiday)
            except ValueError as exc:
                raise ValueError("MARKET_HOLIDAYS_MUST_USE_ISO_DATES") from exc
        return self

    @property
    def active_symbols(self) -> list[str]:
        configured = [
            (
                f"{instrument.symbol}.BO"
                if instrument.exchange == "BSE"
                else instrument.symbol
            )
            for instrument in self.watchlist
            if instrument.active
        ]
        return configured or self.broker.symbols

    @property
    def approval_ready(self) -> bool:
        return bool(
            self.active_symbols
            and self.backtest.initial_capital_confirmed
            and self.backtest.risk_free_rate is not None
            and self.backtest.risk_free_rate_confirmed
            and self.backtest.delivery_execution_model_confirmed
        )


def load_trading_settings(
    path: str | Path | None = None,
) -> TradingSettings:
    """Load and validate non-secret YAML settings without loading credentials."""
    settings_path = (
        Path(path)
        if path is not None
        else Path(__file__).resolve().parents[2] / "config" / "settings.yaml"
    )
    with settings_path.open("r", encoding="utf-8") as source:
        raw_settings = yaml.safe_load(source)
    if not isinstance(raw_settings, dict):
        raise ValueError("Trading settings YAML must contain a mapping")
    return TradingSettings.model_validate(raw_settings)
