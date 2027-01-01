# Project Handover

Last updated: 1 January 2027, end of Phase 1 (audit only).
Read this with `PHASE_1_AUDIT_REPORT.md`, which holds the evidence and finding IDs.

## NEXT_PHASE_INSTRUCTIONS

1. Extract the newest ZIP and treat it as the source of truth. Re-check this file against code.
2. Ask the owner for decisions D1-D3 below.
3. Do **Phase 2 only** (report section 19). Write failing tests for C1 and C2 first.
4. Never place a real order. Do not enable the `live` compose profile.
5. Run `python -m pytest -q`, `alembic upgrade head && alembic check`, and
   `cd frontend && npm ci && npm run build`.
6. Write `PHASE_2_COMPLETION_REPORT.md`, update this file, return the ZIP.

Owner decisions needed:
- **D1** (before Phase 3): own account only, view-only multi-user, or empanelled provider (B1).
- **D2** (Phase 2): remove Upstox as well? Recommended yes.
- **D3** (Phase 2): may paper database tables be dropped after a backup? Default: keep.

**Warning to the owner: keep the live worker off until C1, C2 and H1 are fixed.** If it is
running now, check open positions and stop orders in the Angel One app.

## Project rules (from the owner)
Angel One SmartAPI; Indian equities; real intraday trading; modes Disabled, Manual
(default) and Automated; automation needs explicit authorisation and risk checks; no
user-facing paper or demo trading; do not rewrite working parts without cause; never
expose secrets. Repository: https://github.com/NithilShriyan/autonomous-ai-trading
(may differ from the ZIP; not compared). Hosting: Microsoft Azure.

## 1. Architecture
React/Vite/Tailwind behind nginx, FastAPI, SQLite with Alembic, a separate `live-trader`
process, Caddy for TLS, Docker Compose on an Azure VM (Bicep template).

## 2. Completed phases
Phase 1 (audit). No earlier phase reports were present.

## 3. Verified as working (locally, with test doubles only)
384 backend tests pass; frontend production build succeeds; lint 0 errors (4 warnings);
`alembic upgrade head` on an empty database; `pip-audit` and `npm audit` report nothing.

## 4. Implemented but untested here
All Angel One calls, order placement and cancel, WebSocket feed against the broker, UI in a
browser, Docker build, Caddy/TLS, Telegram alerts, Upstox flows.

## 5. Not implemented
Accounts and sessions, manual Angel One trading, three-mode control, browser streaming,
index quotes, watchlist, movers, holdings, order modify, token refresh, CI/CD, backups,
monitoring.

## 6. Blocked
Multi-user order placement (B1). Live verification (needs owner's supervision, registered
static IP and confirmed order schemas).

## 7. Files changed in Phase 1
- Added: `PHASE_1_AUDIT_REPORT.md`, `PROJECT_HANDOVER.md`
- Modified: none
- Deleted: none

## 8. Database migrations
None added. Existing head: `7d81a2c60f4e`. Known drift: `strategy_instrument_bindings`
is never created; `auto_strategies` and `auto_trades` are created outside Alembic.

## 9. New dependencies
None.

## 10. Environment variable names
`APP_NAME ENVIRONMENT MARKET BROKER TRADING_MODE LIVE_TRADING_ENABLED INITIAL_CAPITAL
RISK_PER_TRADE_PERCENT MAX_DAILY_LOSS_PERCENT MAX_EXPOSURE_PERCENT MAX_OPEN_POSITIONS
LEVERAGE_ENABLED SHORT_SELLING_ENABLED MAX_LIVE_ORDER_VALUE DATABASE_URL APP_ADMIN_TOKEN
APP_FRONTEND_URL APP_DOMAIN WEB_PORT UPSTOX_CLIENT_ID UPSTOX_CLIENT_SECRET
UPSTOX_REDIRECT_URI ANGELONE_API_KEY ANGELONE_CLIENT_CODE ANGELONE_PIN
ANGELONE_TOTP_SECRET ANGELONE_CLIENT_LOCAL_IP ANGELONE_CLIENT_PUBLIC_IP
ANGELONE_MAC_ADDRESS ANGELONE_LIVE_ENABLED ANGELONE_ORDER_TAG_SCHEMA_CONFIRMED
ANGELONE_STOP_ORDER_SCHEMA_CONFIRMED ANGELONE_ESTIMATED_ROUND_TRIP_COST
ANGELONE_HOLIDAYS ANGELONE_STATE_DIR ANGELONE_STRATEGY_FILE TELEGRAM_BOT_TOKEN
TELEGRAM_CHAT_ID`

## 11. Status by area
- **Angel One:** login, reads, candles, WebSocket (worker), place and cancel implemented; unverified live. No modify, refresh, holdings.
- **Authentication:** one shared bearer token; no users.
- **Live data:** polling only; no streaming to the browser.
- **Trading engine:** one long intraday position; critical exit defects C1, C2.
- **Risk management:** sizing, value cap, daily loss, one position; exits depend on the feed; halts persist.
- **Azure:** template and compose present; deployed resources not inspected.

## 12. Tests performed
`pytest` 384 passed (7.6 s); build passed; lint passed with warnings;
`alembic check` **failed** (expected until M3 is fixed); fault reproductions for C1, C2
and H1 using `FakeOrderBroker` all reproduced the defect.

To reproduce C1/C2: build `AngelOneLiveEngine` with `FakeOrderBroker`, an open position
with an active stop, clock 15:05, and a fake feed whose `quote` raises after 0 calls (C1)
or after 1 call (C2); call `tick` twice.

## 13. Known bugs and limitations
Critical C1, C2. High H1-H8. Medium M1-M6. Suspected S1-S7. Security SEC1-SEC10.

## 14. Required manual configuration
Register the VM's static IP in the SmartAPI portal; set strong `APP_ADMIN_TOKEN`; set
holidays and round-trip cost; keep `.env` owner-readable and uncommitted.
