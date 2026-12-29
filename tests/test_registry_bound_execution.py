from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db import models

from backend.trading_worker import instrument_binding_models

from backend.paper_trading.market_data_validator import (
    MarketPriceSnapshot,
)

from backend.trading_worker.registry_bound_execution import (
    RegistryBoundExecution,
)

from backend.trading_worker.nse_instrument_registry import (
    NSEInstrumentRegistry,
)


class FakeBoundExecution:
    def run_once(self, **kwargs):
        raise AssertionError(
            "Execution must not occur without a verified binding."
        )


def test_missing_binding_blocks_execution():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:"
    )

    Base.metadata.create_all(engine)

    try:
        registry = NSEInstrumentRegistry(
            record_provider=lambda key: None
        )

        execution = RegistryBoundExecution(
            bound_execution=FakeBoundExecution(),
            registry=registry,
            session_factory=lambda: Session(engine),
        )

        result = execution.run_once(
            account_id=1,
            strategy_id=999,
            strategy_version=1,
            symbol="TEST",
            market_snapshot=MarketPriceSnapshot(
                symbol="TEST",
                price=Decimal("200"),
                timestamp=datetime.now(timezone.utc),
            ),
            stop_loss=Decimal("195"),
        )

        assert not result.executed
        assert result.order_id is None

    finally:
        engine.dispose()