from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import StrategyVersion

from backend.trading_worker.instrument_binding_models import (
    StrategyInstrumentBindingRecord,
)

from backend.trading_worker.instrument_validation import (
    InstrumentValidator,
    VerifiedInstrument,
)

from backend.trading_worker.persisted_research_validation import (
    PersistedResearchValidator,
)


@dataclass(frozen=True)
class PersistedInstrumentBindingResult:
    approved: bool
    reason: str
    instrument: VerifiedInstrument | None = None


class PersistedInstrumentBindingValidator:
    """
    Validate research approval and persisted instrument binding.

    PAPER TRADING ONLY.
    """

    def __init__(self, session: Session):
        self.session = session
        self.instrument_validator = InstrumentValidator()
        self.research_validator = PersistedResearchValidator(session)

    def validate(
        self,
        strategy_id: int,
        strategy_version: int,
        expected_symbol: str,
    ) -> PersistedInstrumentBindingResult:

        def reject(reason: str):
            return PersistedInstrumentBindingResult(
                approved=False,
                reason=reason,
            )

        research = self.research_validator.validate(
            strategy_id=strategy_id,
            strategy_version=strategy_version,
        )

        if not research.approved:
            return reject(research.reason)

        version = self.session.scalar(
            select(StrategyVersion).where(
                StrategyVersion.strategy_id == strategy_id,
                StrategyVersion.version == strategy_version,
            )
        )

        if version is None:
            return reject("STRATEGY_VERSION_NOT_FOUND")

        binding = self.session.scalar(
            select(StrategyInstrumentBindingRecord).where(
                StrategyInstrumentBindingRecord.strategy_version_id
                == version.id
            )
        )

        if binding is None:
            return reject("INSTRUMENT_BINDING_NOT_FOUND")

        instrument = VerifiedInstrument(
            symbol=binding.symbol,
            instrument_key=binding.instrument_key,
            exchange=binding.exchange,
            segment=binding.segment,
        )

        try:
            self.instrument_validator.validate(instrument)
        except Exception:
            return reject("INVALID_INSTRUMENT_BINDING")

        if instrument.symbol != expected_symbol:
            return reject("INSTRUMENT_SYMBOL_MISMATCH")

        return PersistedInstrumentBindingResult(
            approved=True,
            reason="PERSISTED_INSTRUMENT_BINDING_VALIDATED",
            instrument=instrument,
        )