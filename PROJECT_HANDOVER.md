# Project Handover

## Current phase

**HMM build prompt Phase 3 audit remediation** is in progress in this worktree.
The earlier Phase 3 completion claim tied to `85fb547` was not supported by the
implementation audit and is superseded below. The in-progress remediation is
committed as `6bd9f2f`; it has not been pushed to `main`.
Phase 2 is on `main` in commit `e842e3e`.
Phase 1 is on `main` in commit `3a39719`. Phase 0 is complete on
`main` (`0d422db`, followed by handover commit `8db401b`).
Do not start Phase 4 in the same change.

## Owner decisions and non-negotiable safety

- Own Angel One account only; remove Upstox; retain legacy database tables.
- Never place real orders, enable live flags, request credentials, or commit `.env`.
- Keep live trading disabled by default. Broker calls and live order behavior have only
  been checked with test doubles; no real account or cloud deployment was tested.

## Phase 0 outcomes

- Fixed the audited exit-path failures: time/emergency exits do not rely on a live feed,
  and the engine gets a usable price before cancelling a protective stop and attempts
  to restore protection if an exit fails.
- Added WebSocket reconnect/backoff and resubscription, holiday-aware session checks,
  transient daily halt reset, and audited reconciliation/resume handling.
- Added disabled-by-default execution gates and expiring, audited authorization. The
  worker checks mode and authorization before strategy loading or broker login.
- Removed user-facing paper-trading and Upstox runtime paths. Historical migrations,
  legacy database tables/fields, and the tracked local `trading.db` are retained.
- Moved the market-data simulator under `tests/`; Angel One historical candles now back
  strategy research.
- Added an additive Alembic migration for strategy bindings, `auto_strategies`, and
  `auto_trades`. Existing tables are preserved on downgrade. Schema creation in
  `backend/auto/core.py` now relies on migrations.
- Updated app documentation and removed the obsolete Upstox callback comment.

## Phase 0 validation

- Full backend test suite: **165 passed**, one upstream Starlette/httpx deprecation
  warning.
- Frontend TypeScript production build: **passed**.
- Fresh and copied-database Alembic upgrade/check: **passed**, using disposable
  databases; the tracked `trading.db` SHA-256 was unchanged.
- Docker Compose configuration and `git diff --check`: **passed**.
- Credential-assignment scan found none in tracked source; `.env` and `trading.db`
  are not changed.

## Phase 1 outcomes

- Added validated, non-secret HMM settings in `config/settings.yaml` and
  `backend/core/trading_settings.py`; credentials remain environment-only.
- Kept the watchlist empty and live mode disabled. The capital value is a documented
  placeholder, and the risk-free rate remains unset pending verification of the
  current RBI 91-day T-bill yield. These HMM settings are not wired into live execution.
- Added causal OHLCV regime features with trailing rolling standardization and an ETF
  volume-source option for zero-volume index data.
- Added an idempotent SQLite OHLCV repository and additive `market_bars` migration.
- Added the root worker entry point, packaged `config/` and `main.py` in the backend
  image, and made the compose worker command explicit. Live profile and live flags
  remain off by default.
- `.gitignore` already ignores `config/credentials.yaml` and `*.pkl`; `.dockerignore`
  excludes credentials and model files from the image context.

## Phase 1 validation gate

- Focused settings/features/storage/database tests: **13 passed**.
- Full backend test suite: **176 passed**, one upstream Starlette/httpx deprecation
  warning.
- Frontend production build: **passed**.
- Fresh Alembic upgrade and `alembic check`: **passed**.
- Upgrade and `alembic check` on a disposable copy of the tracked database: **passed**;
  the original database was unchanged.
- Docker Compose configuration and `git diff --check`: **passed**.
- Docker image build could not be run because the local Docker Engine daemon is not
  available. Do not report the image build as verified.
- Final diff reviewed; do not treat the unbuilt image as deployment-verified.

## Known limitations

- No Angel One live-account order, stop, WebSocket, or recovery behavior has been
  verified. Do not enable live trading.
- No Azure resources have been deployed or validated.
- Retained legacy database columns/tables may mention Upstox or paper trading; these
  remain only for stored-schema/data compatibility.
- The HMM engine is connected to offline strategy allocation and backtesting only. It
  remains disconnected from the dashboard and live worker and does not authorize orders.
- Read-only Angel One history is now fetched and prepared by the Phase 3 CLI when
  credentials are configured. No authenticated account run has verified the integration.

## Phase 2 outcomes

- Added `hmmlearn` Gaussian HMM candidate fitting with full covariance, state counts
  3–7, 10 initializations per state count, BIC selection, and per-candidate
  diagnostics. Convergence requires a small absolute likelihood delta, including
  when a candidate reaches `max_iter`. Candidates are rejected when they fail
  convergence checks, have a non-positive-definite covariance, or assign fewer than
  28 bars to any state.
