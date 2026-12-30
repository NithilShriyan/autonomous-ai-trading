from decimal import Decimal

from backend.core.config import Settings, get_settings
from backend.risk_management.models import RiskSettings


def configured_risk_settings(
    settings: Settings | None = None,
) -> RiskSettings:
    config = settings or get_settings()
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
    )
