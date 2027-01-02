from decimal import Decimal

from backend.core.config import Settings, get_settings
from backend.risk_management.models import RiskSettings


def configured_risk_settings(
    settings: Settings | None = None,
) -> RiskSettings:
    config = settings or get_settings()
    from backend.core.trading_settings import load_trading_settings

    phase4 = load_trading_settings()
    return RiskSettings(
        risk_per_trade_pct=Decimal(
            str(config.risk_per_trade_percent)
        ),
        max_daily_loss_pct=Decimal(
            str(config.max_daily_loss_percent)
        ),
        max_exposure_pct=Decimal(
            str(config.max_exposure_percent)
        ),
        max_open_positions=config.max_open_positions,
        max_trade_value=Decimal(str(config.initial_capital)),
        max_sector_exposure_pct=Decimal(
            str(phase4.risk.max_sector_exposure * 100)
        ),
        max_single_position_pct=Decimal(
            str(phase4.risk.max_single_position * 100)
        ),
        max_leverage=Decimal(str(phase4.risk.max_leverage)),
        max_orders_per_day=phase4.risk.max_orders_per_day,
        min_position_inr=Decimal(str(phase4.risk.min_position_inr)),
        daily_reduce_pct=Decimal(str(phase4.risk.daily_dd_reduce * 100)),
        daily_halt_pct=Decimal(str(phase4.risk.daily_dd_halt * 100)),
        weekly_reduce_pct=Decimal(str(phase4.risk.weekly_dd_reduce * 100)),
        weekly_halt_pct=Decimal(str(phase4.risk.weekly_dd_halt * 100)),
        peak_halt_pct=Decimal(str(phase4.risk.max_dd_from_peak * 100)),
        max_bid_ask_spread_pct=Decimal(
            str(phase4.risk.max_bid_ask_spread_pct * 100)
        ),
        duplicate_order_seconds=phase4.risk.duplicate_order_seconds,
        correlation_reduce=Decimal(str(phase4.risk.correlation_reduce)),
        correlation_reject=Decimal(str(phase4.risk.correlation_reject)),
        correlation_window_days=phase4.risk.correlation_window_days,
        sector_map=phase4.risk.sector_map,
        halt_lock_path=phase4.risk.halt_lock_path,
    )
