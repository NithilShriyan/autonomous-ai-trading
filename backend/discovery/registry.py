from dataclasses import dataclass

from backend.strategies.rules import ComparisonOperator


@dataclass(frozen=True)
class IndicatorRuleTemplate:
    """An approved indicator condition template."""

    name: str
    left: str
    operator: ComparisonOperator
    right: str | float


ENTRY_TEMPLATES = [
    IndicatorRuleTemplate(
        "ema_bullish_cross",
        "ema_9",
        ComparisonOperator.CROSS_ABOVE,
        "ema_21",
    ),
    IndicatorRuleTemplate(
        "rsi_momentum",
        "rsi_14",
        ComparisonOperator.GREATER_THAN,
        55.0,
    ),
    IndicatorRuleTemplate(
        "macd_bullish_cross",
        "macd",
        ComparisonOperator.CROSS_ABOVE,
        "macd_signal",
    ),
    IndicatorRuleTemplate(
        "price_above_vwap",
        "close",
        ComparisonOperator.GREATER_THAN,
        "vwap",
    ),
    IndicatorRuleTemplate(
        "strong_trend",
        "adx",
        ComparisonOperator.GREATER_THAN,
        25.0,
    ),
    IndicatorRuleTemplate(
        "supertrend_bullish",
        "supertrend_direction",
        ComparisonOperator.EQUAL,
        1.0,
    ),
    IndicatorRuleTemplate(
        "bollinger_reversion",
        "close",
        ComparisonOperator.LESS_THAN,
        "bb_lower",
    ),
    IndicatorRuleTemplate(
        "atr_volatility_filter",
        "atr_14",
        ComparisonOperator.GREATER_THAN,
        1.5,
    ),
]


EXIT_TEMPLATES = [
    IndicatorRuleTemplate(
        "ema_bearish_cross",
        "ema_9",
        ComparisonOperator.CROSS_BELOW,
        "ema_21",
    ),
    IndicatorRuleTemplate(
        "macd_bearish_cross",
        "macd",
        ComparisonOperator.CROSS_BELOW,
        "macd_signal",
    ),
    IndicatorRuleTemplate(
        "price_below_vwap",
        "close",
        ComparisonOperator.LESS_THAN,
        "vwap",
    ),
    IndicatorRuleTemplate(
        "supertrend_bearish",
        "supertrend_direction",
        ComparisonOperator.EQUAL,
        -1.0,
    ),
    IndicatorRuleTemplate(
        "rsi_overbought",
        "rsi_14",
        ComparisonOperator.GREATER_THAN,
        70.0,
    ),
]