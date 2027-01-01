# Project Handover

## Current phase

**HMM build prompt Phase 0** (the audit report's Phase 2) is implemented and validated
locally. It is ready for its commit/push step; do not start Phase 1 in the same change.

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

## Validation gate

- Full backend test suite: **165 passed**, one upstream Starlette/httpx deprecation
  warning.
- Frontend TypeScript production build: **passed**.
- Fresh and copied-database Alembic upgrade/check: **passed**, using disposable
  databases; the tracked `trading.db` SHA-256 was unchanged.
- Docker Compose configuration and `git diff --check`: **passed**.
- Credential-assignment scan found none in tracked source; `.env` and `trading.db`
  are not changed.

## Known limitations

- No Angel One live-account order, stop, WebSocket, or recovery behavior has been
  verified. Do not enable live trading.
- No Azure resources have been deployed or validated.
- Retained legacy database columns/tables may mention Upstox or paper trading; these
  remain only for stored-schema/data compatibility.
- Phase 0 does not implement the HMM regime trader.

## Next phase

After Phase 0 is validated, committed, and pushed, Phase 1 covers packaging/repository
configuration from `docs/HMM_BUILD_PROMPT.md`: credential/model ignore rules,
Docker build context, and the `live-trader` compose command. Continue one phase at a
time and update this handover after each verified commit.
