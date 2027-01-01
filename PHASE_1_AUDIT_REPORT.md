# Phase 1 Audit Report: Autonomous AI Trading Bot

Audit date: 1 January 2027. Source: `autonomous-ai-trading-main_1.zip`
(SHA-256 `15cd9bab65b5ec1725968d22345c46aa4053b6d51e0c9278841b462e79eed10a`).
No application source was changed and no order was placed.

**Labels.** CONFIRMED = shown by code, or reproduced. SUSPECTED = needs runtime logs or a
broker response. Line numbers refer to the audited ZIP.

## 1. Executive summary

**Do not enable the live trading worker.** Three safety failures were reproduced with the
project's own fake broker:

1. A dead price feed blocks the 15:00 square-off and the emergency stop (C1).
2. A feed drop during an exit cancels the protective stop and leaves the position open (C2).
3. A halt such as one unfilled order carries into later days, with no way to clear it in the app (H1).

The project is a single-user application with one shared secret. Multi-user third-party
order placement has a **regulatory and network blocker** (section 18), which needs your
decision before Phase 3.

Prices look stale by design: the web app has no streaming and polls candles every 30 s.

What is sound: strict response validation, intent persisted before each order, no retry of
ambiguous orders, limit-only orders, explicit live-mode gates, a non-root backend
container, and 384 passing tests.

## 2. Technology stack

| Layer | Found |
|---|---|
| Frontend | React, TypeScript, Vite, Tailwind, lightweight-charts |
| Backend | Python 3.12, FastAPI, Pydantic settings, httpx, websocket-client |
| Data | SQLite, SQLAlchemy 2, Alembic (9 revisions) |
| Brokers | Angel One (read + worker orders); Upstox (read + reviewed orders) |
| "AI" | Parameter grid search over one breakout rule. The `machine_learning` package is not used at runtime |
| Serving | nginx (static + `/api` proxy), Caddy (TLS, `cloud` profile), Docker Compose |
| Cloud | Bicep template for one Azure Ubuntu VM |

## 3. Architecture

```
Browser -> Caddy(443) -> nginx(8080) -> FastAPI(8000) -> SQLite (/data volume)
                                            |  REST only -> Angel One / Upstox
live-trader (profile "live", separate process)
   -> Angel One WebSocket + REST orders; state.json + STOP file + SQLite in /data
```

The two processes each hold their own Angel One session and share rate limits. They
communicate only through files and the database.

## 4. Component inventory

| Component | Path | Purpose / depends on | Status |
|---|---|---|---|
| App entry | `backend/main.py` | Mounts 5 routers; DB | Works; startup logic is Upstox-specific |
| Angel One client | `backend/brokers/angelone.py` | Login, profile, funds, positions, LTP, candles, search; httpx | Partial: no refresh, retry or throttle |
| Angel One orders | `backend/live_trading/broker.py` | Place limit / stop-limit, cancel, instruments | Partial, unverified live |
| Engine | `backend/live_trading/engine.py` | One long position, reconciliation, exits | Implemented; critical defects |
| Runner | `backend/live_trading/__main__.py` | Session loop, lease, alerts | Implemented; holiday defect |
| Market feed | `backend/live_trading/market_feed.py` | WebSocket ticks, worker only | No reconnect |
| Strategy store | `backend/auto/core.py` | Scan, backtest, generate, history | Partial |
| Signals | `backend/auto/signals.py` | Bullish/bearish rules | Manual scan only |
| Strategy rules | `backend/trading_worker/live_strategy.py` | EMA/RSI or breakout | Implemented |
| Risk | `backend/risk_management/` | Sizing, daily loss | Used by engine; `state_repository.py` unreachable |
| Auth | `angelone_routes.py:37`, second copy in `upstox_routes.py:75` | Bearer admin token | Single user |
| Legacy API | `backend/api/routes.py`, `state.py` | Paper account, simulated regime | Live in production |
| Research API | `backend/api/research_routes.py` | Upstox candles, optimisation | Upstox-dependent |
| Notifications | `backend/live_trading/alerts.py` | Telegram for warnings and above | Implemented, untested |
| UI shell | `frontend/src/App.tsx` | Login, hash navigation | Works in build |
| UI pages | `Overview`, `Breakouts`, `AutoPanel`, `StockPage`, `StockSearch`, `AngelOnePanel`, `AngelOneChart` | Polling REST | Partial |
| Unused UI | `ResearchPanel.tsx`, `UpstoxPanel.tsx` | Not imported by `App.tsx` | Dead code |
| Unreachable backend | 53 modules (much of `trading_worker/`, `trade_memory/`, `machine_learning/`, 15 paper modules) | Not imported from either entry point; many have tests | Dead in production |
| Clutter | `*_context.txt`, `*_report.txt`, `*_error.txt`, `project_structure.txt` (2.3 MB), `alembic.ini.backup`, `migrations_backup/` | Debug leftovers | Remove in Phase 2 |

