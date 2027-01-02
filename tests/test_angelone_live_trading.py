import json
import struct
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import websocket

from backend.brokers.angelone import AngelOneClient, AngelOneError
from backend.core.config import Settings
from backend.live_trading.broker import (
    AngelOneLiveBroker,
    NSEEquityInstrument,
)
from backend.live_trading.config import LiveRunnerConfig
from backend.live_trading.engine import (
    AngelOneLiveEngine,
    IST,
    validate_live_configuration,
)
from backend.live_trading.__main__ import is_market_session
from backend.live_trading.market_feed import (
    AngelOneMarketFeed,
    MarketTick,
)
from backend.live_trading import market_feed as market_feed_module
from backend.trading_worker.live_strategy import LiveStrategyConfig


def live_settings(**updates):
    values = {
        "broker": "angelone",
        "trading_mode": "AUTO",
        "live_trading_enabled": True,
        "angelone_live_enabled": True,
        "angelone_order_tag_schema_confirmed": True,
        "angelone_stop_order_schema_confirmed": True,
        "initial_capital": 5000,
        "max_live_order_value": 5000,
        "risk_per_trade_percent": 0.5,
        "max_daily_loss_percent": 2,
        "max_open_positions": 1,
    }
    values.update(updates)
    return Settings(_env_file=None, **values)


def live_strategy(**updates):
    values = {
        "name": "approved test rule",
        "enabled": True,
        "dry_run": False,
        "symbols": ["SBIN-EQ"],
    }
    values.update(updates)
    return LiveStrategyConfig(**values)


def live_runner(tmp_path, **updates):
    values = {
        "state_dir": str(tmp_path),
        "estimated_round_trip_cost": Decimal("10"),
    }
    values.update(updates)
    runner = LiveRunnerConfig(_env_file=None, **values)
    authorization_path = tmp_path / "auto_authorization.json"
    authorization_path.write_text(
        json.dumps(
            {
                "mode": "AUTO",
                "expires_at": (
                    datetime.now(timezone.utc) + timedelta(minutes=10)
                ).isoformat(),
            }
        ),
        encoding="utf-8",
    )
    return runner


def test_live_execution_requires_explicit_global_and_broker_gates(tmp_path):
    settings = live_settings(angelone_stop_order_schema_confirmed=False)

    with pytest.raises(
        AngelOneError,
        match="ANGELONE_STOP_ORDER_SCHEMA_NOT_CONFIRMED",
    ):
        validate_live_configuration(
            settings,
            live_runner(tmp_path),
            live_strategy(),
        )

    settings = live_settings(
        trading_mode="DISABLED",
        live_trading_enabled=False,
        angelone_live_enabled=False,
    )
    with pytest.raises(
        AngelOneError,
        match="ANGELONE_LIVE_MODE_NOT_EXPLICITLY_ENABLED",
    ):
        validate_live_configuration(
            settings,
            live_runner(tmp_path),
            live_strategy(),
        )

    validate_live_configuration(
        live_settings(),
        live_runner(tmp_path),
        live_strategy(),
    )


def test_disabled_or_dry_run_strategy_cannot_arm_live_execution(tmp_path):
    with pytest.raises(
        AngelOneError,
        match="ANGELONE_LIVE_STRATEGY_NOT_ARMED",
    ):
        validate_live_configuration(
            live_settings(),
            live_runner(tmp_path),
            live_strategy(dry_run=True),
        )


def test_auto_requires_recorded_nonexpired_authorization(tmp_path):
    settings = live_settings()
    runner = live_runner(tmp_path)
    (tmp_path / "auto_authorization.json").unlink()

    with pytest.raises(
        AngelOneError,
        match="ANGELONE_AUTO_AUTHORIZATION_REQUIRED",
    ):
        validate_live_configuration(settings, runner, live_strategy())


def test_trading_mode_defaults_to_disabled():
    assert Settings(_env_file=None).trading_mode == "DISABLED"


def test_snap_quote_parser_uses_exchange_timestamp_and_paise_scaling():
    exchange_time = datetime.now(timezone.utc).replace(microsecond=0)
    packet = bytearray(51)
    packet[0] = 3
    packet[1] = 1
    packet[2:27] = b"3045" + b"\0" * 21
    packet[35:43] = struct.pack(
        "<q",
        int(exchange_time.timestamp() * 1000),
    )
    packet[43:51] = struct.pack("<q", 12345)

    tick = AngelOneMarketFeed.parse_snap_quote(
        bytes(packet),
        exchange_time,
    )

    assert tick.token == "3045"
    assert tick.price == Decimal("123.45")
    assert tick.exchange_time == exchange_time


