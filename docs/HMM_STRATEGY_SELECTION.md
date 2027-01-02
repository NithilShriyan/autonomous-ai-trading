# HMM regime-based strategy selection

The HMM is used as a volatility-regime classifier. It does not predict price
direction. `HMMRegimeEngine` fits on the preceding training window, ranks states by
expected volatility, and uses its causal forward filter for each newly completed
observation. It does not use `predict()` or `predict_proba()` for the operational
filtered regime.

`StrategyOrchestrator` maps the recommended strategy tier to a separate strategy
class:

| Regime tier | Strategy class | Behavior |
| --- | --- | --- |
| Low volatility | `LowVolatilityTrendStrategy` | Trend-following setup with conservative sizing; leverage remains off unless explicitly allowed. |
| Medium volatility | `MediumVolatilityMomentumStrategy` | Momentum/trend setup with moderate allocation. |
| High volatility | `HighVolatilityDefensiveStrategy` | Defensive trend filter, reduced allocation, and tighter risk controls. |

The signal output includes strategy name, selected tier, regime ID and label,
confidence, regime probabilities, stop, target allocation, and signal timestamp.
Unconfirmed, low-confidence, or flickering regimes reduce position size and force
1.0x leverage. Each fitted HMM records a content-derived model version.

The regime is inferred from the configured market proxy and applied to all symbols in
the synchronized portfolio. It is not an independent per-symbol classifier. Model
quality, current symbol coverage, and unseen exchange conditions remain research
limitations; a regime label is not an order authorization.
