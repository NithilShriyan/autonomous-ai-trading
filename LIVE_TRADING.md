# Angel One execution worker

The repository includes a separate Angel One worker with LIMIT entry/exit
orders, broker-side stop-limit orders, persistent order intent, startup
reconciliation, and a shared cycle lease. It currently uses one deterministic
EMA/RSI example strategy. The Phase 2 HMM engine is not connected to this worker,
allocation, backtesting, or the dashboard.

**This worker is not verified for live trading.** No live-account login, order,
stop, cancellation, or crash-recovery test has been run. The example strategy
is unvalidated, broker schemas and cost assumptions are unconfirmed, and
profitability is unknown. Do not enable live flags or start the live profile.
HMM training and local tests do not validate or authorize live trading. Tests
use fakes and never send real orders.

The normal deployment is disabled by default:

```dotenv
BROKER=angelone
TRADING_MODE=DISABLED
LIVE_TRADING_ENABLED=false
ANGELONE_LIVE_ENABLED=false
ANGELONE_ORDER_TAG_SCHEMA_CONFIRMED=false
ANGELONE_STOP_ORDER_SCHEMA_CONFIRMED=false
```

The worker checks the disabled mode before logging in or fetching trading
data. Even when later configured for AUTO, order submission requires all live
flags, schema acknowledgements, a valid strategy, account checks, and a
short-lived authorization granted through the authenticated API. Authorization
expires within 120 minutes. A resume request is separately audited and
reconciles broker state before clearing a halt.

## Read-only account check

After configuring Angel One credentials and the registered network identity
in a local `.env` or cloud secret store, run:

```powershell
py -3.12 -m backend.live_trading check
```

This command authenticates and reads funds, positions, and orders. It does not
submit an order. It requires the machine's public egress IP to match the
registered IP. Never share credentials or populated `.env` files.

## Operations and limitations

- The default Compose stack does not start `live-trader`. Its optional profile
  remains disabled by default; the setup script does not schedule or start it.
- `STOP` in the worker state directory blocks new entries and requests an exit
  for a tracked position. A broker-held stop is the only protective order that
  remains active if the process or host stops.
- A stop-limit can trigger without filling. If state or broker reconciliation
  is uncertain, inspect positions and orders in the Angel One app.
- NSE holidays are supplied through `ANGELONE_HOLIDAYS`; keep that list current.
- Cloud deployment, static-IP registration, backups, monitoring, account
  eligibility, and current SmartAPI requirements need separate validation.
  This repository does not provision cloud resources.

See [the Azure deployment guide](deploy/azure/README.md) for the existing VM
configuration. Deployment success is not evidence of live-trading readiness.