No earlier phase report or handover file was in the ZIP.

## 5. Confirmed bugs

### C1 · Critical · `live_trading/engine.py:711`
- **Evidence:** `manage_position` reads the feed quote before choosing an exit reason. With a disconnected fake feed at 15:05, two ticks raised `ANGELONE_FEED_DISCONNECTED` and sent no exit.
- **Impact:** No square-off, target, daily-loss exit or emergency stop while the feed is down. Only the broker stop (if active) protects the position.
- **Fix:** Time-based and emergency exits must not depend on the feed; fall back to REST LTP; reconnect the feed.
- **Verify:** Test with a dead feed: STOP file and 15:00 each submit one exit.

### C2 · Critical · `live_trading/engine.py:773-840`
- **Evidence:** `close_position` cancels the stop, then calls `feed.quote` at line 829. Reproduced: stop cancelled, `stop_order_id` null, position open, zero exit orders, unchanged on the next tick.
- **Impact:** Unprotected real position.
- **Fix:** Get a usable price before cancelling; if the exit cannot be submitted, restore the stop at once and alert.
- **Verify:** Fault-injection test at every broker and feed call in the exit path; invariant "open position implies active stop or working exit".

### H1 · High · `engine.py:161-178, 410, 913`; `__main__.py:176,183`
- **Evidence:** Only `DAILY_LOSS_LIMIT` is cleared on a new day. Reproduced with `BROKER_ORDER_NOT_FILLED`. No API or UI reads or clears `halted`.
- **Impact:** One unfilled limit order or transient error stops trading until `state.json` is edited by hand.
- **Fix:** Classify halts as transient or review-required; show them; add an audited "reconcile and resume" action.
- **Verify:** Tests per halt reason across a day change.

### H2 · High · `live_trading/market_feed.py:94-150`
- **Evidence:** Close or error sets `_closed`; `run_forever` has no reconnect, and `start()` refuses a second start.
- **Impact:** One disconnect disables quotes until the process restarts; triggers C1 and H1.
- **Fix:** Reconnect with backoff and resubscribe; mark quotes stale meanwhile.
- **Verify:** Kill the fake socket; quotes resume.

### H3 · High · `angelone_routes.py` (all account and data routes)
- **Evidence:** The session lives in memory. Only `auto_routes._data` logs in automatically; chart, funds, positions and search routes do not.
- **Impact:** After any restart or expiry, the stock page, overview cash and search fail until someone reconnects.
- **Fix:** One session manager for all callers, with single-flight login and persisted encrypted tokens.
- **Verify:** Restart the backend, then load a stock page.

### H4 · High · `brokers/angelone.py:88, 367-420`
- **Evidence:** `connected` checks only the JWT `exp`. All HTTP errors become `ANGELONE_REQUEST_FAILED`: no status, error code, retry or throttle.
- **Impact:** A broker-revoked token still shows "connected"; rate limits and outages look identical. Published session lifetime is until midnight.
- **Fix:** Typed errors, expiry at midnight IST, re-login on token error, shared per-endpoint limiter, bounded retry for reads only.
- **Verify:** Mock 403, 429, timeout and token-error responses.