def test_snap_quote_parser_rejects_malformed_packets():
    with pytest.raises(ValueError, match="ANGELONE_FEED_PACKET_INVALID"):
        AngelOneMarketFeed.parse_snap_quote(
            b"short",
            datetime.now(timezone.utc),
        )


def test_market_feed_reconnects_and_resubscribes_after_socket_failure(
    monkeypatch,
):
    exchange_time = datetime.now(timezone.utc).replace(microsecond=0)
    packet = bytearray(51)
    packet[0] = 3
    packet[2:27] = b"3045" + b"\0" * 21
    packet[35:43] = struct.pack(
        "<q",
        int(exchange_time.timestamp() * 1000),
    )
    packet[43:51] = struct.pack("<q", 10000)
    attempts = []

    class FakeClient:
        def websocket_credentials(self):
            return ("access", "key", "client", "feed")

    class FakeSocket:
        def __init__(self, _url, **callbacks):
            self.callbacks = callbacks
            self.closed = threading.Event()
            attempts.append(self)

        def send(self, _message):
            self.callbacks["on_data"](
                self,
                bytes(packet),
                websocket.ABNF.OPCODE_BINARY,
                False,
            )

        def close(self):
            self.closed.set()

        def run_forever(self, **_kwargs):
            if len(attempts) == 1:
                self.callbacks["on_error"](self, OSError("disconnected"))
                return
            self.callbacks["on_open"](self)
            self.closed.wait(2)

    monkeypatch.setattr(
        market_feed_module.websocket,
        "WebSocketApp",
        FakeSocket,
    )
    feed = AngelOneMarketFeed(
        FakeClient(),
        ["3045"],
        reconnect_delay_seconds=0.01,
        max_reconnect_delay_seconds=0.02,
    )

    feed.start(timeout_seconds=1)
    try:
        assert len(attempts) >= 2
        assert feed.quote("3045").price == Decimal("100")
        assert attempts[1].callbacks["on_open"] is not None
    finally:
        feed.stop()


def test_instrument_resolution_uses_only_exact_nse_equity_records(tmp_path):
    cache = tmp_path / "nse-instruments-2026-12-31.json"
    cache.write_text(
        json.dumps(
            [
                {
                    "symbol": "SBIN-EQ",
                    "token": "3045",
                    "tick_size": "5",
                    "lotsize": "1",
                    "instrumenttype": "",
                    "exch_seg": "NSE",
                },
                {
                    "symbol": "SBIN-EQ",
                    "token": "999",
                    "tick_size": "5",
                    "lotsize": "1",
                    "instrumenttype": "EQ",
                    "exch_seg": "BSE",
                },
            ]
        ),
        encoding="utf-8",
    )
    broker = AngelOneLiveBroker(
        AngelOneClient(live_settings(angelone_api_key="test")),
        live_settings(angelone_api_key="test"),
    )

    instruments = broker.resolve_instruments(
        ["SBIN-EQ"],
        tmp_path,
        "2026-12-31",
    )

    assert instruments["SBIN-EQ"] == NSEEquityInstrument(
        symbol="SBIN-EQ",
        token="3045",
        tick_size=Decimal("0.05"),
    )


def test_order_submission_uses_limit_order_and_enforces_notional(monkeypatch):
    settings = live_settings(angelone_api_key="test")
    client = AngelOneClient(settings)
    calls = []

    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {"status": True, "data": {"orderid": "broker-123"}}

    monkeypatch.setattr(client, "_request_json", request)
    broker = AngelOneLiveBroker(
        client,
        settings,
        authorization_check=lambda: True,
    )
    instrument = NSEEquityInstrument(
        symbol="SBIN-EQ",
        token="3045",
        tick_size=Decimal("0.05"),
    )

    order_id = broker.place_limit(
        instrument=instrument,
        side="BUY",
        quantity=10,
        price=Decimal("100"),
        order_tag="AT1234567890abcdef",
    )

    assert order_id == "broker-123"
    assert calls[0][0] == "POST"
    assert calls[0][2]["json_body"]["ordertype"] == "LIMIT"
    assert calls[0][2]["json_body"]["producttype"] == "INTRADAY"
    assert calls[0][2]["json_body"]["duration"] == "DAY"

    with pytest.raises(AngelOneError, match="ANGELONE_ORDER_REQUEST_INVALID"):
        broker.place_limit(
            instrument=instrument,
            side="BUY",
            quantity=51,
            price=Decimal("100"),
            order_tag="AT1234567890fedcba",
        )


