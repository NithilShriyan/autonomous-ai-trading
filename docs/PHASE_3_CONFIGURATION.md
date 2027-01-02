# Phase 3 configuration

All non-secret research settings are validated by
`backend.core.trading_settings.TradingSettings` and loaded from
`config/settings.yaml`. Broker credentials remain environment-only. The configured
mode defaults to `DISABLED`.

## Owner decisions still required

- **Starting capital:** `backtest.initial_capital` is ₹5,000 only as a legacy
  placeholder and `initial_capital_confirmed` is false. Replace it with the intended
  INR research account value and confirm it; the current value is not an approval.
- **Watchlist:** `watchlist` is empty. Add unique `{exchange, symbol, active}` entries.
  Symbols are checked for safe syntax, not against a live exchange master. Active BSE
  instruments use a `.BO` alias for Yahoo/CSV research data when available. The
  current Angel One history provider supports NSE, not BSE.
- **Risk-free rate:** `risk_free_rate` remains null and unconfirmed. Sharpe and
  Sortino values that require it are unavailable rather than using an invented rate.
- **Delivery timing:** the default is completed daily bar then next-session open.
  `PRE_CLOSE_5M_NEXT_OPEN` instead requires `delivery_preclose_cutoff` and five-minute
  data. Confirm the intended model before treating a report as approval-ready.
- **Exchange holidays:** populate `market_holidays` with ISO dates. Weekends are
  handled automatically; no official historical holiday feed is bundled.

## Execution and benchmark settings

`intraday_entry_cutoff` defaults to 14:45 and `intraday_square_off` defaults to 15:00,
both in Asia/Kolkata market time. `rebalance_threshold` defaults to 0.10 and
`rebalance_threshold_mode: percentage_points` means a ten-percentage-point
target/current allocation deviation. Select `relative` explicitly to compare the
deviation relative to current allocation instead.

`random_benchmark_seeds` and `random_benchmark_seed` control the reproducible outcome
permutation. `slippage_pct` configures the cost model. Breaker thresholds and
liquidation behavior are in `risk`; `CLOSE_ALL` and `KEEP_POSITIONS` are distinct
policies.

## Readiness

Backtest reports include blockers and remain `approval_ready: false` unless capital,
watchlist, risk-free rate, delivery model, and broker-verified data requirements are
satisfied. Passing those gates only changes research readiness; it does not enable
live orders.
