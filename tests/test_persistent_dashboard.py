from datetime import datetime, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import backend.db.models
import backend.paper_trading.execution_ledger_models
import backend.paper_trading.persistence_models
import backend.trading_worker.instrument_binding_models
from backend.api.angelone_routes import _require_admin
from backend.db.base import Base
from backend.db.session import get_db
from backend.main import app
from backend.paper_trading.persistence_models import (
    PaperAccountRecord,
    PaperPositionRecord,
    PaperTradeRecord,
    PaperTradingLockRecord,
)


def test_dashboard_reads_persistent_paper_account_and_emergency_stop():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    test_session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )

    def override_get_db():
        with test_session_factory() as session:
            yield session

    with test_session_factory() as session:
        account = PaperAccountRecord(
            initial_capital=Decimal("5000"),
            cash=Decimal("4900"),
            emergency_stopped=False,
        )
        session.add(account)
        session.flush()
        session.add_all(
            [
                PaperTradingLockRecord(
                    account_id=account.id,
                    locked=False,
                    reason="TEST_READY",
                ),
                PaperPositionRecord(
                    account_id=account.id,
                    symbol="TEST",
                    quantity=10,
                    entry_price=Decimal("10"),
                    entry_cost=Decimal("1"),
                    entry_time=datetime.now(timezone.utc),
                ),
                PaperTradeRecord(
                    account_id=account.id,
                    symbol="TEST",
                    quantity=10,
                    entry_price=Decimal("10"),
                    exit_price=Decimal("12"),
                    entry_cost=Decimal("1"),
                    exit_cost=Decimal("1"),
                    gross_pnl=Decimal("20"),
                    net_pnl=Decimal("18"),
                    closed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()
        account_id = account.id

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[_require_admin] = lambda: None
    try:
        with TestClient(app) as client:
            account_response = client.get("/api/account")
            position_response = client.get("/api/positions")
            trade_response = client.get("/api/trades")

            assert account_response.status_code == 200
            assert account_response.json()["cash"] == "4900.0000"
            assert account_response.json()["position_book_value"] == "100.0000"
            assert account_response.json()["realized_pnl"] == "18.0000"
            assert account_response.json()["safety_locked"] is False
            assert position_response.json()[0]["symbol"] == "TEST"
            assert trade_response.json()[0]["net_pnl"] == "18.0000"

            stop_response = client.post("/api/emergency-stop")
            assert stop_response.status_code == 200

        with test_session_factory() as session:
            account = session.get(PaperAccountRecord, account_id)
            lock = session.query(PaperTradingLockRecord).filter_by(
                account_id=account_id
            ).one()
            assert account is not None and account.emergency_stopped
            assert lock.locked
            assert lock.reason == "EMERGENCY_STOP"
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(_require_admin, None)
        engine.dispose()