def test_broker_adapter_cannot_submit_when_live_mode_is_off(monkeypatch):
    settings = Settings(_env_file=None, angelone_api_key="test")
    client = AngelOneClient(settings)
    monkeypatch.setattr(
        client,
        "_request_json",
        lambda *_args, **_kwargs: pytest.fail("order API must not be called"),
    )
    broker = AngelOneLiveBroker(
        client,
        settings,
        authorization_check=lambda: True,
    )

    with pytest.raises(
        AngelOneError,
        match="LIVE_ORDER_SUBMISSION_DISABLED",
    ):
        broker.place_limit(
            instrument=NSEEquityInstrument(
                symbol="SBIN-EQ",
                token="3045",
                tick_size=Decimal("0.05"),
            ),
            side="BUY",
            quantity=1,
            price=Decimal("100"),
            order_tag="AT1234567890fedcba",
        )


def test_ambiguous_order_response_is_not_reported_as_success(monkeypatch):
    settings = live_settings(angelone_api_key="test")
    client = AngelOneClient(settings)
    monkeypatch.setattr(
        client,
        "_request_json",
        lambda *_args, **_kwargs: {"status": True, "data": {}},
    )
    broker = AngelOneLiveBroker(
        client,
        settings,
        authorization_check=lambda: True,
    )

    with pytest.raises(
        AngelOneError,
        match="ANGELONE_ORDER_OUTCOME_UNKNOWN",
    ):
        broker.place_limit(
            instrument=NSEEquityInstrument(
                symbol="SBIN-EQ",
                token="3045",
                tick_size=Decimal("0.05"),
            ),
            side="BUY",
            quantity=1,
            price=Decimal("100"),
            order_tag="AT1234567890fedcba",
        )


def test_stale_market_feed_tick_is_rejected():
    now = datetime.now(timezone.utc)
    feed = AngelOneMarketFeed(
        AngelOneClient(Settings(_env_file=None)),
        ["3045"],
        clock=lambda: now,
    )
    feed._ticks["3045"] = MarketTick(
        token="3045",
        price=Decimal("100"),
        exchange_time=now - timedelta(seconds=6),
        received_at=now,
    )
    feed._closed = threading.Event()

    with pytest.raises(AngelOneError, match="ANGELONE_FEED_QUOTE_STALE"):
        feed.quote("3045", max_age_seconds=5)


def test_day_rollover_preserves_position_and_halts(tmp_path):
    settings = live_settings()
    runner = live_runner(tmp_path)
    strategy = live_strategy()
    client = AngelOneClient(settings)
    broker = AngelOneLiveBroker(client, settings)
    engine = AngelOneLiveEngine(
        broker,
        AngelOneMarketFeed.__new__(AngelOneMarketFeed),
        settings,
        runner,
        strategy,
        sleep=lambda _seconds: None,
        now=lambda: datetime(2026, 12, 31, 10, 0, tzinfo=IST),
    )
    engine.state["date"] = "2026-12-30"
    engine.state["position"] = {
        "symbol": "SBIN-EQ",
        "token": "3045",
        "quantity": 1,
        "entry_price": "100",
        "stop_price": "99",
        "target_price": "102",
        "stop_order_id": "stop-1",
    }

    engine.start_new_day("2026-12-31")

    assert engine.state["position"]["stop_order_id"] == "stop-1"
    assert engine.state["halted"] == "OVERNIGHT_STATE_REQUIRES_BROKER_RECONCILIATION"


def test_new_day_clears_only_reviewed_transient_halts(tmp_path):
    now = datetime(2026, 12, 31, 10, 0, tzinfo=IST)
    engine, _ = engine_with_open_position(tmp_path, now=now)
    engine.state["position"] = None
    engine.state["date"] = "2026-12-30"
    engine.state["halted"] = "BROKER_ORDER_NOT_FILLED"

    engine.start_new_day("2026-12-31")

    assert engine.state["halted"] is None

    engine.state["date"] = "2026-12-30"
    engine.state["halted"] = "BROKER_POSITION_MISMATCH"
    engine.start_new_day("2026-12-31")

    assert engine.state["halted"] == "BROKER_POSITION_MISMATCH"


