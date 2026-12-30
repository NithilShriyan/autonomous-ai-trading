# Live Trading Readiness

## Current status

This repository is **not ready for live trading**. Angel One integration is
currently limited to authentication and read-only profile, funds, positions,
order-book, instrument search, quote, and candle requests. An optional
server-side TOTP login is available. The broker adapter does not place or
cancel Angel One orders, and no autonomous live-trading worker consumes the
strategy signals.

The configured strategy in `live_strategy.json` is an unvalidated example and
is disabled by default. Its EMA/RSI evaluator is deterministic; it is not an AI
strategy, a profitability claim, or an authorization to trade. It only
produces signals from completed candles. No strategy is selected for real
execution.

The deployment Compose file forces `TRADING_MODE=PAPER` and
`LIVE_TRADING_ENABLED=false`. Do not override those safeguards to try to trade.
No live account, order, stop-loss, or cancellation behavior has been tested.

## Angel One credentials

Keep all credentials on the backend host, preferably in the cloud provider's
secret manager. For local development only, use an untracked `.env` file:

```dotenv
ANGELONE_API_KEY=
ANGELONE_CLIENT_CODE=
ANGELONE_PIN=
ANGELONE_TOTP_SECRET=
ANGELONE_CLIENT_LOCAL_IP=
ANGELONE_CLIENT_PUBLIC_IP=
ANGELONE_MAC_ADDRESS=
APP_ADMIN_TOKEN=
```

Do not commit populated values or send them in chat. The TOTP seed and trading
PIN are account credentials: anyone with both may be able to authenticate.
Automatic login is only performed when an authenticated user calls the
protected endpoint; it is not started on application boot. Access and refresh
tokens remain in process memory and are lost at restart.

Before any future live integration, independently verify current SmartAPI
account requirements, the registered public egress IP, any broker-mandated
undertaking or approval, order/stop-order behavior, and applicable exchange or
regulatory rules. The application does not determine whether an account is
authorized for automated order placement.

## Strategy example

The included JSON file has `enabled: false`, `dry_run: true`, and an empty
watchlist. It describes a long-only EMA 9/21 crossover with RSI 14 confirmation
as a code/test example only. It has not been validated on historical or
forward data. The example must not be treated as a recommended or profitable
strategy.

The signal evaluator supports only this fixed strategy family; it does not
execute arbitrary Python or AI-generated code. It rejects malformed,
duplicate, and incomplete candle sequences and ignores a bar until its full
timeframe has elapsed. NSE holidays and broker-feed outages still require
handling in a future worker.

Risk limits must be enforced by an independent execution layer, not trusted
from this strategy file. The repository's paper limits are not proof of live
account risk controls. A live implementation still needs broker-reconciled
cash, positions, realized/unrealized P&L, per-trade loss sizing, a persistent
three-trades-per-day cap, maximum open positions, a persistent emergency
stop, duplicate/ambiguous-order handling, and recovery that stays locked when
reconciliation is uncertain.

## Oracle Cloud Always Free

The current Compose stack can run the web/API application in PAPER mode on a
single VM, but it does not deploy or run a trading worker. Oracle's official
[Always Free resource documentation](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
currently describes the `VM.Standard.E2.1.Micro` shape as 1/8 OCPU, 1 GB RAM,
and one public IP, and says Always Free compute must be created in the
tenancy's home region. Availability can vary; the documentation notes that
out-of-host-capacity errors can occur.

Oracle also documents reclaiming idle Always Free compute instances when, over
a seven-day period, CPU utilization at the 95th percentile and network
utilization are both below 20% (and memory utilization is below 20% for A1
shapes). Therefore an Always Free VM is not a reliable unattended live-trading
host. Check current Console labels, regional availability, IP and storage
billing, quotas, and account terms before creating resources; do not assume
that a resource is free merely because the VM shape is eligible.

For this repository's paper-only Compose profile:

1. Use an Always Free-eligible Ubuntu image in the home region and a persistent
   boot volume. Point a DNS hostname to the VM before enabling the Caddy cloud
   profile.
2. Configure the HTTPS `APP_FRONTEND_URL` and `UPSTOX_REDIRECT_URI` values,
   `APP_DOMAIN`, broker read-only credentials, and a strong admin token in the
   VM's private environment file.
3. Allow only required inbound ports (80/443 for Caddy and SSH restricted to
   your administration IP). Do not expose the backend port or Docker socket.
4. Use `docker compose --profile cloud up --build -d`. The stack continues to
   force PAPER mode; it does not start a live or autonomous worker.
5. Back up the SQLite and Caddy volumes, monitor VM and application health,
   and verify restore procedures. A health check is not an uptime guarantee.

Do not leave a position dependent on this application or a free VM. Any future
live release requires verified broker order lifecycle support, broker-held
protective exits, position/order reconciliation, persistent scheduler
ownership, reviewed risk limits, market-session/holiday handling, outage and
restart tests, and successful paper/forward acceptance. Live order placement
must remain disabled until those gates are implemented and separately
authorized.