### H5 · High · `engine.py` order-book and position calls
- **Evidence:** `reconcile`, `_confirm_stop`, `_wait_for_terminal` and `enter` call these back to back; the published limit for each is 1/s. Backend UI calls share the quota.
- **Impact:** Rate-limit rejections can halt the engine. (That limits are exceeded in practice is SUSPECTED.)
- **Fix:** Central limiter and short-lived shared snapshot.
- **Verify:** Count calls per second against a fake broker.

### H6 · High · `__main__.py:95-103`, `engine.py:431`
- **Evidence:** The wait loop ignores `ANGELONE_HOLIDAYS`; startup then requires a quote under 5 s old. On a weekday holiday there are none.
- **Impact:** Restart loop with repeated logins and alerts. (Loop behaviour is inferred from code plus `restart: unless-stopped`.)
- **Fix:** Check the exchange calendar before connecting.
- **Verify:** Start with a fake clock on a holiday.

### H7 · High · `docker-compose.yml:11-12`, `auto_routes.py:25`, `Overview.tsx`
- **Evidence:** The backend is forced to PAPER, so `live_enabled` is always false even if the worker trades live. There is no worker heartbeat.
- **Impact:** The dashboard cannot say whether real trading is running.
- **Fix:** Worker writes mode and heartbeat; UI shows it.
- **Verify:** Stop the worker; UI shows offline within seconds.

### H8 · High · `auto_routes.py:29`, STOP file logic
- **Evidence:** Entries are allowed when no STOP file exists. `setup_auto.py` creates it; Docker deployment does not. The UI only gates with a browser confirm.
- **Impact:** A Docker worker with live flags trades without any in-app authorisation.
- **Fix:** Default DISABLED; automated mode requires a recorded, expiring authorisation.
- **Verify:** Fresh volume plus live flags places no order.

### M1 · Medium · `angelone_routes.py:68`
- `async def connect_angelone` calls a blocking 10 s login, stalling the whole event loop. Fix: plain `def` or async client. Verify: `/health` answers during a slow login.

### M2 · Medium · `brokers/angelone.py:130`
- `login` discards the working session before trying the new one, so concurrent requests fail and a wrong TOTP disconnects you. Fix: replace only on success. Verify: failed login keeps the old session.

### M3 · Medium · migrations
- **Evidence:** `alembic check` on a fresh database reports `strategy_instrument_bindings` missing; both migrations named for it are empty (`pass`). `auto_strategies` and `auto_trades` are created lazily by `create_all`, outside Alembic.
- **Impact:** Production skips `create_all` at startup, so schema and history are unmanaged.
- **Fix:** Forward migrations that tolerate existing tables; add `alembic check` to tests.
- **Verify:** Upgrade an empty database and a copy of production.

### M4 · Medium · `backend/auto/core.py` (`backtest`, `generate`)
- Backtest ignores `kind`; entries fill at next open while live requires price within 0.5% of signal close; session times differ (09:25 vs 09:30); one 70/30 split over 24 combinations; user strategies can be activated untested. Impact: results overstate confidence. Fix: one rule engine for both, walk-forward test, required backtest before activation. Verify: replay the same candles through both and compare signals.

### M5 · Medium · `frontend/src/StockPage.tsx`, `StockSearch.tsx`, `Overview.tsx`
- "Last" price is the latest candle close, refreshed every 30 s; no quote call. Search needs Enter and gives no live suggestions. Overview P&L covers only bot exits and ignores open-position P&L. Fix in Phases 4-5. Verify against broker screens.

### M6 · Medium · `backend/main.py:32-42`
- Startup marks Upstox approvals `SUBMISSION_UNKNOWN` with `CHECK_UPSTOX_BEFORE_RETRY` regardless of broker. Remove with Upstox or scope it.

### L1 · Low
- Lint: 4 React hook warnings. No favicon content (`public/favicon.svg` is empty). Backtest entry-bar stop/target is not checked (noted in the code).

## 6. Suspected bugs (need runtime evidence)