def test_resume_clears_halt_only_after_audited_reconciliation(tmp_path):
    now = datetime(2026, 12, 31, 10, 0, tzinfo=IST)
    engine, _broker = engine_with_open_position(tmp_path, now=now)
    engine.state["halted"] = "BROKER_ORDER_NOT_FILLED"
    engine.save()

    assert engine.resume_after_reconciliation()

    assert engine.state["halted"] is None
    actions = [
        json.loads(line)["action"]
        for line in (tmp_path / "audit.jsonl").read_text().splitlines()
    ]
    assert actions == [
        "reconcile_and_resume_started",
        "reconcile_and_resume_completed",
    ]


def test_resume_keeps_halt_when_audit_cannot_be_written(
    monkeypatch,
    tmp_path,
):
    now = datetime(2026, 12, 31, 10, 0, tzinfo=IST)
    engine, _broker = engine_with_open_position(tmp_path, now=now)
    engine.state["halted"] = "BROKER_ORDER_NOT_FILLED"
    engine.save()

    def fail_audit(_event):
        raise OSError("audit unavailable")

    monkeypatch.setattr(engine, "_append_audit", fail_audit)

    assert not engine.resume_after_reconciliation()
    assert engine.state["halted"] == "AUDIT_WRITE_FAILED"


def test_configured_exchange_holiday_is_not_a_market_session():
    holiday = datetime(2027, 1, 1, 10, 0, tzinfo=IST)

    assert not is_market_session(holiday, {holiday.date()})


def test_engine_reloads_state_written_by_another_worker(tmp_path):
    engine = AngelOneLiveEngine(
        AngelOneLiveBroker(
            AngelOneClient(live_settings(angelone_api_key="test")),
            live_settings(angelone_api_key="test"),
        ),
        AngelOneMarketFeed.__new__(AngelOneMarketFeed),
        live_settings(),
        live_runner(tmp_path),
        live_strategy(),
        sleep=lambda _seconds: None,
        now=lambda: datetime(2026, 12, 31, 10, 0, tzinfo=IST),
    )
    engine.state["trades"] = 2
    engine.save()
    engine.state["trades"] = 0

    engine.reload_state()

    assert engine.state["trades"] == 2


class FakeOrderBroker:
    def __init__(self):
        self.orders = []
        self.positions = []
        self.client = FakeQuoteClient()
        self.stop_order_count = 0
        self.fail_positions = False

    def place_limit(self, *, instrument, side, quantity, price, order_tag):
        if side == "SELL" and self.client.fail_exit:
            raise AngelOneError("ANGELONE_ORDER_REJECTED")
        order = {
            "orderid": "order-1",
            "ordertag": order_tag,
            "status": "complete",
            "filledshares": str(quantity),
            "averageprice": str(price),
        }
        self.orders.append(order)
        if side == "BUY":
            self.positions = [
                {
                    "producttype": "INTRADAY",
                    "netqty": str(quantity),
                    "symboltoken": instrument.token,
                    "tradingsymbol": instrument.symbol,
                }
            ]
        else:
            self.positions = [
                row
                for row in self.positions
                if row["symboltoken"] != instrument.token
            ]
        return "order-1"

    def place_stop_limit(self, **_kwargs):
        existing_ids = {order.get("orderid") for order in self.orders}
        while True:
            self.stop_order_count += 1
            order_id = f"stop-{self.stop_order_count}"
            if order_id not in existing_ids:
                break
        order = {
            "orderid": order_id,
            "status": "trigger pending",
            "filledshares": "0",
        }
        self.orders.append(order)
        return order_id

    def get_order_book(self):
        return self.orders

    def get_positions(self):
        if self.fail_positions:
            raise AngelOneError("ANGELONE_POSITIONS_UNAVAILABLE")
        return self.positions

    def cancel_order(self, *_args):
        order_id = _args[0]
        for order in self.orders:
            if order["orderid"] == order_id:
                order["status"] = "cancelled"


