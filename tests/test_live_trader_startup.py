import sys
from types import SimpleNamespace

from backend.live_trading import __main__ as live_worker


def test_disabled_worker_exits_before_strategy_or_broker_access(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(sys, "argv", ["live-worker"])
    monkeypatch.setattr(
        live_worker,
        "get_settings",
        lambda: SimpleNamespace(
            trading_mode="DISABLED",
            live_trading_enabled=False,
        ),
    )
    monkeypatch.setattr(
        live_worker,
        "LiveRunnerConfig",
        lambda: SimpleNamespace(state_dir=str(tmp_path)),
    )
    monkeypatch.setattr(live_worker, "start_alerts", lambda _settings: None)

    class Client:
        def __init__(self, _settings):
            self.login_attempted = False

        def login_from_settings(self):
            self.login_attempted = True

    client = Client(None)
    monkeypatch.setattr(live_worker, "AngelOneClient", lambda _settings: client)
    monkeypatch.setattr(
        live_worker,
        "AngelOneLiveBroker",
        lambda *_args, **_kwargs: object(),
    )

    def fail_strategy_load():
        raise AssertionError("strategy was loaded")

    monkeypatch.setattr(live_worker.core, "load_active", fail_strategy_load)

    live_worker.main()

    assert client.login_attempted is False
