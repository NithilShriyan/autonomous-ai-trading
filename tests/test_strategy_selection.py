from decimal import Decimal

from backend.risk_management.engine import RiskManagementEngine
from backend.strategy_selection.models import StrategyCandidate
from backend.strategy_selection.selector import AutonomousStrategySelector


def make_candidate(**overrides):
    values = {
        "strategy_id": 1,
        "strategy_name": "EMA_RSI_TEST",
        "strategy_version": 1,
        "validation_status": "PAPER_APPROVED",
        "research_score": 15.0,
        "compatible_regimes": ["STRONG_UPTREND"],
        "entry_price": Decimal("200"),
        "stop_loss": Decimal("195"),
    }

    values.update(overrides)
    return StrategyCandidate(**values)


def select(candidates, risk_engine=None, **overrides):
    engine = risk_engine or RiskManagementEngine()
    selector = AutonomousStrategySelector(engine)

    values = {
        "candidates": candidates,
        "current_regime": "STRONG_UPTREND",
        "available_cash": Decimal("5000"),
        "account_equity": Decimal("5000"),
        "daily_realized_pnl": Decimal("0"),
        "open_positions": 0,
    }

    values.update(overrides)

    return selector.select(**values)


def test_selects_approved_strategy():
    result = select([make_candidate()])

    assert result.decision == "PAPER_TRADE"
    assert result.quantity == 5


def test_rejects_unvalidated_strategy():
    result = select([
        make_candidate(validation_status="CANDIDATE")
    ])

    assert result.decision == "NO_TRADE"


def test_rejects_wrong_regime():
    result = select(
        [make_candidate()],
        current_regime="SIDEWAYS",
    )

    assert result.decision == "NO_TRADE"


def test_rejects_daily_loss_limit():
    result = select(
        [make_candidate()],
        daily_realized_pnl=Decimal("-100"),
    )

    assert result.decision == "NO_TRADE"


def test_rejects_open_position_limit():
    result = select(
        [make_candidate()],
        open_positions=1,
    )

    assert result.decision == "NO_TRADE"


def test_rejects_low_validated_ml_probability():
    result = select([
        make_candidate(
            ml_probability=0.30,
            ml_validated=True,
        )
    ])

    assert result.decision == "NO_TRADE"


def test_unvalidated_ml_does_not_authorize_trade():
    result = select([
        make_candidate(
            validation_status="CANDIDATE",
            ml_probability=0.99,
            ml_validated=False,
        )
    ])

    assert result.decision == "NO_TRADE"


def test_emergency_stop_blocks_trade():
    engine = RiskManagementEngine()
    engine.emergency_stop()

    result = select(
        [make_candidate()],
        risk_engine=engine,
    )

    assert result.decision == "NO_TRADE"


def test_empty_candidates_returns_no_trade():
    result = select([])

    assert result.decision == "NO_TRADE"


def test_selects_highest_ranked_eligible_candidate():
    candidates = [
        make_candidate(
            strategy_id=1,
            research_score=10.0,
        ),
        make_candidate(
            strategy_id=2,
            strategy_name="SECOND_STRATEGY",
            research_score=20.0,
        ),
    ]

    result = select(candidates)

    assert result.strategy_id == 2