| ID | Severity | Where | Hypothesis | How to confirm |
|---|---|---|---|---|
| S1 | High | `broker.py:22` | Order statuses such as "open pending" are not in the active set, so a healthy stop may be treated as unconfirmed | Capture real order-book rows |
| S2 | High | `broker.py` stop-limit and `ordertag` | Payload shapes are gated as unconfirmed by the code itself | Written confirmation, then a supervised 1-share test |
| S3 | Medium | `angelone.py` | Backend and worker logins may invalidate each other | Log both sessions over a day |
| S4 | Medium | `frontend/nginx.conf` | nginx resolves `backend` once; recreating only the backend may give 502 | Recreate backend, request `/api` |
| S5 | Medium | `auto/core.fetch` | 0.4 s spacing (2.5/s) may exceed the candle limit; published figures differ (2/s or 3/s) | Log 403 responses |
| S6 | Medium | `/api/auto/generate` | Long synchronous request may time out behind proxies | Time it on the VM |
| S7 | Low | `market_feed.py` | Illiquid symbols may exceed the 5 s freshness rule | Log tick ages |

## 7. Missing implementations

- Application accounts, roles, sessions, per-user data and broker connections.
- Manual Angel One trading: preview, confirm, place, modify, cancel, square-off, partial exit.
- The three modes (Disabled, Manual, Automated) as a server-side setting.
- Backend-to-browser streaming; server quote cache; index quotes (NIFTY 50, SENSEX, BANK NIFTY).
- Watchlist, recently viewed, market movers, portfolio/holdings, order timeline.
- Token refresh, logout, holdings, margin calculator, order modification in the client.
- Chart signal, stop and target lines; RSI pane (RSI is text only).
- Short selling (disabled by design; bearish signals are information only).
- Audit log, metrics, uptime monitoring, backups, CI/CD, secret store.

## 8. Security findings

No hardcoded credential was found by pattern scan of the ZIP (no `.git` history was
included, so history was not scanned). No known vulnerable Python or npm dependency was
reported by `pip-audit` / `npm audit`.

| ID | Sev | Path | Evidence / impact | Fix | Verify |
|---|---|---|---|---|---|
| SEC1 | Critical for multi-user | `angelone_routes.py:37` | One token controls funds and trading; no identity | Accounts, roles, ownership checks | Cross-user access tests |
| SEC2 | High | all auth routes | No rate limit or lockout on a public sign-in | Limit per IP and account | 429 after N failures |
| SEC3 | High | `App.tsx:13,29`; `AngelOnePanel.tsx` | Master secret kept in `sessionStorage` and shown in a field; any XSS takes it | HttpOnly Secure SameSite cookie, CSRF token | Script cannot read session |
| SEC4 | High | `.env` | PIN and TOTP secret stored together in plaintext, which defeats the second factor | Owner-only mode: Key Vault with managed identity. Others: never collect | File and env inspection |
| SEC5 | Medium | `Caddyfile`, `nginx.conf` | No HSTS, CSP, frame or referrer headers | Add headers | Header scan |
| SEC6 | Medium | `/api/*/status`, `/health` | Anonymous callers learn broker configuration and mode | Require session; minimal health | Anonymous test |
| SEC7 | Medium | routes | No audit trail of who stopped, activated or connected | Append-only audit table | Test records |
| SEC8 | Medium | `alerts.py` | Any warning text goes to Telegram | Allow-list messages | Review samples |
| SEC9 | Low | `angelone.get_profile` | Refresh token sent as a query parameter (the official SDK does likewise) | Never log URLs | Log inspection |
| SEC10 | Low | `deploy/azure/main.bicep` | SSH limited to one /32 (good). Live VM rules not inspected | Check the portal | NSG review |

## 9. Paper-trading dependency map

```
main.py ----------------> paper_trading.persistence_models, execution_ledger_models
api/routes.py ----------> atomic_execution, repository, safety_lock, market_data.simulator
api/state.py -----------> ledger_reconciliation, repository
api/upstox_routes.py ---> market_data_validator
api/research_routes.py -> upstox_candle_provider
brokers/upstox.py ------> market_data_validator, upstox_candle_provider
```