class FakeQuoteClient:
    def __init__(self, fail_exit=False, fail_ltp=False):
        self.fail_exit = fail_exit
        self.fail_ltp = fail_ltp

    def get_ltp(self, **_kwargs):
        if self.fail_ltp:
            raise AngelOneError("ANGELONE_QUOTE_UNAVAILABLE")
        return {"ltp": "101"}


class DisconnectedFeed:
    def quote(self, *_args, **_kwargs):
        raise AngelOneError("ANGELONE_FEED_DISCONNECTED")


class LiveQuoteFeed:
    def quote(self, *_args, **_kwargs):
        return MarketTick(
            token="3045",
            price=Decimal("100"),
            exchange_time=datetime(2027, 1, 2, 10, 0, tzinfo=timezone.utc),
            received_at=datetime(2027, 1, 2, 10, 0, tzinfo=timezone.utc),
        )


def position_row(quantity=1):
    return {
        "producttype": "INTRADAY",
        "netqty": str(quantity),
        "symboltoken": "3045",
        "tradingsymbol": "SBIN-EQ",
    }


def engine_with_open_position(tmp_path, *, now, broker=None, feed=None):
    broker = broker or FakeOrderBroker()
    broker.positions = [position_row()]
    broker.orders = [
        {
            "orderid": "stop-1",
            "status": "trigger pending",
            "filledshares": "0",
        }
    ]
    engine = AngelOneLiveEngine(
        broker,
        feed or DisconnectedFeed(),
        live_settings(),
        live_runner(tmp_path),
        live_strategy(),
        sleep=lambda _seconds: None,
        now=lambda: now,
    )
    engine.instruments["SBIN-EQ"] = NSEEquityInstrument(
        "SBIN-EQ",
        "3045",
        Decimal("0.05"),
    )
    engine.state["date"] = now.date().isoformat()
    engine.state["position"] = {
        "symbol": "SBIN-EQ",
        "token": "3045",
        "quantity": 1,
        "entry_price": "100",
        "stop_price": "99",
        "stop_limit_price": "98.5",
        "target_price": "102",
        "stop_order_id": "stop-1",
    }
    return engine, broker


def test_close_all_cancels_orders_and_submits_sell(tmp_path):
    now = datetime(2027, 1, 2, 10, 0, tzinfo=IST)
    engine, broker = engine_with_open_position(
        tmp_path,
        now=now,
        feed=LiveQuoteFeed(),
    )

    engine.close_all_positions("MAX_DRAWDOWN_FROM_PEAK")

    assert engine.state["halted"] == "MAX_DRAWDOWN_FROM_PEAK"
    assert not broker.positions
    assert any(
        order.get("side") == "SELL"
        or (order.get("status") == "complete" and order.get("averageprice"))
        for order in broker.orders
    )


def test_peak_lock_requires_owner_confirmation(tmp_path):
    now = datetime(2027, 1, 2, 10, 0, tzinfo=IST)
    engine, _ = engine_with_open_position(
        tmp_path,
        now=now,
        feed=LiveQuoteFeed(),
    )
    engine.circuit_breaker.lock_path.write_text(
        "MAX_DRAWDOWN_FROM_PEAK",
        encoding="utf-8",
    )

    with pytest.raises(PermissionError):
        engine.clear_peak_lock("wrong")

    assert engine.clear_peak_lock("CONFIRM_CLEAR_PEAK_LOCK")
    assert not engine.circuit_breaker.lock_path.exists()


def test_portfolio_peak_breaker_persists_and_close_all(tmp_path):
    now = datetime(2027, 1, 2, 10, 0, tzinfo=IST)
    engine, broker = engine_with_open_position(
        tmp_path,
        now=now,
        feed=LiveQuoteFeed(),
    )
    engine.state["daily_start"] = "10000"
    engine.state["weekly_start"] = "10000"
    engine.state["peak_equity"] = "10000"
    engine.state["current_equity"] = "8900"

    triggers = engine._check_portfolio_breakers(now)

    assert "MAX_DRAWDOWN_FROM_PEAK" in triggers
    assert engine.state["breaker_status"] == "PEAK_HALT"
    assert engine.state["halted"] == "MAX_DRAWDOWN_FROM_PEAK"
    assert engine.circuit_breaker.lock_path.exists()


