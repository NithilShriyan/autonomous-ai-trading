# Project Handover

## Current phase

**HMM build prompt Phase 1** is implemented and validated locally; it is ready for the
requested commit/push to `main`. Phase 0 is complete on `main` (`0d422db`, followed by
handover commit `8db401b`). Do not start Phase 2 in the same change.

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
- Phase 0 does not implement the HMM regime trader.

## Next phase

After Phase 1 passes its final test gate and is pushed, Phase 2 is the HMM engine from
section 4 of `docs/HMM_BUILD_PROMPT.md`. Phase 1 does not implement or train an HMM.
