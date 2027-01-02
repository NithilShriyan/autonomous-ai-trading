# Project Handover

## Current phase

**HMM build prompt Phase 3** is implemented, validated, and pushed to GitHub `main`
in commit `85fb547`. Phase 2 is on `main` in commit `e842e3e`.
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

## Phase 3 outcomes

- The initial Phase 3 implementation added independent SMA50 and EMA/RSI strategies,
  HMM-ranked allocations, a CLI, and basic providers. The audit found its backtest
  execution, portfolio risk, data-source wiring, and reports incomplete; the earlier
  "implemented" status must not be interpreted as an end-to-end trading approval.
- Audit remediation now adds a segregated-subaccount portfolio simulation, next-bar
  execution records, risk sizing and drawdown breakers, Angel One read-only historical
  candle retrieval, per-symbol source alignment, session-aware intraday features, richer
  metrics, benchmarks, and stress reports.
- Strategy comparison is descriptive: the CLI no longer selects a winner from the same
  walk-forward results used to evaluate it. An independent holdout and owner approval are
  required before any strategy selection.
- Synthetic, Yahoo, and CSV results remain unverified research. Angel One history is
  implemented as read-only API access, but has not been authenticated or validated
  against the owner's account. No live orders are placed or enabled.

## Phase 3 validation gate

- Initial Phase 3 baseline: focused tests **8 passed**, full Python suite **198 passed**.
- Audit-remediation validation: full Python suite **209 passed**; `compileall` and
  `git diff --check` passed. The run emitted upstream Starlette/httpx and
  hmmlearn/NumPy deprecation warnings. These checks do not verify a signed-in Angel One
  account, broker-sourced data, or live execution.

## Next phase

Phase 4 is the independent Safety layer from section 6 of
`docs/HMM_BUILD_PROMPT.md`. Live order submission and live account validation remain
out of scope until the later broker and main-loop phases.
