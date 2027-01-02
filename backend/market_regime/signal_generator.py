"""HMM-regime allocation orchestration."""

from __future__ import annotations

from dataclasses import replace

from backend.core.trading_settings import TradingSettings
from backend.market_regime.models import RegimeInfo, RegimeState, Signal
from backend.market_regime.regime_strategies import (
    BaseStrategy,
    HighVolatilityDefensiveStrategy,
    LowVolatilityTrendStrategy,
    MediumVolatilityMomentumStrategy,
)


def state_by_name(
    regime_infos: list[RegimeInfo],
) -> dict[str, RegimeInfo]:
    return {info.regime_name: info for info in regime_infos}


class StrategyOrchestrator:
    def __init__(
        self,
        settings: TradingSettings,
        strategies: list[BaseStrategy],
        regime_infos: list[RegimeInfo],
        *,
        select_by_regime: bool = True,
        tier_strategies: dict[str, BaseStrategy] | None = None,
    ):
        self.settings = settings
        self.strategies = strategies
        self.select_by_regime = select_by_regime
        self.tier_strategies = tier_strategies or {
            "LowVolBullStrategy": LowVolatilityTrendStrategy(),
            "MidVolCautiousStrategy": MediumVolatilityMomentumStrategy(),
            "HighVolDefensiveStrategy": HighVolatilityDefensiveStrategy(),
        }
        self.regime_infos = list(regime_infos)
        self._infos = state_by_name(self.regime_infos)

    def update_regime_infos(
        self,
        regime_infos: list[RegimeInfo],
    ) -> None:
        self.regime_infos = list(regime_infos)
        self._infos = state_by_name(self.regime_infos)

    def generate_signals(
        self,
        symbols: list[str],
        bars_by_symbol: dict[str, object],
        regime_state: RegimeState,
        is_flickering: bool = False,
    ) -> list[Signal]:
        info = self._infos.get(regime_state.label)
        if info is None:
            info = next(
                (
                    item
                    for item in self.regime_infos
                    if item.regime_id == regime_state.state_id
                ),
                None,
            )
        if info is None:
            return []

        uncertain = (
            is_flickering
            or not regime_state.is_confirmed
            or regime_state.probability < self.settings.hmm.min_confidence
        )
        output: list[Signal] = []
        selected_strategy = (
            self.tier_strategies.get(info.recommended_strategy_type)
            if self.select_by_regime
            else None
        )
        selected_strategies = (
            [selected_strategy]
            if selected_strategy is not None
            else self.strategies
        )
        for symbol in symbols:
            bars = bars_by_symbol[symbol]
            for strategy in selected_strategies:
                signal = strategy.generate_signal(symbol, bars, regime_state)
                if signal is None:
                    continue
                raw_target = info.max_position_size_pct
                if info.recommended_strategy_type == "MidVolCautiousStrategy":
                    raw_target = (
                        self.settings.strategy.mid_vol_allocation_trend
                        if signal.metadata.get("trend") is True
                        else self.settings.strategy.mid_vol_allocation_no_trend
                    )
                size = min(
                    raw_target,
                    self.settings.risk.max_single_position,
                )
                leverage = min(
                    info.max_leverage_allowed,
                    self.settings.risk.max_leverage,
                )
                metadata = dict(signal.metadata)
                metadata["raw_target_pct"] = raw_target
                metadata["selected_strategy_tier"] = (
                    info.recommended_strategy_type
                )
                metadata["regime_probabilities"] = dict(
                    regime_state.state_probabilities
                )
                if uncertain:
                    size *= self.settings.strategy.uncertainty_size_mult
                    leverage = 1.0
                metadata["capped_target_pct"] = float(size)
                reasoning = signal.reasoning
                if uncertain:
                    reasoning += " [UNCERTAINTY - size halved]"
                output.append(
                    replace(
                        signal,
                        position_size_pct=float(size),
                        leverage=float(leverage),
                        reasoning=reasoning,
                        metadata=metadata,
                    )
                )
        return output
