import json
import logging
from datetime import datetime, timezone


class TradingAuditLogger:
    """
    Record structured paper-trading events.

    Never log access tokens or credentials.
    """

    def __init__(self):
        self.logger = logging.getLogger(
            "autonomous_paper_trading"
        )

    def record(
        self,
        event_type: str,
        account_id: int,
        reason: str,
        strategy_id: int | None = None,
        order_id: str | None = None,
    ) -> None:

        event = {
            "timestamp": datetime.now(
                timezone.utc
            ).isoformat(),
            "event_type": event_type,
            "account_id": account_id,
            "strategy_id": strategy_id,
            "order_id": order_id,
            "reason": reason,
            "trading_mode": "PAPER",
        }

        self.logger.info(
            json.dumps(event)
        )