def test_emergency_stop_exits_when_websocket_feed_is_disconnected(tmp_path):
    now = datetime(2026, 12, 31, 15, 5, tzinfo=IST)
    engine, broker = engine_with_open_position(tmp_path, now=now)
    (tmp_path / "STOP").touch()

    engine.tick(now)

    assert engine.state["position"] is None
    assert any(order.get("ordertag") for order in broker.orders)


def test_exit_price_unavailable_does_not_cancel_protective_stop(tmp_path):
    now = datetime(2026, 12, 31, 15, 5, tzinfo=IST)
    broker = FakeOrderBroker()
    broker.client.fail_ltp = True
    engine, broker = engine_with_open_position(
        tmp_path,
        now=now,
        broker=broker,
    )

    engine.close_position(engine.instruments["SBIN-EQ"], "TEST_EXIT")

    assert broker.orders[0]["status"] == "trigger pending"
    assert engine.state["position"]["stop_order_id"] == "stop-1"
    assert engine.state["pending"] is None


def test_rejected_exit_restores_broker_protective_stop(tmp_path):
    now = datetime(2026, 12, 31, 15, 5, tzinfo=IST)
    broker = FakeOrderBroker()
    broker.client.fail_exit = True
    engine, broker = engine_with_open_position(
        tmp_path,
        now=now,
        broker=broker,
    )

    engine.close_position(engine.instruments["SBIN-EQ"], "TEST_EXIT")

    assert engine.state["position"]["stop_order_id"] == "stop-2"
    assert broker.orders[-1]["orderid"] == "stop-2"
    assert broker.orders[-1]["status"] == "trigger pending"


def test_position_read_failure_after_stop_cancel_reprotects_position(
    tmp_path,
):
    now = datetime(2026, 12, 31, 15, 5, tzinfo=IST)
    broker = FakeOrderBroker()
    broker.fail_positions = True
    engine, broker = engine_with_open_position(
        tmp_path,
        now=now,
        broker=broker,
    )

    engine.close_position(engine.instruments["SBIN-EQ"], "TEST_EXIT")

    assert engine.state["position"]["stop_order_id"] == "stop-2"
    assert broker.orders[-1]["orderid"] == "stop-2"


def test_live_buy_persists_fill_before_separate_stop_order(tmp_path):
    settings = live_settings()
    runner = live_runner(tmp_path)
    strategy = live_strategy()
    broker = FakeOrderBroker()
    engine = AngelOneLiveEngine(
        broker,
        AngelOneMarketFeed.__new__(AngelOneMarketFeed),
        settings,
        runner,
        strategy,
        sleep=lambda _seconds: None,
        now=lambda: datetime(2026, 12, 31, 10, 0, tzinfo=IST),
    )
    engine.instruments["SBIN-EQ"] = NSEEquityInstrument(
        symbol="SBIN-EQ",
        token="3045",
        tick_size=Decimal("0.05"),
    )

    engine._submit(
        kind="BUY",
        instrument=engine.instruments["SBIN-EQ"],
        quantity=1,
        price=Decimal("100"),
        variety="NORMAL",
        trigger=None,
    )

    assert engine.state["position"]["quantity"] == 1
    assert engine.state["pending"] is None
    assert engine.state_path.exists()
    saved = json.loads(engine.state_path.read_text(encoding="utf-8"))
    assert saved["position"]["entry_price"] == "100"


def test_startup_recovers_filled_buy_and_places_missing_protective_stop(tmp_path):
    broker = FakeOrderBroker()
    broker.orders = [
        {
            "orderid": "order-1",
            "ordertag": "AT1234567890abcdef",
            "status": "complete",
            "filledshares": "1",
            "averageprice": "100",
        }
    ]
    broker.positions = [
        {
            "producttype": "INTRADAY",
            "netqty": "1",
            "symboltoken": "3045",
            "tradingsymbol": "SBIN-EQ",
        }
    ]
    engine = AngelOneLiveEngine(
        broker,
        AngelOneMarketFeed.__new__(AngelOneMarketFeed),
        live_settings(),
        live_runner(tmp_path),
        live_strategy(),
        sleep=lambda _seconds: None,
        now=lambda: datetime(2026, 12, 31, 10, 0, tzinfo=IST),
    )
    engine.instruments["SBIN-EQ"] = NSEEquityInstrument(
        symbol="SBIN-EQ",
        token="3045",
        tick_size=Decimal("0.05"),
    )
    engine.state["pending"] = {
        "kind": "BUY",
        "symbol": "SBIN-EQ",
        "token": "3045",
        "quantity": 1,
        "price": "100",
        "tag": "AT1234567890abcdef",
        "order_id": None,
        "variety": "NORMAL",
        "trigger": None,
    }
    engine.save()

    assert engine.reconcile()

    assert engine.state["pending"] is None
    assert engine.state["position"]["quantity"] == 1
    assert engine.state["position"]["stop_order_id"] == "stop-1"
    assert engine.state["trades"] == 1


