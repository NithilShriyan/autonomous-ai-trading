# Phase 3 remediation status

## Scope and safety

This remediation extends the existing HMM, market-data, risk, and backtesting code.
It is a historical-data research and paper-simulation path only. It does not connect
to an authenticated broker account, place an order, or enable live trading. Synthetic,
CSV, and Yahoo data are not broker-verified. No backtest implies profitability.

## Implemented in this worktree

- The public backtest CLI now invokes a synchronized multi-symbol simulator with one
  cash balance, portfolio equity, shared exposure limits, and shared daily, weekly,
  and peak drawdown breakers. It rejects unaligned bars and dates configured as NSE
  holidays or weekends.
- Intraday simulations use five-minute candles and IST. Entries must fill strictly
  before the configured 14:45 cutoff. Every open intraday position is closed at the
  15:00 square-off price, independently of strategy signals or indicator availability.
  The exit reason is `INTRADAY_MANDATORY_SQUARE_OFF`.
- Delivery uses either completed daily candles followed by the next session's open,
  or an explicitly configured five-minute pre-close signal followed by the next
  eligible candle's open.
- Target allocations, actual allocations, share quantities, portfolio value, cash,
  and deviations are recorded. Rebalancing uses a configurable threshold and explicitly
  selects `percentage_points` or `relative` interpretation.
- A causal filtered HMM regime selects a low-, medium-, or high-volatility strategy
  tier. Confidence, stability, selected tier, probabilities, and a fitted-model
  fingerprint are recorded.
- The seeded null benchmark permutes completed trade outcomes across the strategy's
  realized entry/exit opportunities and applies shared cash, exposure, single-name,
  risk-per-trade, concurrency, daily-fill, and realized-equity breaker limits.
  It permutes gross returns and recalculates fees for the sized fills.
- Backtest run and event tables persist the configuration snapshot, market-data
  fingerprints and compressed CSV snapshots, model version, results, trades, regimes,
  allocations, breaker events, benchmark summary, and equity with daily/weekly P&L.

## Explicitly unapproved settings

`config/settings.yaml` leaves the watchlist empty, leaves the risk-free rate unset,
marks the ₹5,000 initial-capital placeholder unconfirmed, and marks the delivery
execution model unconfirmed. Reports remain `approval_ready: false` until the
required values and execution model are confirmed. The CLI refuses to substitute an
implicit symbol for an empty watchlist. Live mode remains `DISABLED`.

`market_holidays` must be supplied as ISO dates. The built-in calendar handles
weekends and configured holidays; it is not an official historical NSE calendar.
Watchlist identifiers are syntax-checked, not verified against a current exchange
instrument master. Active BSE instruments use a `.BO` alias for Yahoo/CSV research
data when available; Angel One historical BSE candles are not supported.

## Remaining limitations and acceptance status

- The random benchmark is a completed-trade outcome-permutation null, not a full
  randomized price-path replay. It cannot reproduce intratrade mark-to-market breaker
  triggers or the exact price of a close-all liquidation; these limitations are
  labeled in its report.
- Historical dataset snapshots and fingerprints support repeatability when retained
  with the backtest record, but they do not guarantee that a remote source will return
  the same data again.
- Live-account state, real Angel One execution, dashboard integration, and deployment
  are outside this remediation and remain unverified. Live trading stays disabled.
- Phase 3 is **not declared complete** until the full suite, migration upgrade/check,
  and any remaining acceptance gaps are reviewed. Validation results must be added
  here only after the corresponding commands have run.
