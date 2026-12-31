# Autonomous AI Trading

The app defaults to paper mode. Upstox login is OAuth-based; credentials and
the app admin token must remain in a local `.env` file and must never be
committed.

## Local setup

1. Use Python 3.12 and Node.js 20 or newer.
2. Create and activate a virtual environment, then install backend packages:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env`. Add the Upstox API key and secret from your
   developer app, a strong random `APP_ADMIN_TOKEN`, and register the exact
   `UPSTOX_REDIRECT_URI` in that app.
   Paper execution reads `INITIAL_CAPITAL`, `RISK_PER_TRADE_PERCENT`,
   `MAX_DAILY_LOSS_PERCENT`, `MAX_EXPOSURE_PERCENT`, and
   `MAX_OPEN_POSITIONS` from this configuration.
4. Apply database migrations and run the API:

   ```powershell
   .\.venv\Scripts\alembic.exe upgrade head
   .\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
   ```

5. In another terminal, install and run the dashboard:

   ```powershell
   cd frontend
   npm.cmd ci
   npm.cmd run dev
   ```

## Upstox and order safety

- The dashboard exchanges an Upstox OAuth authorization code on the backend.
  The resulting access token stays in server memory and is cleared on restart;
  reconnect after restarting the API or when Upstox expires the token.
- The Strategy Research page fetches authenticated Upstox V3 historical
  candles, ranks generated candidates on the first 70% of the selected period,
  and tests only the top training candidate on the later 30%. Upstox candle
  limits are enforced (31 days for 5/15-minute bars, 92 days for hourly bars,
  and up to 10 years for daily bars); at least 300 candles are required.
- Strategy research is historical analysis only. It never approves a strategy,
  starts autonomous execution, or places Upstox orders. Candidate definitions
  and training/holdout experiment records are persisted for research history,
  but are not authorized for execution. For account access, connect through
  the Upstox page and enter the local `APP_ADMIN_TOKEN` in the research form.
- `LIVE_TRADING_ENABLED` is `false` by default. Keep it false to use account
  connectivity and quotes without submitting broker orders. The application
  also rejects `LIVE_TRADING_ENABLED=true` unless `TRADING_MODE=LIVE`.
- Enabling the reviewed Upstox order endpoint is not autonomous live trading.
  The autonomous runner remains paper-only and is not ready for real order
  execution; the live broker adapter independently rejects requests while
  live mode is disabled.
- The web/API container remains forced to PAPER by Compose. Its existing
  Upstox reviewed-order path is separate from the Angel One autonomous worker.
- Individual order notional is capped by `MAX_LIVE_ORDER_VALUE` (default
  ₹5,000). The reviewed order adapter submits NSE cash intraday (`I`) LIMIT
  orders only; SELL reviews require a positive matching intraday position.
  Order status and fills can be reconciled from Upstox, and broker cancellation
  is recorded as pending until a status refresh confirms the outcome.
- Strategy automation remains paper-only; it cannot submit live orders. The
  reviewed order screen is not evidence that the autonomous live-trading path
  is safe or complete.
- If submission times out or the broker response is ambiguous, the order is
  marked `SUBMISSION_UNKNOWN` and is not retried. A successful but malformed
  broker response is also treated as ambiguous. Check Upstox order history
  before taking any further action. Status/fill fields are added by the latest
  Alembic migration.
- Use one API worker for the in-memory OAuth session. For production, use HTTPS,
  a private deployment, a strong admin token, and run migrations before startup.

## Angel One SmartAPI connection

- The dashboard supports Angel One SmartAPI login/profile plus protected
  read-only funds, positions, order-book, quote, instrument-search, and candle
  endpoints. Configure `ANGELONE_API_KEY`, client network identity, and
  `APP_ADMIN_TOKEN` in the backend environment.
- Login can use a browser-entered PIN and current six-digit TOTP, or the
  optional server-side `ANGELONE_CLIENT_CODE`, `ANGELONE_PIN`, and
  `ANGELONE_TOTP_SECRET` values. Server-side secrets must remain in a private
  `.env` or secret store; no credential value belongs in source control.
  Session tokens are kept in process memory only and cleared on restart or
  disconnect.
- `live_strategy.json` is still a disabled, unvalidated EMA/RSI example. Its
  deterministic evaluator rejects incomplete or out-of-order candles; it is
  not a profitable or approved strategy.
- A separate `backend.live_trading` worker now contains Angel One LIMIT order
  placement/cancellation, timestamped WebSocket quotes, broker-stop handling,
  risk checks, persistent intent, startup reconciliation, and a shared
  persistent cycle lease. It is opt-in and refuses to start unless global live
  flags, account checks, strategy configuration, cost estimate, and explicit
  broker order-schema acknowledgements pass.
- No live Angel One account, order, stop, cancellation, or crash-recovery test
  has been performed. Broker stop/order-tag fields and charge assumptions
  still require current account-specific confirmation. This code is not a
  claim of live readiness or profitability; see [LIVE_TRADING.md](LIVE_TRADING.md).
- Broker APIs are not interchangeable. Each additional provider requires its
  own documented adapter, instrument mapping, order and reconciliation
  behavior, and account testing. This application does not support an
  arbitrary broker merely by changing `BROKER`.

See [LIVE_TRADING.md](LIVE_TRADING.md) for the live-worker gates, setup, and
operational limitations.

## Docker deployment

The Compose stack is designed for one Linux VM with a persistent Docker volume.
It runs one API process and one SQLite database; do not scale the backend to
multiple replicas. The backend stays in PAPER mode; an explicitly selected
`live` profile starts a separate Angel One worker.

### Local Docker

1. Copy `.env.example` to `.env` and configure Upstox credentials, the redirect
   URI, and a strong `APP_ADMIN_TOKEN`. For Docker, set
   `APP_FRONTEND_URL=http://localhost:8080` and
   `UPSTOX_REDIRECT_URI=http://localhost:8080/api/upstox/callback`. Do not
   commit `.env`.
