from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal, Sequence
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


IST = ZoneInfo("Asia/Kolkata")
INTERVAL_MINUTES = {
    "FIVE_MINUTE": 5,
    "FIFTEEN_MINUTE": 15,
}


class LiveStrategyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    enabled: bool = False
    dry_run: bool = True
    name: str = Field(min_length=1, max_length=80)
    broker: Literal["angelone"] = "angelone"
    exchange: Literal["NSE"] = "NSE"
    symbols: list[str] = Field(default_factory=list, max_length=25)
    timeframe: Literal["FIVE_MINUTE", "FIFTEEN_MINUTE"] = "FIVE_MINUTE"
    kind: Literal["ema", "breakout"] = "ema"
    breakout_lookback: int = Field(default=20, ge=5, le=60)
    volume_multiplier: Decimal = Field(default=Decimal("1.5"), ge=1, le=10)
    ema_fast_period: int = Field(default=9, ge=2, le=50)
    ema_slow_period: int = Field(default=21, ge=3, le=100)
    rsi_period: int = Field(default=14, ge=2, le=50)
    entry_rsi_min: Decimal = Field(default=Decimal("55"), ge=0, le=100)
    exit_rsi_max: Decimal = Field(default=Decimal("45"), ge=0, le=100)
    stop_loss_percent: Decimal = Field(
        default=Decimal("0.5"), gt=0, le=5
    )
    target_r_multiple: Decimal = Field(
        default=Decimal("1.5"), gt=0, le=10
    )
    no_new_entries_after: time = time(14, 45)
    square_off_at: time = time(15, 0)

    @field_validator("symbols")
    @classmethod
    def validate_symbols(cls, values: list[str]) -> list[str]:
        normalized = [value.strip().upper() for value in values]
        if any(
            not value
            or len(value) > 30
            or any(character.isspace() for character in value)
            for value in normalized
        ):
            raise ValueError("STRATEGY_SYMBOL_INVALID")
        if len(set(normalized)) != len(normalized):
            raise ValueError("STRATEGY_SYMBOL_DUPLICATE")
        return normalized

    @model_validator(mode="after")
    def validate_strategy(self):
        if self.ema_fast_period >= self.ema_slow_period:
            raise ValueError("EMA_FAST_MUST_BE_LESS_THAN_EMA_SLOW")
        if self.entry_rsi_min <= self.exit_rsi_max:
            raise ValueError("ENTRY_RSI_MUST_EXCEED_EXIT_RSI")
        if self.no_new_entries_after >= self.square_off_at:
            raise ValueError("ENTRY_CUTOFF_MUST_PRECEDE_SQUARE_OFF")
        return self


@dataclass(frozen=True)
class StrategySignal:
    action: Literal["BUY", "SELL", "HOLD", "NO_TRADE"]
    reason: str
    reference_price: Decimal | None = None
    stop_loss: Decimal | None = None
    target: Decimal | None = None


def load_live_strategy(path: str | Path) -> LiveStrategyConfig:
    try:
        raw = Path(path).read_text(encoding="utf-8")
        return LiveStrategyConfig.model_validate_json(raw)
    except (OSError, ValueError) as exc:
        raise ValueError("LIVE_STRATEGY_CONFIG_INVALID") from exc


