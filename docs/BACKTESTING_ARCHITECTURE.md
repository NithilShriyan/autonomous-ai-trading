# Backtesting architecture

## Execution flow

`backend.backtesting.cli` loads validated data and dispatches to
`PortfolioWalkForwardBacktester`. The engine aligns all symbol and market-proxy
timestamps, computes causal proxy features, trains an HMM only on the preceding
training window, then runs the test window with shared cash and portfolio risk.
Signals are generated from bars available through the current completed candle and
are filled no earlier than the following candle's open. A new HMM fit begins only
after the prior walk-forward window is complete.

The result contains trades, allocation changes, breaker events, filtered-regime
history, equity observations, performance metrics, and a seeded benchmark. The CLI
writes CSV/JSON reports and persists a run record and event rows through SQLAlchemy.
The dataset references include SHA-256 fingerprints and compressed CSV snapshots.
The additive Alembic revision is `c40e6dc3c6a1`.

## Delivery and intraday timing

- `COMPLETED_DAILY_NEXT_OPEN`: use a completed daily observation and schedule a fill
  at the next available session's open.
- `PRE_CLOSE_5M_NEXT_OPEN`: require five-minute bars and the configured pre-close
  completion time; fill at the next available five-minute candle's open.
- Intraday product: use five-minute candles, reject signals whose next-open fill would
  be at or after the IST entry cutoff (14:45 by default), and square off positions at
  15:00 IST. For a candle beginning at 14:55, the completed candle close is the
  configured 15:00 square-off price. Stops and square-off are independent of strategy
  exit signals.

The holiday calendar uses weekdays and explicitly configured `market_holidays`.
Missing candles are not inferred to be exchange holidays.

## Costs and benchmark

Entries and exits use the existing `TradingCostCalculator` for estimated brokerage,
STT, exchange, GST, SEBI, stamp duty, and configured slippage. Costs are applied to
the executed notional and recorded in the trade/rebalance event.

The random benchmark uses reproducible seeds and the same completed entry/exit
opportunity universe as the strategy. It permutes gross trade returns and recalculates
transaction costs using the sized fills. It limits shared cash, exposure, position
size, risk budget, concurrent holdings, daily fills, and realized-equity circuit
breakers. It reports seed count, return distribution, drawdown, win rate, trade count,
skipped opportunities, and trade-count difference. It is not an independent
price-path strategy: it cannot model intratrade mark-to-market, exact emergency
liquidation prices, or opportunities never taken by the evaluated strategy.

## Reproduction

Run the migration before using the database-backed CLI. Preserve the generated
`datasets/` directory together with `walk_forward_report.json`; the DB record stores
configuration, model metadata, fingerprints, and snapshot paths.

```powershell
py -3.12 -m alembic upgrade head
py -3.12 -m backend.backtesting.cli --symbols SBIN-EQ --start 2014-01-01 --end 2022-01-01 --product delivery --data-source synthetic --output-dir backtest_output
```

Synthetic results are for pipeline verification only. Use CSV, Yahoo, or read-only
Angel One history only when data provenance is understood; only broker-sourced data
can be marked verified by the current loader.