| Files | Action in Phase 2 |
|---|---|
| `api/routes.py`, `api/state.py` | Delete. Rebuild account/positions/orders on Angel One in Phases 7 and 9. Update `services/api.ts` callers and `test_api_auth.py`, `test_persistent_dashboard.py`, `test_trading_api.py` |
| `market_data/simulator.py` | Move to `tests/` |
| `paper_trading/` 15 unreachable modules | Delete with their tests |
| `atomic_execution`, `repository`, `safety_lock`, `ledger_reconciliation`, `recovery`, `persistence_models`, `execution_ledger_models` | Delete after the routes. Port the ideas (atomic writes, safety lock, reconciliation), not the code |
| `market_data_validator.py`, `upstox_candle_provider.py` | Useful validation: move to `market_data/` if Upstox stays; otherwise delete with Upstox |
| `trading_worker/*` importing paper | Unreachable: delete after checking tests |
| `trading_worker/persistent_cycle_guard.py`, `cycle_state_models.py` | **Keep**: the live worker uses the lease |
| `trading_mode="PAPER"` in config, compose, `.env.example`, `setup_auto.py` | Replace with `DISABLED`/`MANUAL`/`AUTO`; default `DISABLED` |
| `UpstoxPanel.tsx`, `ResearchPanel.tsx` | Delete (not rendered) |
| Paper database tables | Keep data; do not rewrite old migrations. Back up, then drop in a new migration only with your approval |

43 test files import paper modules. Keep fakes such as `FakeOrderBroker`: they are test
doubles, not a product feature. Preserve `indicators/`, `backtesting/`, `market_regime/`,
`strategies/`, `risk_management/engine.py`.

Decision needed: remove Upstox too? Your brief names only Angel One; removal is recommended.

## 10. Angel One integration status

| Capability | Status | Note |
|---|---|---|
| Login (client code, PIN, TOTP) | Implemented, unit tested | Never run live in this audit |
| Publisher-login redirect | Missing | Documented by Angel One |
| Token refresh / logout | Missing | |
| Historical candles | Implemented | |
| WebSocket market data | Worker only | SnapQuote, NSE cash; no reconnect |
| Instrument mapping | Implemented | Exact `-EQ` match, daily cached scrip master |
| Place limit / stop-limit | Implemented, gated, unverified | |
| Modify order | Missing | |
| Cancel order | Implemented, unverified | |
| Order status | Order book polling only | SDK offers an order-update socket; not used |
| Positions, funds | Implemented | |
| Holdings | Missing | |
| Margin | Cash only | |
| Error handling | Weak (H4) | |