def evaluate_signal(
    candles: Sequence[Sequence[object]],
    config: LiveStrategyConfig,
    *,
    now: datetime,
    has_open_position: bool,
    position_stop_loss: Decimal | None = None,
    position_target: Decimal | None = None,
) -> StrategySignal:
    if not config.enabled:
        return StrategySignal("NO_TRADE", "STRATEGY_DISABLED")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("CURRENT_TIME_MUST_BE_TIMEZONE_AWARE")

    local_now = now.astimezone(IST)
    if local_now.weekday() >= 5:
        return StrategySignal("NO_TRADE", "MARKET_CLOSED_WEEKEND")
    if local_now.time() < time(9, 15):
        return StrategySignal("NO_TRADE", "MARKET_NOT_OPEN")

    interval = timedelta(minutes=INTERVAL_MINUTES[config.timeframe])
    completed: list[tuple[datetime, Decimal, Decimal, Decimal]] = []
    previous_timestamp: datetime | None = None
    volumes: list[Decimal] = []
    for row in candles:
        if len(row) != 6:
            raise ValueError("CANDLE_ROW_INVALID")
        timestamp = _parse_timestamp(row[0])
        high = _positive_decimal(row[2])
        low = _positive_decimal(row[3])
        close = _positive_decimal(row[4])
        open_price = _positive_decimal(row[1])
        if low > min(open_price, close) or high < max(open_price, close):
            raise ValueError("CANDLE_OHLC_INVALID")
        if previous_timestamp is not None and timestamp <= previous_timestamp:
            raise ValueError("CANDLE_ORDER_INVALID")
        previous_timestamp = timestamp
        if timestamp + interval <= local_now:
            completed.append((timestamp, high, low, close))
            volumes.append(Decimal(str(row[5])))

    if has_open_position and local_now.time() >= config.square_off_at:
        return StrategySignal("SELL", "INTRADAY_SQUARE_OFF")

    if has_open_position and completed:
        _, high, low, _ = completed[-1]
        if position_stop_loss is not None:
            stop_loss = _positive_decimal(position_stop_loss)
            if low <= stop_loss:
                return StrategySignal(
                    "SELL",
                    "STOP_LOSS_TRIGGERED",
                    reference_price=stop_loss,
                )
        if position_target is not None:
            target = _positive_decimal(position_target)
            if high >= target:
                return StrategySignal(
                    "SELL",
                    "TARGET_REACHED",
                    reference_price=target,
                )

    minimum_bars = max(config.ema_slow_period + 1, config.rsi_period + 1)
    if len(completed) < minimum_bars:
        return StrategySignal("NO_TRADE", "INSUFFICIENT_CLOSED_CANDLES")

    closes = [close for _, _, _, close in completed]
    fast_now = _ema(closes, config.ema_fast_period)
    slow_now = _ema(closes, config.ema_slow_period)
    fast_before = _ema(closes[:-1], config.ema_fast_period)
    slow_before = _ema(closes[:-1], config.ema_slow_period)
    rsi_now = _rsi(closes, config.rsi_period)

    if config.kind == "breakout":
        if has_open_position:
            return StrategySignal("HOLD", "POSITION_RULES_UNCHANGED")
        n = config.breakout_lookback
        if len(completed) <= n or local_now.time() >= config.no_new_entries_after:
            return StrategySignal("NO_TRADE", "ENTRY_RULES_NOT_MET")
        high = max(bar[1] for bar in completed[-n-1:-1])
        average = sum(volumes[-n-1:-1]) / n
        price = closes[-1]
        if price <= high or volumes[-1] <= config.volume_multiplier * average:
            return StrategySignal("NO_TRADE", "ENTRY_RULES_NOT_MET")
        stop = price * (1 - config.stop_loss_percent / 100)
        return StrategySignal("BUY", "VOLUME_BREAKOUT", reference_price=price, stop_loss=stop,
                              target=price + (price - stop) * config.target_r_multiple)

    if has_open_position:
        if (
            fast_now < slow_now
            or rsi_now <= config.exit_rsi_max
        ):
            return StrategySignal(
                "SELL",
                "EMA_OR_RSI_EXIT",
                reference_price=closes[-1],
            )
        return StrategySignal("HOLD", "POSITION_RULES_UNCHANGED")

    if local_now.time() >= config.no_new_entries_after:
        return StrategySignal("NO_TRADE", "ENTRY_CUTOFF_REACHED")
    if (
        fast_before <= slow_before
        and fast_now > slow_now
        and rsi_now >= config.entry_rsi_min
    ):
        reference_price = closes[-1]
        stop_loss = reference_price * (
            Decimal("1") - config.stop_loss_percent / Decimal("100")
        )
        target = reference_price + (
            reference_price - stop_loss
        ) * config.target_r_multiple
        return StrategySignal(
            "BUY",
            "EMA_BULLISH_CROSS_WITH_RSI_CONFIRMATION",
            reference_price=reference_price,
            stop_loss=stop_loss,
            target=target,
        )

    return StrategySignal("NO_TRADE", "ENTRY_RULES_NOT_MET")


def _parse_timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("CANDLE_TIMESTAMP_INVALID")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("CANDLE_TIMESTAMP_INVALID") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(tzinfo=IST)
    return parsed.astimezone(IST)


def _positive_decimal(value: object) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("CANDLE_PRICE_INVALID") from None
    if not parsed.is_finite() or parsed <= 0:
        raise ValueError("CANDLE_PRICE_INVALID")
    return parsed


def _ema(values: Sequence[Decimal], period: int) -> Decimal:
    alpha = Decimal("2") / Decimal(period + 1)
    result = values[0]
    for value in values[1:]:
        result = alpha * value + (Decimal("1") - alpha) * result
    return result


def _rsi(values: Sequence[Decimal], period: int) -> Decimal:
    changes = [
        values[index] - values[index - 1]
        for index in range(1, len(values))
    ]
    gains = [max(change, Decimal("0")) for change in changes]
    losses = [max(-change, Decimal("0")) for change in changes]
    average_gain = sum(gains[:period], Decimal("0")) / Decimal(period)
    average_loss = sum(losses[:period], Decimal("0")) / Decimal(period)

    for gain, loss in zip(gains[period:], losses[period:]):
        average_gain = (
            average_gain * Decimal(period - 1) + gain
        ) / Decimal(period)
        average_loss = (
            average_loss * Decimal(period - 1) + loss
        ) / Decimal(period)

    if average_loss == 0:
        return Decimal("100") if average_gain > 0 else Decimal("50")
    relative_strength = average_gain / average_loss
    return Decimal("100") - Decimal("100") / (
        Decimal("1") + relative_strength
    )
