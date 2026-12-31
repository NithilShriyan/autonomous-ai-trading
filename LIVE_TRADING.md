# Angel One live trading

## What this adds

The repository now has a separate Angel One live worker:

- It submits real NSE cash `INTRADAY` `LIMIT` orders through SmartAPI.
- It uses the SmartAPI v2 exchange-timestamped market feed and rejects stale
  quotes.
- It places a broker-side stop-limit order after an entry fill, reconciles
  broker positions and orders on startup, and persists order intent before
  submission.
- Independent risk controls enforce the configured trade risk, daily loss,
  order value, one-position, long-only, and no-leverage limits.
- `STOP` in the configured state directory blocks new entries and requests an
  exit for a tracked position.

This is not a claim that the worker is ready for your account. The stop-order
and order-tag request schemas require confirmation against your current
Angel One account/API contract. There has been no live-account login, order,
stop, cancellation, or crash-recovery test. The provided EMA/RSI strategy
remains an unvalidated example and is disabled by default. Profitability is
not guaranteed.

The web application itself remains in PAPER mode. Only the separate
`live-trader` service can submit Angel One orders.

For an Azure VM deployment with a static public IPv4 and SSH restricted to
your address, see [the Azure deployment guide](deploy/azure/README.md).

## Configuration and live gates

Keep credentials in an untracked `.env` file or a cloud secret manager. Never
commit or send these values:

```dotenv
BROKER=angelone
TRADING_MODE=LIVE
LIVE_TRADING_ENABLED=true
ANGELONE_LIVE_ENABLED=true

ANGELONE_API_KEY=
ANGELONE_CLIENT_CODE=
ANGELONE_PIN=
ANGELONE_TOTP_SECRET=
ANGELONE_CLIENT_LOCAL_IP=
ANGELONE_CLIENT_PUBLIC_IP=
ANGELONE_MAC_ADDRESS=

ANGELONE_ORDER_TAG_SCHEMA_CONFIRMED=false
ANGELONE_STOP_ORDER_SCHEMA_CONFIRMED=false
ANGELONE_ESTIMATED_ROUND_TRIP_COST=0
```

The final three values are additional safety gates. Do not acknowledge the
order-tag or stop-order schema until Angel One confirms the current request and
response fields for your account. Set the estimated round-trip cost from
current broker charge information; zero is rejected for live execution. The
worker also verifies that its observed public IP matches
`ANGELONE_CLIENT_PUBLIC_IP`.

Configure the strategy in `live_strategy.json` only after independent
validation. Live execution requires `enabled: true`, `dry_run: false`, and a
non-empty list of exact NSE equity symbols. Do not use the shipped example as
evidence of profitability. It does not execute arbitrary AI-generated code.

The initial risk configuration is ₹5,000 capital, 0.5% risk per trade, 2%
maximum daily loss, one position, no leverage, no short selling, and a ₹5,000
maximum order value. These are enforced independently of the strategy.

## Read-only account check

After setting the Angel One credentials and registered network identity, run:

```powershell
python -m backend.live_trading check
```

This authenticates and reads account funds, positions, and orders. It does not
submit an order. It requires the machine's public egress IP to match the
configured IP.

## Live worker

The Compose service is opt-in and does not start with the default stack. The
backend continues to force PAPER mode:

```powershell
docker compose --profile live up --build -d live-trader
docker compose logs -f live-trader
```

The worker fails closed unless all live flags, risk settings, strategy
configuration, broker credentials, feed timestamps, order schemas, account
identity, and startup reconciliation pass. It uses the same persistent
`trading-data` volume as the backend for the cross-process cycle lease and
stores live state in `/data/live`.

To request an emergency stop, create `/data/live/STOP` in the worker container.
The worker must be running to process the request; a broker-held stop order is
the only protective order that remains active if the process or host stops.
Always verify positions and orders in the Angel One app. Do not run more than
one deployment against the account or trade manually in the same intraday
account while the worker is active.

## Operational limitations

- SmartAPI and stop-limit behavior have not been verified against a live
  account. A schema acknowledgement is an operator gate, not proof of broker
  acceptance.
- The strategy, market-data timing, broker fills, fees, and recovery behavior
  need account-specific validation. The worker does not guarantee execution
  or returns.
- Daily trading-cost accounting uses the operator-configured round-trip cost
  estimate, not a broker-confirmed final charge statement.
- NSE holidays are handled by refusing stale/missing candles, not by a
  maintained exchange holiday calendar.
- A stop-limit can trigger without filling. If the worker cannot reconcile
  the order or position, it halts and requires checking the Angel One app.
- A free cloud VM is not a reliable unattended trading host. Verify static-IP
  registration, own-algo requirements, persistence, backups, monitoring,
  regional availability, and cloud billing before deployment. No cloud
  resources are provisioned by this repository.
