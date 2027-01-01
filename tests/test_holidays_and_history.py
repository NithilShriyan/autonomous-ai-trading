from datetime import datetime
from unittest.mock import MagicMock

import pytest

from backend.auto import core
from backend.live_trading.config import LiveRunnerConfig
from backend.live_trading.engine import AngelOneLiveEngine
from backend.trading_worker.live_strategy import IST


@pytest.mark.parametrize("holidays,entries", [("2027-01-26", 0), ("", 1)])
def test_no_new_entries_on_holiday(tmp_path, holidays, entries):
    engine = MagicMock()
    engine.runner = LiveRunnerConfig(holidays=holidays)
    engine.directory = tmp_path
    engine.state = {"pending": None, "position": None, "halted": None, "trades": 0}
    AngelOneLiveEngine.tick(engine, datetime(2027, 1, 26, 10, 0, tzinfo=IST))
    assert engine.consider_entries.call_count == entries


def test_bad_holiday_date_is_rejected():
    with pytest.raises(ValueError):
        LiveRunnerConfig(holidays="26-01-2027")


def test_history_profit_factor_and_expectancy(monkeypatch):
    database = MagicMock()
    database.return_value.__enter__.return_value.scalars.return_value = [
        MagicMock(data={"pnl": 30}), MagicMock(data={"pnl": -10})]
    monkeypatch.setattr(core, "SessionLocal", database)
    monkeypatch.setattr(core.Base.metadata, "create_all", lambda *a, **k: None)
    monkeypatch.setattr(core, "list_all", lambda: [])
    summary = core.history()["summary"]
    assert (summary["profit_factor"], summary["expectancy"]) == (3.0, 10.0)