def test_startup_accounts_for_completed_partial_stop_before_reprotecting(
    tmp_path,
):
    broker = FakeOrderBroker()
    broker.orders = [
        {
            "orderid": "stop-old",
            "status": "complete",
            "filledshares": "1",
            "averageprice": "99",
        }
    ]
    broker.positions = [
        {
            "producttype": "INTRADAY",
            "netqty": "1",
            "symboltoken": "3045",
            "tradingsymbol": "SBIN-EQ",
        }
    ]
    engine = AngelOneLiveEngine(
        broker,
        AngelOneMarketFeed.__new__(AngelOneMarketFeed),
        live_settings(),
        live_runner(tmp_path),
        live_strategy(),
        sleep=lambda _seconds: None,
        now=lambda: datetime(2026, 12, 31, 10, 0, tzinfo=IST),
    )
    engine.instruments["SBIN-EQ"] = NSEEquityInstrument(
        symbol="SBIN-EQ",
        token="3045",
        tick_size=Decimal("0.05"),
    )
    engine.state["position"] = {
        "symbol": "SBIN-EQ",
        "token": "3045",
        "quantity": 2,
        "entry_price": "100",
        "stop_price": "99",
        "target_price": "102",
        "stop_order_id": "stop-old",
    }
    engine.save()

    assert engine.reconcile()

    assert engine.state["position"]["quantity"] == 1
    assert engine.state["position"]["stop_order_id"] == "stop-1"
    assert engine.state["gross_pnl"] == "-1"


def test_order_value_cap_blocks_entries_but_never_exits(monkeypatch):
    client = AngelOneClient(live_settings())
    monkeypatch.setattr(
        client,
        "_request_json",
        lambda *args, **kwargs: {"status": True, "data": {"orderid": "1"}},
    )
    broker = AngelOneLiveBroker(
        client,
        client.settings,
        authorization_check=lambda: True,
    )
    order = {
        "instrument": NSEEquityInstrument("SBIN-EQ", "3045", Decimal("0.05")),
        "quantity": 10,
        "price": Decimal("503"),
        "order_tag": "AT0123456789abcdef",
    }

    assert broker.place_limit(side="SELL", **order) == "1"
    with pytest.raises(AngelOneError, match="ANGELONE_ORDER_REQUEST_INVALID"):
        broker.place_limit(side="BUY", **order)


def test_empty_positions_and_order_book_are_empty_lists(monkeypatch):
    client = AngelOneClient(live_settings())
    monkeypatch.setattr(
        client,
        "_request_json",
        lambda *args, **kwargs: {"status": True, "data": None},
    )

    assert client.get_positions() == []
    assert client.get_order_book() == []


@pytest.mark.parametrize("status,filled", [("rejected", 0), ("cancelled", 2)])
def test_rejected_or_partial_buy(tmp_path, status, filled):
    class Broker(FakeOrderBroker):
        def place_limit(self, **kwargs):
            order_id = super().place_limit(**kwargs)
            self.orders[-1].update(status=status, filledshares=str(filled))
            return order_id

    engine = AngelOneLiveEngine(
        Broker(), AngelOneMarketFeed.__new__(AngelOneMarketFeed), live_settings(),
        live_runner(tmp_path), live_strategy(), sleep=lambda _s: None,
        now=lambda: datetime(2026, 12, 31, 10, 0, tzinfo=IST),
    )
    instrument = NSEEquityInstrument(symbol="SBIN-EQ", token="3045", tick_size=Decimal("0.05"))
    engine.instruments["SBIN-EQ"] = instrument
    engine._submit(kind="BUY", instrument=instrument, quantity=5, price=Decimal("100"),
                   variety="NORMAL", trigger=None)

    position = engine.state["position"]
    assert (position["quantity"] if position else 0) == filled
    assert engine.state["halted"] == "BROKER_ORDER_NOT_FILLED"