- Added a normalized log-space forward filter that avoids `predict()` and
  `predict_proba()`, with append-only caching. The no-look-ahead regression separately
  recomputes short and extended OHLCV features and compares feature rows, filtered
  probabilities, and the regime at the cutoff.
- Added expected return/volatility regime metadata, display labels, three-bar change
  confirmation, transition sizing, flicker/uncertainty state, retraining-age checks,
  and atomic trusted-local model artifact persistence.
- Delivery training requires 504 usable daily bars; intraday requires 9,450 five-minute
  bars, and both product training paths are covered. `fit()` consumes caller-supplied
  features and returns; it does not retrieve or prepare broker history.
- Live mode remains disabled, and no worker, broker, dashboard, or cloud integration
  was added.

## Phase 2 validation gate

- Focused HMM engine tests: **14 passed**, including real `hmmlearn` candidate fitting
  on synthetic clustered observations and label coverage for 3–7 states.
- Full Python test suite: **190 passed**.
- The tests emit upstream Starlette/httpx and hmmlearn/NumPy deprecation warnings; no
  test failures remain.
- No live account, order, worker, cloud, Docker image, or frontend build was exercised
  for this HMM-only phase.

## Phase 3 audit remediation

- The earlier Phase 3 runner used independent symbol subaccounts. This remediation
  replaces the public CLI path with one synchronized shared-capital portfolio runner.
- The worktree now includes IST intraday cutoff/square-off rules, configured NSE
  holidays, allocation rebalancing, portfolio daily/weekly/peak breakers, HMM-tier
  strategy classes, explicit unconfirmed settings, a seeded constrained outcome
  benchmark, and persisted run/event records with dataset snapshots.
- The previous stale reference `85fb547` is not a completion reference. The
  in-progress remediation commit is `6bd9f2f`; this does not mark Phase 3 complete.
- Phase 3 is **not yet declared complete**. Full benchmark price-path replay and
  intratrade breaker/liquidation parity remain limited; validate the test results and
  acceptance status below before promoting the phase.
- Live orders remain disabled. Angel One data access is read-only; no account has been
  authenticated for this remediation.

## Phase 3 audit remediation validation

The current worktree validation is:

- Full Python test suite: **228 passed**, with 1,644 upstream/deprecation and expected
  unconfirmed-configuration warnings.
- `compileall` for `backend`, `tests`, and `migrations`: **passed**.
- Fresh disposable SQLite Alembic upgrade and `alembic check`: **passed**; no
  ungenerated schema operations were detected.
- `git diff --check`: **passed**.
- No live account, broker orders, frontend build, or Docker image build was exercised.
- These results validate the implementation in commit `6bd9f2f`. Phase 3 remains
  incomplete because the randomized benchmark still does not replay intratrade price
  paths, mark-to-market breaker triggers, or exact close-all liquidation prices.

## Phase 4 safety layer

Phase 4 implementation extends the independent `RiskManagementEngine` with the
documented portfolio caps, daily/weekly/peak drawdown controls, spread and duplicate
checks, correlation reductions, overnight gap sizing, sector limits, and tighten-only
stops. `CircuitBreaker` now records trigger history and writes a peak-loss lock that
requires explicit owner confirmation to clear. The implementation commit is
`efdd424`.

Live mode remains `DISABLED`. Broker account/fill integration, quote feeds, and
live order submission remain out of scope until later phases.

## Phase 4 validation

- Focused safety, startup, and live-safety tests: **55 passed**.
- Post-audit safety and live-safety tests: **67 passed**.
- Limitation-closure live breaker tests: **66 passed**.
- Full Python test suite: **248 passed**, with upstream/deprecation warnings.
- `compileall` for `backend`, `tests`, and `migrations`: **passed**.
- `git diff --check`: **passed**.
- Live account access and live order submission were not exercised.

Post-push audit corrections:

- Removed the legacy 2% stop/reject rule that conflicted with the Phase 4 2% reduce /
  3% halt thresholds.
- Added repeated-P&L circuit-breaker equity tracking.
- Increased safe application defaults to the documented 80% exposure and 5-position
  limits.
- Live startup now accepts the documented 5-position / 80% caps instead of forcing
  a one-position 100% configuration.
- Live entry validation reads broker position count and current exposure instead of
  reporting zero open positions.

Phase 4 limitation closure:

- Persisted daily, weekly, and peak equity baselines plus breaker history in live state.
- Added per-tick portfolio-equity and circuit-breaker evaluation.
- Added close-all order cancellation and broker-position liquidation requests.
- Added explicit owner-confirmation peak-lock clearing.
- Added live sector-exposure calculation from the configured symbol-to-sector map.
- Added 60-day rolling correlation against open positions.
- Added bid/ask spread extraction and spread rejection when quote fields are present.
- Kept live order submission disabled and did not authenticate or place live orders.

## Next phase

Phase 5 is the Angel One broker integration from section 7 of
`docs/HMM_BUILD_PROMPT.md`. It requires fake-broker and recorded-response testing
before any live account validation.