**Published rules checked (secondary or indexed copies where noted):**
- [Angel One notice](https://www.angelone.in/news/market-updates/what-s-changing-in-angel-one-s-smartapi-access-from-april-1-2026): order APIs need a registered static IP since 1 April 2026; market and IOC orders are prohibited for algos; one static IP maps to one client (family sharing by written request); up to 10 orders/s needs no algo registration; self-built logic may be self-hosted, other providers must be empanelled and hosted on broker servers; black-box providers need Research Analyst registration.
- [SmartAPI docs, older indexed copy](https://smartapi.angelbroking.com/docs): session until midnight; order limit 9/s; order book, positions, search 1/s.
- [SmartAPI docs index](https://smartapi.angelone.in/docs): publisher-login returns `auth_token` and `feed_token` to a redirect URL. The page itself refused direct fetching.

Re-verify all limits in the live portal before coding against them.

## 11. Live-data pipeline

```
Angel One --WebSocket--> live-trader only (not forwarded anywhere)
Angel One --REST-------> FastAPI --on request--> React polls: Overview 10 s,
                                                 charts 30 s, scans on click
```

**Confirmed causes of stale prices:** no WebSocket or SSE endpoint; no quote cache; stock
page never requests LTP; 30 s polling; session lost on restart with no auto-login on chart
routes (H3); failed refreshes keep old candles on screen with only a message; no age or
stale indicator; Overview has no market prices at all.

**Needs runtime logs:** midnight token invalidation, rate-limit 403s, browser tab timer
throttling, VM or container restarts.

**Target design:** one feed service subscribes once, normalises ticks into a cache with
exchange timestamps, and pushes to browsers over SSE or WebSocket with heartbeat,
reconnect and a visible "stale since" state.

## 11a. Intermittent request failures

| File / function | Evidence | Likely cause | Fix | Verify |
|---|---|---|---|---|
| `angelone._request_json` | 10 s timeout, no retry | Broker slowness | Bounded read retry | Fault mock |
| `auto/core.fetch` | 15+ sequential calls, no shared limiter | Rate limit (S5) | Limiter and cache | Log codes |
| `angelone.login` | See M2 | Login race | Single-flight | Concurrency test |
| `connect_angelone` | M1 | Event loop blocked | Non-blocking | Load test |
| `broker.resolve_instruments` | Large download; shared `.tmp` name | Concurrent first requests of the day | File lock, prefetch | Parallel test |
| `StockPage.load` | Search (1/s) before candles | Rate limit on fast navigation | Server symbol table | Click test |
| `nginx.conf` | S4 | Stale upstream | Resolver or restart together | Recreate test |
| SQLite | Two processes, default journal mode | Lock errors (SUSPECTED) | WAL and busy timeout, or PostgreSQL | Concurrent write test |

## 12. Authentication recommendations

**Current:** a static bearer token from `APP_ADMIN_TOKEN`, compared in constant time
(good), entered in the browser and stored in `sessionStorage`. Not hardcoded. No users,
expiry, revocation or data isolation.

**Application login:** email plus Argon2id password (or an external identity provider),
TOTP MFA required for trading, server-side sessions in HttpOnly Secure SameSite cookies,
CSRF protection, rate limiting, roles, recovery, audit log.

**Broker connection:** your preferred Client ID + PIN + TOTP form is technically what
`loginByPassword` accepts, and is reasonable only for **your own** account. For other
people I found no evidence it is permitted, and recommend against it: use the
publisher-login redirect so this application never sees a PIN or TOTP. Encrypt tokens with
a Key Vault-held key; never store PIN or TOTP secret for other users. Sessions end at
midnight, so each user reconnects daily and unattended automation stops until they do.
Get Angel One's written answer on multi-user use; I did not review their API terms.

## 13. Trading-engine recommendations

| Safeguard | Present? | Gap |
|---|---|---|
| Duplicate order prevention | Partial | Persisted intent and tag; manual orders need idempotency keys |
| Daily loss limit | Yes | Bot trades only; exit blocked by C1 |
| Max exposure / value | Yes | |
| Max concurrent positions | Fixed at 1 | |
| Available funds | Cash check | No margin or charges API |
| Market hours | Partial | H6; holidays are manual |
| Stale data | Entry yes | Blocks exits (C1) |
| Emergency stop | File based | C1; does not cancel pending entries immediately |
| Partial fills | Handled | A partial fill also halts (H1) |
| Disconnect recovery | No | H2 |
| Restart recovery | Yes | `state.json`; overnight state halts |
| Square-off | 15:00 | C1, C2 |

Recommended order: fix C1/C2; make the database the single order state machine; use the
order-update stream with polling as backup; one execution service for manual and automated
orders; server-side mode and authorisation.

## 14. Frontend recommendations

| Component | Decision |
|---|---|
| `AngelOneChart.tsx` | Reuse; add price lines, signal markers, RSI pane, incremental updates |
| `StockPage.tsx`, `StockSearch.tsx` | Refactor: live quote, stale badge, autocomplete, order ticket |
| `Breakouts.tsx` | Reuse the table; auto-refresh, link symbols |
| `Overview.tsx` | Refactor into index ticker, movers, watchlist, positions, signals, mode |
| `AutoPanel.tsx`, `AngelOnePanel.tsx` | Replace with focused components |
| `App.tsx` | Replace hash list with a router and auth guard |
| `services/api.ts` | Make it the only API client; drop duplicate `fetch` helpers |

Use one dark theme built on design tokens, mobile first. Do not copy Groww branding.
No browser test was run.

## 15. Azure findings

Evidence in the repository: one Ubuntu VM (`Standard_B2s` default), static Standard
public IP, NSG with SSH from one address plus 80/443, cloud-init installing Docker, and
Compose. **The deployed resources were not accessed.**

| Area | Finding | Sev | Fix / verify |
|---|---|---|---|
| Worker | Only starts with `--profile live` | Info | `docker compose ps` |
| Database | SQLite on one disk, no backup | High | Scheduled backup and restore drill |
| Secrets | Plaintext `.env` on VM | High | Key Vault + managed identity |
| Restart | `unless-stopped`; health checks for backend and web; none for worker | Medium | Heartbeat check |
| Logs | Container logs; only worker is size capped | Medium | Rotation, central logs, alerts |
| CI/CD | None; manual `git pull` and rebuild on the VM | Medium | Tests and image build in GitHub Actions; rollback by tag |
| Scaling | Single instance by design | Info | Keep; two workers would be unsafe |
| Static IP | Required by broker | Info | Confirm registered IP equals VM IP |

## 16. Test coverage

Run in this audit: `pytest` **384 passed**; `npm run build` succeeded; `oxlint` 0 errors,
4 warnings; `alembic upgrade head` succeeded; `alembic check` **failed** (M3).
Not run: Docker build, browser tests, any broker call.

| Area | Existing | Missing |
|---|---|---|
| Unit | Strong, much of it for dead code | Core auto module is thin |
| Auth | `test_api_auth.py` | Accounts, sessions, isolation, rate limit |
| Market data | Parser, staleness, validator | Reconnect, caching |
| WebSocket | Parser only | Lifecycle and soak |
| Engine | Gates, fills, recovery | Fault injection in exits (C1, C2), halts, rate limits, holidays |
| Order state | Partial | Full transition table |
| Integration / contract | None with recorded broker responses | Recorded, sanitised fixtures |
| Frontend | None | Component and end-to-end |
| Security | Minimal | Headers, CSRF, authorisation matrix |

## 17. Implementation roadmap

Your sequence works with three changes: engine safety moves into Phase 2; live data and
session management precede the redesign; manual trading is proven before automation.

| Phase | Content | Exit criterion |
|---|---|---|
| 2 | Safety fixes, paper removal, migrations, cleanup | Section 19 |
| 3 | Accounts and broker connections (after decision B1) | Isolation tests pass |
| 4 | Session manager, limiter, feed service, streaming | One-day soak without stale data |
| 5 | Redesign | Mobile and desktop checks |
| 6 | Charts and signals | Backtest and live signals match |
| 7 | Manual trading, order state machine | Supervised 1-share test you approve |
| 8 | Automation | Weeks of supervised small-size running |
| 9 | Portfolio and analytics | Matches broker statements |
| 10 | Azure hardening, CI/CD, backups | Restore and rollback drills |
| 11 | Final verification | Checklist signed off |

Start backups and logging in Phase 2 rather than waiting for Phase 10.

## 18. Risks and blockers

- **B1, blocker: multi-user order placement.** One static IP maps to one client, and offering algos to others requires exchange empanelment and broker hosting. Choose: (a) your own account only (recommended; family accounts only with Angel One's written approval), (b) multi-user viewing without orders, after checking whether sharing signals needs Research Analyst registration, or (c) become an empanelled provider. This is not legal advice.
- **No sandbox found** for SmartAPI (third-party statement). Removing paper trading means final verification uses real money; use fakes first, then a supervised 1-share test.
- Schema confirmations (S2) are needed before live stops or order tags.
- Daily broker login limits unattended operation for any non-owner.
- Profitability is unproven; no result in this repository demonstrates an edge.

## 19. Exact Phase 2 scope

**In scope**
1. Fix C1, C2, H1 (halt visibility and controlled resume), H2 reconnect, H6, with failing tests first.
2. Default to `DISABLED`: a fresh deployment places no order (H8).
3. Delete `routes.py`, `state.py`, paper modules, simulator, unused panels and their tests, following section 9. Keep the cycle guard.
4. Replace `PAPER`/`LIVE` with `DISABLED`/`MANUAL`/`AUTO`; `MANUAL` places nothing until Phase 7.
5. Alembic migrations for missing tables (M3); back up before any upgrade.
6. Remove debug text files and backups.
7. Update README, compose, `.env.example`, handover.

**Out of scope:** accounts, streaming to browser, redesign, manual order UI, Upstox
removal unless you approve it.

**Acceptance:** all remaining tests pass; new fault tests pass; `alembic check` clean;
frontend builds; no import of `paper_trading`; no real order sent.
