# Autonomous AI Trading

FastAPI and React application for Angel One SmartAPI access, strategy research,
and a separately gated automated execution worker. The current live strategy is
a deterministic EMA/RSI example. The Phase 2 HMM engine supports model training,
causal filtering, and regime-state analysis, but is not connected to allocation,
backtesting, the dashboard, or the live worker. Strategy research is historical
analysis and does not authorize orders.

## Safety defaults

- `TRADING_MODE=DISABLED` by default; `LIVE_TRADING_ENABLED=false`.
- The API container does not start the live worker. The worker is behind the
  Compose `live` profile and exits without login or market-data access while
  trading is disabled.
- Live order submission additionally requires explicit Angel One flags,
  confirmed broker schemas, a valid strategy, and a short-lived in-app
  authorization. The setup script always leaves live trading disabled.
- Do not enable live trading based on local tests. No live Angel One order,
  stop, cancellation, or recovery flow has been verified against an account.
- Never commit `.env` or send broker credentials in chat.

## Local setup

Use Python 3.12 and Node.js 20 or newer.

1. Create a virtual environment and install backend dependencies:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and configure a strong `APP_ADMIN_TOKEN`.
   Angel One credentials are optional for read-only account access and belong
   only in the local `.env` or a secret manager.
3. Apply migrations and start the API:

   ```powershell
   .\.venv\Scripts\alembic.exe upgrade head
   .\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
   ```

4. In a second terminal, start the dashboard:

   ```powershell
   cd frontend
   npm.cmd ci
   npm.cmd run dev
   ```

The Angel One API exposes authenticated account and market-data endpoints.
Historical strategy research uses Angel One candles and an NSE instrument
mapping; it is not an order path.

The HMM engine and its non-secret configuration are documented in
`config/settings.yaml`; settings are validated with
`backend.core.trading_settings.load_trading_settings()`. Credentials remain
environment-only; `config/credentials.yaml` is ignored and excluded from Docker
build contexts. The watchlist is intentionally empty until symbols are selected
for the account. The sample capital is only a placeholder, and the risk-free
rate is unset until the current RBI 91-day T-bill yield is verified. HMM output
does not authorize or influence live orders.

Phase 3 research runs read-only, walk-forward portfolio backtests for SMA50 and
EMA/RSI. It evaluates completed bars and fills signals at the next bar's open:

```powershell
py -3.12 main.py --backtest --symbols SBIN-EQ --start 2016-01-01 --end 2022-01-01 --product delivery --data-source synthetic --output-dir backtest_output
```

Use `--data-source angelone` to fetch chunked historical NSE candles using the
read-only SmartAPI endpoints and Angel One credentials configured locally in
`.env`. This path does not submit, modify, or cancel orders. `--data-source yahoo`
uses public Yahoo Finance data. Use `--data-source csv --csv <file>` for
one symbol, `--csv <directory>` for `<SYMBOL>.csv` files, or
`--csv "<directory>\\{symbol}.csv"` for a template. `--proxy-csv` and
`--volume-csv` optionally provide a separate market proxy and its traded-volume
series; without a CSV proxy, the first symbol is explicitly reported as the
proxy. All source series are timestamp-aligned before simulation.

Reports include timestamped equity/trade records, raw and capped exposure
history, regime/confidence attribution, buy-and-hold/SMA200/random-entry
benchmarks, and crash/gap/misclassification stress scenarios. Multiple symbols
use equal, segregated subaccounts so their combined exposure, per-trade risk,
concurrency, drawdown, and daily-order limits are bounded; allocation is
intentionally conservative. Strategy comparisons are descriptive only and do
not auto-select a winner from its own evaluation window.

Synthetic, public, and CSV data are not broker-verified. Angel One history was
not validated against an account as part of these code changes. Backtest
results are research estimates, not live-trading approval; live order placement
and live-trading flags remain disabled.

## Docker Compose

Compose runs one API, one frontend, and a persistent SQLite volume. The API
starts in `DISABLED` mode, and the `live-trader` service is not started by
default. Do not scale the API to multiple replicas while using SQLite.

For local Docker, copy `.env.example` to `.env`, set `APP_ADMIN_TOKEN`, then
run:

```powershell
docker compose up --build -d
```

Open `http://localhost:8080` and check `http://localhost:8080/health`.
Back up the `trading-data` volume before database upgrades or host changes.

The optional `cloud` profile adds Caddy for HTTPS on a VM with DNS and inbound
ports 80/443 configured. This repository does not provision cloud resources.
Cloud deployment, backups, monitoring, and live-worker operations still need
to be validated for the target host.

## Tests

```powershell
py -3.12 -m pytest -q
```

Build the dashboard from `frontend` with `npm.cmd run build`. Tests use local
fakes and never place real broker orders.

See [LIVE_TRADING.md](LIVE_TRADING.md) for the worker gates and operational
limitations.
