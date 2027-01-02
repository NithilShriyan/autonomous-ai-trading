# Phase 4 Independent Safety Layer

## Purpose

Phase 4 adds a fail-closed, independent safety validator between strategy
allocation and broker execution. HMM output may modify or inform a signal, but
it cannot approve that signal.

The live trading mode remains `DISABLED` in repository configuration. Phase 4
does not enable Angel One authentication or live order submission.

## Safety controls

The `RiskManagementEngine` validates:

- mandatory stop-loss and stop-only-tightening behavior;
- 80% maximum exposure and 15% maximum single-name exposure;
- 30% sector exposure using `risk.sector_map`;
- 5 concurrent positions and 20 orders per day;
- 1.25x absolute leverage ceiling;
- daily 2% reduction / 3% halt;
- weekly 5% reduction / 7% halt;
- 10% peak drawdown halt with `trading_halted.lock`;
- uncertainty and flicker size reduction;
- 60-second duplicate symbol/direction protection;
- minimum position value;
- bid-ask spread at or above 0.5%;
- overnight size against a 3x stop gap and 2% portfolio risk;
- 60-day rolling correlation at 70% reduction / 85% rejection;
- buying power and available-cash caps.

The `CircuitBreaker` records structured trigger history and writes a peak-loss
lock. Clearing that lock requires `CONFIRM_CLEAR_PEAK_LOCK`.

## Allocation and safety

Strategy target allocation is never assumed to be executable. The safety engine
caps exposure and position quantity, records modifications, and returns a
structured `RiskDecision`:

- `approved`
- `modified_signal`
- `rejected`

Caps and allocation targets must remain separately visible in monitoring.

## Limitations

- Broker account, quote, and live fill data are not yet implemented by this
  phase.
- Existing live integration consumes the safety engine, but live order
  submission remains disabled and broker behavior is not account-verified.
- Sector, correlation, quote-spread, and portfolio-state inputs must be
  supplied by later broker/main-loop integration.
- Daily/weekly/peak baselines, lock reset, and close-all execution require the
  live portfolio/circuit-breaker loop before they can be considered broker-live.