2. Register `http://localhost:8080/api/upstox/callback` as the Upstox OAuth
   redirect URI for this local Compose deployment.
3. Start the API and dashboard with `docker compose up --build -d`, then open
   `http://localhost:8080`. The backend applies Alembic migrations before
   starting and stores SQLite data in the persistent `trading-data` volume.
4. Check `http://localhost:8080/health`; it reports unhealthy if the database
   cannot be reached. Back up the named volume before upgrades or host changes.

### Single-VM HTTPS deployment

Use an always-on VM with a persistent disk, install Docker Engine and the Compose
plugin, and point a DNS name (for example, `trade.example.com`) at the VM's
public IP. Permit inbound TCP 80/443 in the cloud firewall; do not expose port
8000 or the frontend's port 8080 publicly. Caddy obtains and renews HTTPS
certificates and persists its state in named volumes.

1. Copy `.env.example` to `.env` on the VM. Set `APP_DOMAIN` to the DNS name,
   `APP_FRONTEND_URL=https://<your-domain>`, and
   `UPSTOX_REDIRECT_URI=https://<your-domain>/api/upstox/callback`. Set broker
   credentials and a newly generated strong `APP_ADMIN_TOKEN` there; do not
   put secrets in source control or paste them into chat.
2. Register that exact HTTPS callback URL in the Upstox developer app.
3. Start the cloud profile with `docker compose --profile cloud up --build -d`.
   Open `https://<your-domain>` and verify `https://<your-domain>/health`.
4. Check container health and logs with `docker compose ps` and
   `docker compose logs --tail=100 backend frontend caddy`. Back up the
   `trading-data`, `caddy-data`, and `caddy-config` volumes before host changes.
   Keep a tested restore copy off the VM.

This is a single-VM deployment recipe, not cloud provisioning: create the VM,
DNS record, firewall rules, and billing account in your chosen provider. Cloud
pricing, free-credit expiry, data-center availability, and uptime are provider-
specific and must be checked before creating resources. A VM reboot restarts the
containers, but does not make trading safe to resume automatically.

The `cloud` profile still uses `TRADING_MODE=PAPER` and
`LIVE_TRADING_ENABLED=false`; it does not start the live worker. The `live`
profile is separate and fails closed by default. Do not enable it until the
strategy, broker stop/order-tag schema, charges, account identity, static IP,
recovery behavior, and regulatory requirements have been confirmed. Deployment
success is not live-trading readiness.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```
