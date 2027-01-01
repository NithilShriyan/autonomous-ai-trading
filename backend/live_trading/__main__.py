import argparse
import json
import logging
import time
from datetime import date, datetime, time as clock_time
from pathlib import Path
from typing import Collection

import httpx

from backend.auto import core
from backend.live_trading.alerts import start_alerts
from backend.live_trading.authorization import authorization_is_active
from backend.brokers.angelone import AngelOneClient, AngelOneError
from backend.core.config import get_settings
from backend.db.session import SessionLocal
from backend.live_trading.broker import AngelOneLiveBroker
from backend.live_trading.config import LiveRunnerConfig
from backend.live_trading.engine import (
    IST,
    AngelOneLiveEngine,
    validate_live_configuration,
)
from backend.live_trading.market_feed import AngelOneMarketFeed
from backend.trading_worker.persistent_cycle_guard import (
    CycleAlreadyRunning,
    PersistentCycleGuard,
)


log = logging.getLogger("angelone-live")


def is_market_session(
    now: datetime,
    holidays: Collection[date],
    *,
    start: clock_time = clock_time(9, 15),
    end: clock_time = clock_time(15, 15),
) -> bool:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("MARKET_CLOCK_MUST_BE_TIMEZONE_AWARE")
    local_now = now.astimezone(IST)
    return (
        local_now.weekday() < 5
        and local_now.date() not in holidays
        and start <= local_now.time() < end
    )


def _verify_public_ip(settings) -> None:
    try:
        with httpx.Client(timeout=10.0) as client:
            response = client.get("https://api.ipify.org")
            response.raise_for_status()
            observed = response.text.strip()
    except httpx.HTTPError:
        raise AngelOneError("ANGELONE_PUBLIC_IP_CHECK_FAILED") from None
    if observed != settings.angelone_client_public_ip:
        raise AngelOneError("ANGELONE_PUBLIC_IP_MISMATCH")


def _prepare_account(client: AngelOneClient, settings) -> None:
    if not client.automatic_login_configured:
        raise AngelOneError("ANGELONE_AUTO_LOGIN_NOT_CONFIGURED")
    if not client.configured:
        raise AngelOneError("ANGELONE_NOT_CONFIGURED")
    _verify_public_ip(settings)
    client.login_from_settings()
    profile = client.get_profile()
    if profile.get("clientcode") != settings.angelone_client_code:
        raise AngelOneError("ANGELONE_ACCOUNT_ID_MISMATCH")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m backend.live_trading")
    parser.add_argument("command", nargs="?", choices=("run", "check"), default="run")
    args = parser.parse_args()

    settings = get_settings()
    runner = LiveRunnerConfig()
    authorization_path = Path(runner.state_dir) / "auto_authorization.json"
    authorization_check = lambda: authorization_is_active(authorization_path)
    Path(runner.state_dir).mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(
                Path(runner.state_dir) / "live.log",
                encoding="utf-8",
            ),
        ],
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    start_alerts(settings)
    client = AngelOneClient(settings)
    broker = AngelOneLiveBroker(
        client,
        settings,
        authorization_check=authorization_check,
    )

    if args.command == "check":
        _prepare_account(client, settings)
        funds = broker.available_cash()
        positions = broker.get_positions()
        orders = broker.get_order_book()
        print("Angel One authentication: OK")
        print("Registered public IP: OK")
        print(f"Available cash reported by Angel One: {funds}")
        print(f"Positions returned: {len(positions)}")
        print(f"Orders returned: {len(orders)}")
        print("No order was submitted.")
        return

    if settings.trading_mode != "AUTO" or not settings.live_trading_enabled:
        log.info("Trading mode is %s; live worker remains disabled", settings.trading_mode)
        return
    if not authorization_check():
        raise AngelOneError("ANGELONE_AUTO_AUTHORIZATION_REQUIRED")
    strategy = core.load_active()
    validate_live_configuration(
        settings,
        runner,
        strategy,
        authorization_check=authorization_check,
    )
    while True:
        now = datetime.now(IST)
        if is_market_session(
            now,
            runner.holiday_dates,
            start=clock_time(9, 30),
        ):
            break
        log.info("Waiting for the NSE cash session to open")
        time.sleep(60)
    _prepare_account(client, settings)
    if not client.connected:
        raise AngelOneError("ANGELONE_NOT_CONNECTED")
    picks = core.scan(
        core.fetch(client, settings, runner.state_dir, 5),
        strategy, settings.max_live_order_value, len(core.UNIVERSE))
    # Watch every stock all day, the strongest at startup first.
    symbols = [pick["symbol"] for pick in picks]
    symbols += [s for s in core.UNIVERSE if s not in symbols]
    saved = Path(runner.state_dir) / "state.json"
    if saved.exists():  # keep watching anything already held or pending
        state = json.loads(saved.read_text())
        for item in (state.get("position"), state.get("pending")):
            if item and item["symbol"] not in symbols:
                symbols.append(item["symbol"])
    strategy = strategy.model_copy(update={"symbols": symbols})
    validate_live_configuration(
        settings,
        runner,
        strategy,
        authorization_check=authorization_check,
    )
    log.info("Watchlist: %s", ", ".join(symbols))
    instruments = broker.resolve_instruments(
        strategy.symbols,
        Path(runner.state_dir),
        datetime.now(IST).date().isoformat(),
    )
    engine = AngelOneLiveEngine(
        broker,
        AngelOneMarketFeed(
            client,
            [instrument.token for instrument in instruments.values()],
        ),
        settings,
        runner,
        strategy,
        sleep=time.sleep,
        now=lambda: datetime.now(IST),
    )
    engine.instruments = instruments
    guard = PersistentCycleGuard(SessionLocal)

    def start_engine() -> None:
        engine.reload_state()
        engine.enter_market_session()

    try:
        while True:
            try:
                guard.run_once(start_engine)
                break
            except CycleAlreadyRunning:
                log.info("Waiting for the persistent trading-cycle lease")
                time.sleep(1)
        log.warning(
            "Live Angel One execution active for configured strategy %s",
            strategy.name,
        )
        while True:
            now = datetime.now(IST)
            market_open = is_market_session(
                now,
                runner.holiday_dates,
            )
            if market_open or engine.state["position"] or engine.state["pending"]:
                try:
                    def run_cycle() -> None:
                        engine.reload_state()
                        engine.tick(now)

                    guard.run_once(run_cycle)
                except CycleAlreadyRunning:
                    log.error("Another trading cycle owns the persistent lease")
                except AngelOneError as exc:
                    if str(exc) == "ANGELONE_STATE_FILE_INVALID":
                        log.critical("Live trading state is invalid", exc_info=True)
                        raise
                    engine.halt("LIVE_CYCLE_FAILED")
                    log.error(
                        "Live cycle failed closed: %s",
                        type(exc).__name__,
                        exc_info=True,
                    )
                except Exception as exc:
                    engine.halt("LIVE_CYCLE_FAILED")
                    log.error(
                        "Live cycle failed closed: %s",
                        type(exc).__name__,
                        exc_info=True,
                    )
            else:
                # SmartAPI sessions end daily. Exit while flat so that the
                # container restarts and logs in again for the next session.
                log.info("Market closed; restarting for a fresh login")
                return
            time.sleep(5 if market_open else 30)
    except KeyboardInterrupt:
        log.critical(
            "Worker stopped. Any broker position and stop order must be "
            "checked in the Angel One app."
        )
    finally:
        engine.feed.stop()


if __name__ == "__main__":
    main()
