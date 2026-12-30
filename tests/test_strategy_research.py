import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api import research_routes
from backend.core.config import Settings, get_settings
from backend.db import models
from backend.db.base import Base
from backend.db.session import get_db
from backend.main import app
from backend.db.models import BacktestResult, StrategyExperiment, StrategyVersion
from backend.paper_trading import execution_ledger_models, persistence_models
from backend.trading_worker import instrument_binding_models


def make_market_data(count=420):
    timestamps = pd.date_range(
        start="2025-01-01",
        periods=count,
        freq="1h",
        tz="UTC",
    )
    close = 100 + np.sin(np.arange(count) / 8) * 5 + np.arange(count) * 0.01
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close - 0.1,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": np.full(count, 1000),
        }
    )


def test_research_ranks_on_train_and_tests_top_candidate_on_holdout(
    monkeypatch,
):
    class FakeUpstox:
        connected = True

        @staticmethod
        def get_historical_data(**_kwargs):
            return make_market_data()

    class FakeRegistry:
        @staticmethod
        def verify(_instrument):
            return None

    monkeypatch.setattr(research_routes, "upstox", FakeUpstox())
    monkeypatch.setattr(
        research_routes,
        "get_nse_instrument_registry",
        lambda: FakeRegistry(),
    )
    settings = Settings(
        _env_file=None,
        app_admin_token="research-test-token",
    )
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

    previous_override = app.dependency_overrides.get(get_settings)
    previous_db_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/research/strategies",
                headers={"Authorization": "Bearer research-test-token"},
                json={
                    "symbol": "TEST",
                    "instrument_key": "NSE_EQ|INE000000001",
                    "timeframe": "1h",
                    "start_date": "2025-01-01",
                    "end_date": "2025-02-01",
                    "candidate_count": 4,
                },
            )
        with test_session_factory() as session:
            versions = session.scalars(select(StrategyVersion)).all()
            experiments_count = session.scalar(
                select(func.count(StrategyExperiment.id))
            )
            backtests_count = session.scalar(
                select(func.count(BacktestResult.id))
            )
            authorization_flags = [
                version.parameters["execution_authorized"]
                for version in versions
            ]
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_settings, None)
        else:
            app.dependency_overrides[get_settings] = previous_override
        if previous_db_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous_db_override
        engine.dispose()

    assert response.status_code == 200
    result = response.json()
    assert result["research_run_id"]
    assert result["data_source"] == "UPSTOX_HISTORICAL"
    assert result["candles_count"] == 420
    assert result["training_range"]["candles"] == 294
    assert result["holdout_range"]["candles"] == 126
    assert result["selected_strategy"]["holdout_metrics"]["number_of_trades"] >= 0
    assert len(result["selected_strategy"]["holdout_equity_curve"]) > 0
    assert "no strategy is approved" in result["disclaimer"].lower()

    assert len(versions) == 4
    assert experiments_count == 5
    assert backtests_count == 5
    assert all(flag is False for flag in authorization_flags)


def test_research_requires_upstox_connection(monkeypatch):
    class DisconnectedUpstox:
        connected = False

    monkeypatch.setattr(research_routes, "upstox", DisconnectedUpstox())
    settings = Settings(
        _env_file=None,
        app_admin_token="research-test-token",
    )
    previous_override = app.dependency_overrides.get(get_settings)
    app.dependency_overrides[get_settings] = lambda: settings

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/research/strategies",
                headers={"Authorization": "Bearer research-test-token"},
                json={
                    "symbol": "TEST",
                    "instrument_key": "NSE_EQ|INE000000001",
                    "timeframe": "1h",
                    "start_date": "2025-01-01",
                    "end_date": "2025-02-01",
                    "candidate_count": 2,
                },
            )
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_settings, None)
        else:
            app.dependency_overrides[get_settings] = previous_override

    assert response.status_code == 409
    assert response.json()["detail"] == "UPSTOX_NOT_CONNECTED"


def test_research_optimizes_only_training_data_before_final_holdout(
    monkeypatch,
):
    observed = {}

    class FakeUpstox:
        connected = True

        @staticmethod
        def get_historical_data(**_kwargs):
            return make_market_data(600)

    class FakeRegistry:
        @staticmethod
        def verify(_instrument):
            return None

    class FakeOptimizer:
        def __init__(self, **_kwargs):
            pass

        def optimize(self, strategy, market_data, trials):
            observed["optimization_candles"] = len(market_data)
            observed["trials"] = trials
            return {
                "best_parameters": {
                    "stop_loss_percent": 1.5,
                    "take_profit_percent": 2.0,
                },
                "validation_score": 1.5,
                "validation_eligible": True,
                "validation_reason": "ELIGIBLE",
                "validation_metrics": {
                    "net_profit": 10.0,
                    "total_return": 0.002,
                    "win_rate": 0.5,
                    "profit_factor": 1.2,
                    "max_drawdown": 0.05,
                    "sharpe_ratio_unannualized": 0.6,
                    "average_profit": 5.0,
                    "average_loss": -3.0,
                    "number_of_trades": 10,
                    "expectancy": 1.0,
                    "total_trading_costs": 2.0,
                },
            }

    monkeypatch.setattr(research_routes, "upstox", FakeUpstox())
    monkeypatch.setattr(
        research_routes,
        "get_nse_instrument_registry",
        lambda: FakeRegistry(),
    )
    monkeypatch.setattr(
        research_routes,
        "StrategyOptimizer",
        FakeOptimizer,
    )
    monkeypatch.setattr(
        research_routes,
        "evaluate_strategy",
        lambda _metrics: (2.0, True, "ELIGIBLE"),
    )

    settings = Settings(
        _env_file=None,
        app_admin_token="research-test-token",
    )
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

    previous_settings = app.dependency_overrides.get(get_settings)
    previous_db = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/research/strategies",
                headers={"Authorization": "Bearer research-test-token"},
                json={
                    "symbol": "TEST",
                    "instrument_key": "NSE_EQ|INE000000001",
                    "timeframe": "1h",
                    "start_date": "2025-01-01",
                    "end_date": "2025-02-01",
                    "candidate_count": 4,
                    "optimization_trials": 3,
                },
            )
    finally:
        if previous_settings is None:
            app.dependency_overrides.pop(get_settings, None)
        else:
            app.dependency_overrides[get_settings] = previous_settings
        if previous_db is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous_db
        engine.dispose()

    assert response.status_code == 200
    assert observed == {"optimization_candles": 420, "trials": 3}
    result = response.json()
    assert result["holdout_range"]["candles"] == 180
    assert result["selected_strategy"]["optimization"]["attempted"]
    assert result["selected_strategy"]["holdout_eligible"]
