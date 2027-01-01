# HMM Regime Trader (India, Angel One): master build prompt

Revision 2 (2027-01-01). **[PDF]** = restored from the 9-phase regime-trader PDF.
**[NEW]** = added after checking the code. Where a tagged line is more specific than
older text, the tagged line applies.

## 0. How you work (read first, every session)

You are continuing my existing project, `autonomous-ai-trading`
(https://github.com/NithilShriyan/autonomous-ai-trading). It may be worked on from
different Claude accounts with limited tokens. **The repository is the only memory.**

1. If `docs/HMM_BUILD_PROMPT.md` is missing or older than this prompt, save this whole
   prompt there unchanged.
2. Read `PROJECT_HANDOVER.md`, then only the spec sections and code files the current
   phase needs. Do not read `project_structure.txt` or the `*_context.txt`,
   `*_report.txt`, `*_error.txt` files.
3. Check that the handover matches the code and `git log`. The code wins.
4. Do **one phase** (or one unfinished part of it), then stop.
5. Commit after each working step on a branch `phase-N`. Push if you have access; if
   not, give me a ZIP.
6. Update `PROJECT_HANDOVER.md` with every commit: phase status, done, next, failing
   tests, open decisions.
7. Keep replies short. No long code in chat.
8. Never place a real order, never enable live flags, never ask for or print
   credentials, never commit `.env`.
9. Do not claim something works unless you ran it. Say what is untested.

**[NEW] Handover differences (this spec wins):** the audit report's "Phase 2" is this
spec's phase 0. Default mode is `DISABLED`, not `MANUAL`. Owner decisions: D1 own
account only; D2 remove Upstox; D3 keep the old tables.

## 1. Goal and decisions

Turn the existing app (FastAPI, React, SQLite, Docker Compose, Azure VM, Angel One
SmartAPI) into an HMM volatility-regime trader for NSE equities. Reuse working code.
Do not add Alpaca.

Flow, one direction only:
**Brain (HMM) → Allocation → Safety (veto) → Broker (Angel One) → Dashboard**
Only Safety may approve an order. The dashboard shows state and sends commands; it
never calculates signals.

- My own account only. Real trading. Long only, never short.
- **Two products, chosen with a selector: DELIVERY and INTRADAY** (section 2).
- Trading mode: `DISABLED` (default) / `MANUAL` / `AUTO`.
- No user-facing paper trading. `--dry-run` is a developer tool.
- Regime is detected on a market proxy (NIFTY 50) and applied to the basket.
- Remove Upstox. Keep old database tables.
- The existing breakout strategy is switched off; one strategy trades the account.

## 2. Delivery / Intraday selector

Dashboard control: **[ Delivery | Intraday ]**, stored on the server, confirmed before
changing, written to an audit log, shown on the top bar.

| | DELIVERY (CNC) | INTRADAY (MIS) |
|---|---|---|
| Bars | daily | 5-minute |
| HMM model | own daily model | own 5-minute model |
| Decision | once a day shortly before close | every completed bar |
| Holding | days to weeks | closed the same day: no new entries after 14:45, square off 15:00 IST |
| Leverage | 1.0x | 1.0x by default; 1.25x only in low volatility if I enable it |
| Stops | overnight protective order (GTT or equivalent) | broker-side stop-limit |

- The selector applies to **new** orders. Open positions keep their own product type
  and stay managed and protected until closed.
- Risk limits and circuit breakers apply to both products **combined**.
- Each product has its own settings, saved model and backtest. `AUTO` is refused for a
  product until I have approved its backtest.
- Delivery: if the decision uses today's unfinished daily bar, the backtest must model
  exactly that; never train on it.
- Intraday: train on at least 6 months of 5-minute bars (fetch in chunks), handle the
  overnight gap so it is not treated as a normal 5-minute return, and filter only on
  completed bars.

## 3. Project structure

Map the PDF design onto the existing `backend/` layout. Extend existing files where
they already do the job.

```
config/settings.yaml, config/credentials.yaml.example
backend/regime/      hmm_engine, regime_strategies, signal_generator, feature_engineering
backend/risk_management/   risk manager, circuit breakers
backend/brokers/, backend/live_trading/   client, order_executor, position_tracker
backend/market_data/       historical + live data
backend/monitoring/        logger, dashboard (terminal), alerts
backend/backtesting/       backtester, performance, stress_test
frontend/                  web dashboard
tests/: test_hmm, test_look_ahead, test_strategies, test_risk, test_orders
main.py (entry point), requirements.txt, .env.example, README.md
```

Add to requirements: `hmmlearn, pandas, numpy, scipy, ta, scikit-learn, pyyaml,
python-dotenv, websocket-client, schedule, rich` (keep what the app already uses).
`.env` and `credentials.yaml` are gitignored. Credentials come from the environment
only. `.env.example` lists `ANGELONE_API_KEY`, `ANGELONE_CLIENT_CODE`, `ANGELONE_PIN`,
`ANGELONE_TOTP_SECRET` (empty) and live flags off. For any new module, write the
skeleton first (imports, stubs, type hints, docstrings), then implement it.

`settings.yaml` sections, documented: broker (product, symbols, timeframe), hmm
(n_candidates 3-7, n_init 10, covariance_type full, min_train_bars, stability_bars 3,
flicker_window 20, flicker_threshold 4, min_confidence 0.55), strategy (allocations,
leverage), risk (limits, circuit breakers), backtest (windows, slippage, capital),
monitoring. Ship complete, documented, safe defaults (`AUTO` off). Symbols are NSE
instruments affordable for my capital.

**[PDF] Required `settings.yaml` defaults**
- hmm: `min_train_bars: 504`
- strategy: `low_vol_allocation 0.95, mid_vol_allocation_trend 0.95,
  mid_vol_allocation_no_trend 0.60, high_vol_allocation 0.60, low_vol_leverage 1.25,
  rebalance_threshold 0.10, uncertainty_size_mult 0.50`
- risk: `max_risk_per_trade 0.01, max_exposure 0.80, max_leverage 1.25,
  max_single_position 0.15, max_concurrent 5, max_daily_trades 20, daily_dd_reduce 0.02,
  daily_dd_halt 0.03, weekly_dd_reduce 0.05, weekly_dd_halt 0.07, max_dd_from_peak 0.10`
- backtest: `slippage_pct 0.0005, initial_capital` (my real capital), `train_window 504,
  test_window 126, step_size 126, risk_free_rate` (current 91-day T-bill yield; check it,
  do not copy the PDF's US figure)
- monitoring: `dashboard_refresh_seconds 5, alert_rate_limit_minutes 15`

**[NEW] Repository fixes (phase 1)**
- `.gitignore` does not cover `config/credentials.yaml`. Add it, and model files
  (`*.pkl`). Keep credentials out of the Docker image through `.dockerignore`.
- `backend.Dockerfile` copies only `backend/` and `migrations/`. Add `config/` and
  `main.py`, and update the compose `live-trader` command.

## 4. Brain: HMM engine

Philosophy: the HMM is a **volatility classifier** (calm / moderate / turbulent). It
does not predict direction.

- `hmmlearn.GaussianHMM`, full covariance, states 3 to 7, 10 initialisations each.
  BIC = −2·logL + n_params·log(n_samples); lowest wins. Log every score, likelihood and
  convergence.
- Features from OHLCV as pure functions: log returns 1/5/20; realised volatility and
  volatility ratio; normalised volume and volume trend; ADX and SMA slope; RSI z-score
  and distance from SMA200; ROC 10/20; normalised ATR. Standardise all with 252-bar
  rolling z-scores.
- Delivery: at least 504 usable daily bars after warm-up. Expanding-window retrain;
  retrain when the model is more than 7 days old. Save model plus metadata.
- **No look-ahead (most important).** Never use `model.predict()` or `predict_proba()`.
  Implement `predict_regime_filtered(features_up_to_now)` with the forward algorithm
  only: alpha0 = startprob × emission(obs0); alpha_t = (alpha_t−1 · transmat) ×
  emission(obs_t); normalise each step in log space; cache the previous alpha.
  Mandatory test: regime at T is identical for data[0:T] and data[0:T+100].
- Stability filter: confirm a change after 3 bars; size −25% in transition; track
  flicker rate over 20 bars; above 4 changes force uncertainty.
- Methods: predict_regime_proba (filtered), get_regime_stability,
  get_transition_matrix, detect_regime_change, get_regime_flicker_rate, is_flickering.
  Dataclasses RegimeInfo and RegimeState. Log changes as WARNING, confirmations as INFO.
- Labels: sort states by mean return, ascending. Display only.
  3: BEAR, NEUTRAL, BULL. 4: CRASH, BEAR, BULL, EUPHORIA.
  5: CRASH, BEAR, NEUTRAL, BULL, EUPHORIA.
  6: CRASH, STRONG_BEAR, WEAK_BEAR, WEAK_BULL, STRONG_BULL, EUPHORIA.
  7: as 6 with NEUTRAL in the middle.

**[PDF] Feature periods:** realised volatility 20; volatility ratio 5/20; volume z-score
against 50-bar mean; volume trend = slope of 10-bar SMA; ADX 14; slope of SMA50; RSI 14;
distance from SMA200 in %; ATR 14 / close.

**[PDF] Dataclass fields**
- RegimeInfo: regime_id, regime_name, expected_return, expected_volatility,
  recommended_strategy_type, max_leverage_allowed, max_position_size_pct,
  min_confidence_to_act.
- RegimeState: label, state_id, probability, state_probabilities, timestamp,
  is_confirmed, consecutive_bars.

**[NEW] Points the design leaves open**
- Volume: an index does not trade, so NIFTY 50 candles may carry zero volume. Check the
  Angel One data first. If zero, take the two volume features from the NIFTYBEES ETF. A
  constant column makes the z-score divide by zero.
- Model size: 14 features with full covariance means 365 parameters at 3 states and 881
  at 7, against 504 training rows. Keep the design, but set `min_covar`, log n_params and
  bars per state, and reject a candidate that fails to converge, has a covariance that is
  not positive definite, or has a state with fewer than 28 bars. If all fail, stop and
  tell me.
- Warm-up: SMA200 plus the 252-bar z-score uses about 450 daily bars before the first
  usable row. One 504/126 window needs about 1,080 bars. Fetch at least 8 years for
  several walk-forward windows.
- expected_return and expected_volatility come from raw (not standardised) returns of the
  training bars, weighted by state probability.
- After every retrain, reset the cached alpha and call `update_regime_infos`.
- The look-ahead test must compute features separately on the short and long data, then
  compare features, probabilities and regime.

## 5. Allocation

Edge comes from avoiding large drawdowns by sizing on volatility. Sort states by
**expected volatility** (ignore labels). position = rank/(n−1).

| Strategy class | When | Target | Stop |
|---|---|---|---|
| LowVolBullStrategy | position ≤ 0.33 | 95%, 1.25x only if enabled | max(price − 3 ATR, EMA50 − 0.5 ATR) |
| MidVolCautiousStrategy | between | above EMA50 95%, else 60%; 1.0x | EMA50 − 0.5 ATR |
| HighVolDefensiveStrategy | position ≥ 0.67 | 60%, 1.0x | EMA50 − 1.0 ATR |

- A stop at or above the current price is invalid: use price − 2 ATR.
- Confidence must be ≥ 0.55. Uncertain: halve size, force 1.0x.
- Rebalance only if target differs by more than 10%.
- Provide StrategyOrchestrator, Signal dataclass, LABEL_TO_STRATEGY dict and
  backward-compatible aliases.

**[PDF] Interfaces**
- `BaseStrategy.generate_signal(symbol, bars, regime_state) -> Optional[Signal]`
- `StrategyOrchestrator(config, regime_infos)`, with
  `generate_signals(symbols, bars, regime_state, is_flickering)` and
  `update_regime_infos(regime_infos)`
- Signal: symbol, direction (LONG or FLAT), confidence, entry_price, stop_loss,
  take_profit (optional), position_size_pct, leverage, regime_id, regime_name,
  regime_probability, timestamp, reasoning, strategy_name, metadata
- Uncertain = confidence below 0.55 **or** flickering. Append
  `[UNCERTAINTY — size halved]` to reasoning.

## 6. Safety (independent of the HMM, absolute veto)

- Classes: RiskManager, RiskDecision (approved / modified / rejected), PortfolioState,
  CircuitBreaker.
- Max exposure 80%, single name 15%, sector 30%, 5 concurrent positions, 20 orders a
  day, leverage 1.25x absolute ceiling. **Caps override allocation targets; show both.**
- Size = (portfolio × 1%) / |entry − stop|. Mandatory stop. Gap risk assumed 3x for
  overnight positions.
- Circuit breakers on actual P&L: daily 2% reduce / 3% halt; weekly 5% / 7%; from peak
  10% halt and write a lock file only I can clear.
- Force 1.0x on uncertainty, active breaker or flicker.
- Validate every order. Correlation above 0.70 reduce, above 0.85 reject.
- Stops only tighten. Exits and emergency stop must work when the price feed is dead.

**[PDF] Exact limits**
- Daily loss above 2%: all sizes −50% for the rest of the day. Above 3%: **close all
  positions** and halt for the day.
- Weekly loss above 5%: sizes −50% for the rest of the week. Above 7%: **close all** and
  halt for the week.
- From peak above 10%: halt all trading and write `trading_halted.lock`.
- Log each trigger with breaker type, drawdown, equity, positions closed and HMM regime.
- Also force 1.0x when **3 or more positions are open**.
- Size is capped by the regime maximum, then 15%. Skip positions below
  `min_position_inr` (I set the value; the PDF used $100).
- Overnight size = min(normal size, size at which a 3x stop gap loses 2% of portfolio).
- Reject if: not tradable, not enough buying power, **bid-ask spread 0.5% or more**, or
  **same symbol and direction within 60 seconds**. Log a structured reason.
- Correlation uses a **60-day** rolling window: above 0.70 size −50%, above 0.85 reject.
- RiskDecision: approved, modified_signal, rejection_reason, modifications.
- PortfolioState: equity, cash, buying_power, positions, daily and weekly P&L, peak
  equity, drawdown, circuit_breaker_status, flicker_rate.
- CircuitBreaker: check, update(pnl), reset_daily, reset_weekly, get_history.

**[NEW]** The sector limit needs a symbol-to-sector table in config.

## 7. Broker: Angel One

Re-verify current SEBI and SmartAPI rules from official pages before writing order code.

- Client: account, funds (buying power), holdings, positions, order history, market
  status, margin; health check; exponential-backoff reconnect; session renewal. Live
  orders need an explicit confirmation phrase.
- Orders: LIMIT at ±0.1% of price; cancel after 30 s; optionally one re-priced limit
  retry. **No market or IOC orders.** Methods: submit_order, submit_bracket_order
  (entry + stop + target, using what Angel One supports), modify_stop (tighten only),
  cancel_order, close_position, close_all_positions.
- Unique trade_id links signal → risk decision → order → fill. Persist intent before
  sending; never retry an ambiguous order.
- Position tracker: fill notifications over WebSocket (poll as backup); update
  PortfolioState and CircuitBreaker on every fill; per position: entry time and price,
  current price, unrealised P&L, stop, holding period, regime at entry, product.
  Reconcile with Angel One on startup.
- Market data: get_historical_bars, subscribe_bars, subscribe_quotes, latest
  bar/quote/snapshot; handle weekends, NSE holidays and halts.
- Registered static IP, order rate limits, IST everywhere. Verify holdings, T+1,
  and sell authorisation (DDPI/TPIN). Include brokerage, taxes and DP charges.

**[PDF]** Position tracker also stores the current regime beside the regime at entry.

**[NEW] Eligibility check (do before phase 5):** a circular from NSE dated 20 November
2026, as reported by Angel One, limits static-IP API access to "tech-savvy retail
investors" running their own algorithms, with a signed undertaking. Confirm with me that
this is done. Use for my own account only.

## 8. Main loop

- Startup: load config, connect, verify account; check market hours; load or train the
  models; initialise risk from the live portfolio; sync positions; recover from
  `state_snapshot.json`; start feeds; log "System online".
- Loop per completed bar: features → filtered HMM → stability → flicker →
  StrategyOrchestrator → risk_manager.validate_signal() → orders → trailing stops →
  circuit breakers → dashboard → weekly retrain.
- Shutdown (SIGINT/SIGTERM): close WebSockets, do **not** close positions (stops stay),
  save snapshot, log equity and positions. Intraday positions with the worker down must
  raise a critical alert.
- Errors: broker API 3 retries with backoff (reads only, never ambiguous orders); HMM
  error holds the current regime; feed drop pauses new signals and keeps stops;
  unhandled: log traceback, save state, alert.
- CLI: `--dry-run`, `--backtest`, `--train-only`, `--stress-test`, `--compare`,
  `--dashboard`, and `--product delivery|intraday`.

## 9. Monitoring

- Structured JSON logs, rotating 10 MB, kept 30 days: main.log, trades.log, alerts.log,
  regime.log. Each entry: timestamp, regime, probability, equity, positions, daily_pnl.
- Alerts: regime change, circuit breaker, large P&L, feed down, API lost, HMM
  retrained, flicker exceeded. Console and log; email, webhook and Telegram optional.
  Max one per event type per 15 minutes.
- Terminal dashboard (`rich`, refresh 5 s, coloured risk bars): regime (label,
  probability, stability, flicker), portfolio, positions, recent signals, risk status,
  system (data, API, model age, mode, product). Risk status shows daily and peak
  drawdown with green checks when within limits.

## 10. Web dashboard (default page, auto-refresh, mobile friendly)

1. Top bar: **detected regime** (large, coloured), confidence, market open/closed,
   Delivery/Intraday selector, trading mode, worker heartbeat, data age, emergency stop.
2. Cards: portfolio value, buying power, day P&L, drawdown, open positions, allocation,
   leverage.
3. Regime over time, and regime distribution.
4. HMM learned regimes: id, label, E[return], E[volatility], strategy tier, share of
   time, current probability.
5. Allocation strategy: tier, target, allowed after safety, actual.
6. Risk controls: **Control | Current | Limit | Status**.
7. Positions: symbol, side, product, quantity, average, LTP, P&L, stop, hold time,
   regime at entry.
8. Signal feed: **Date | Symbol | Action | Regime | Confidence | Allocation | Leverage |
   Product | Safety result and reason**.

Colours: CRASH dark red, BEAR orange-red, NEUTRAL amber-grey, BULL green, EUPHORIA
purple; variants use shades. Always show the label text. Never show sample values; show
"no data" or "stale since".

## 11. Backtest, tests, documentation

- Walk-forward, allocation based (not trade-entry tracking): train 504 daily bars, test
  126, step 126 (intraday: equivalent rolling windows of sessions). Per window: train
  with BIC, rank volatility, walk test bars one by one with the filtered HMM only.
- equity = cash + shares × price; target_shares = int(equity × target / price).
  Rebalance on >10% change. Slippage 0.05%, 1-bar fill delay, Indian charges.
- Metrics: total return, CAGR, Sharpe, Sortino, Calmar, max drawdown, regime table,
  confidence buckets, worst case. Benchmarks: buy-and-hold, SMA200, random.
- Stress: Monte Carlo crash injection, gap risk, regime misclassification.
- Tests: end-to-end dry run; look-ahead (backtest identical with different end dates);
  risk stress (extreme capped, rapid-fire blocked, no-stop rejected); broker order,
  modify stop, cancel and clean state against a fake broker; kill and restart with no
  double entry; product switch with open positions.
- README: philosophy ("risk management over signal generation"), architecture diagram,
  6-step quick start, CLI reference, configuration guide, FAQ (forward algorithm, BIC,
  rejected trades, enabling live trading), disclaimer.

**[PDF] Backtest details**
- Fill: signal on bar N, rebalance at the **open of bar N+1**. Above 1.0x, cash goes
  negative (margin); equity = cash + shares × price still holds.
- Core metrics also include: max drawdown duration, win rate, average win and loss,
  profit factor, total trades, average holding period.
- Regime table: regime, % time in, return contribution, average trade P&L, win rate,
  Sharpe.
- Confidence buckets (<50, 50-60, 60-70, 70%+): trades, Sharpe, win rate, average P&L.
- Random benchmark: same change frequency and risk rules, 100 seeds, mean and std.
- Worst case: worst day, week and month; max consecutive losses; longest underwater.
- Write `equity_curve.csv, trade_log.csv, regime_history.csv, benchmark_comparison.csv`.
- Crash test: −5% to −15% gaps at 10 random points, 100 Monte Carlo runs; mean max loss,
  worst case, % where a breaker fired. Gap test: 2-5x ATR overnight gaps; expected
  against actual loss. Misclassification: shuffle the state-to-strategy mapping.
- CLI: `python main.py --backtest --symbols <list> --start <date> --end <date>
  [--compare]` and `python main.py --stress-test`.

**[NEW]** Report results twice: raw strategy targets, and after the section 6 caps and
circuit breakers. Only the second shows what would really trade.

## 12. Phases (each ends with tests passing and handover updated)

| # | Work | Done when |
|---|---|---|
| 0 | Fix `PHASE_1_AUDIT_REPORT.md` items C1, C2, H1, H2, H6, H8 with failing tests first. Default `DISABLED`. Remove Upstox, paper code, debug clutter | Fault tests pass; fresh deploy places no order |
| 1 | Structure, settings, migrations, data store, feature engineering | Features are causal; `alembic check` clean |
| 2 | HMM engine (section 4), both products | Look-ahead tests pass |
| 3 | Allocation and backtests (sections 5, 11), delivery and intraday separately | Reports written. **Stop: I approve each product** |
| 4 | Safety layer (section 6) | Bad orders rejected |
| 5 | Angel One (section 7), both products | Passes against fake broker and recorded responses |
| 6 | Main loop, recovery, logs, alerts (sections 8, 9) | Dry run end to end; no duplicate after restart |
| 7 | API, web dashboard, selector (sections 2, 10) | Build passes; desktop and phone screenshots shown |
| 8 | Azure VM: Compose, HTTPS, secrets, backups, health checks, GitHub Actions, README | Step-by-step deploy and rollback guide |
| 9 | Dry run on the VM 2 to 4 weeks, then a supervised 1-share test per product | I approve each step |

## [NEW] Open decisions: ask me, never choose silently
1. Before phase 3: 5 positions × 15% caps investment at 75%, so the 95% target and 1.25x
   are never reached. Keep the caps, or change them?
2. Before phase 3: `.env.example` has `INITIAL_CAPITAL=5000`. At that size 15% is ₹750
   and 1% risk is ₹50, and fixed charges weigh heavily. What capital and which symbols?
3. Before phase 3: delivery decides shortly before close (section 2), but the backtest
   fills at the next open. Either decide after close and trade next session, or model the
   pre-close decision and fill.

## 13. Start now
Find the current phase in `PROJECT_HANDOVER.md` (no HMM phase yet means phase 0). Tell
me in a few lines what you will do, then do it.
