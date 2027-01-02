# Phase 3 portfolio risk controls

The offline portfolio backtester applies risk checks to the combined simulated
portfolio, not isolated per-symbol accounts. One cash balance, equity curve, exposure
calculation, daily/weekly baseline, peak equity, and breaker state are shared by every
symbol.

## Entry sizing and exposure

For a proposed entry, the engine caps target allocation by `max_single_position`,
`max_exposure`, available capital, and the risk-per-trade budget calculated from the
entry and stop prices. Costs and slippage are included in sizing and simulated fills.
When daily or weekly loss reaches the configured reduce threshold, proposed allocation
is reduced. The configurable rebalancing mode is either a percentage-point deviation
or a relative deviation; defaults explicitly select percentage points.

## Circuit breakers

- Daily loss compares portfolio equity with the prior observed equity at the start of
  the IST calendar day.
- Weekly loss uses the prior observed equity at the start of the ISO week.
- Peak drawdown uses the highest observed combined portfolio equity.
- A triggered breaker blocks new entries across symbols. `CLOSE_ALL` schedules
  liquidation at the next available bar open; `KEEP_POSITIONS` leaves existing
  positions open while blocking new entries. The event records timestamp, reason,
  drawdown, equity, daily and weekly P&L, held symbols, and policy.
- Daily and weekly halts reset at the next configured period boundary. A peak halt
  persists for the remainder of a backtest.

Stops are checked against the next bar's open for gaps and against the bar low for
intrabar touches. Stops only tighten when a subsequent signal proposes a higher stop.
Mandatory intraday square-off takes priority over ordinary signals.

## Limits

These are research-simulator controls, not the independent live Safety layer. The
portfolio backtester does not implement sector aggregation or rolling cross-symbol
correlation checks. `CLOSE_ALL` cannot execute between historical observations and is
therefore filled at a subsequent bar open. The randomized benchmark evaluates
breakers at realized exits only; its report documents that approximation. Do not
enable live trading based on these simulations.
