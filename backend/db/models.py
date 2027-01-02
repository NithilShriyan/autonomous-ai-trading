from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base


def utc_now():
    return datetime.now(timezone.utc)


class GeneratedStrategy(Base):
    __tablename__ = "generated_strategies"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    name: Mapped[str] = mapped_column(
        String(150), nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(30), default="CANDIDATE", nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    versions: Mapped[list["StrategyVersion"]] = relationship(
        back_populates="strategy",
        cascade="all, delete-orphan",
    )


class StrategyVersion(Base):
    __tablename__ = "strategy_versions"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    strategy_id: Mapped[int] = mapped_column(
        ForeignKey("generated_strategies.id"),
        nullable=False,
        index=True,
    )

    version: Mapped[int] = mapped_column(
        Integer, nullable=False
    )

    rules: Mapped[dict] = mapped_column(
        JSON, nullable=False
    )

    parameters: Mapped[dict] = mapped_column(
        JSON, nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )

    strategy: Mapped["GeneratedStrategy"] = relationship(
        back_populates="versions"
    )


class StrategyExperiment(Base):
    __tablename__ = "strategy_experiments"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    strategy_version_id: Mapped[int] = mapped_column(
        ForeignKey("strategy_versions.id"),
        nullable=False,
        index=True,
    )

    experiment_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(30), default="PENDING"
    )

    metrics: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )


class BacktestResult(Base):
    __tablename__ = "backtest_results"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("strategy_experiments.id"),
        nullable=False,
        index=True,
    )

    net_profit: Mapped[float] = mapped_column(
        Float, nullable=False
    )

    win_rate: Mapped[float] = mapped_column(
        Float, nullable=False
    )

    profit_factor: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )

    max_drawdown: Mapped[float] = mapped_column(
        Float, nullable=False
    )

    sharpe_ratio: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )

    total_trades: Mapped[int] = mapped_column(
        Integer, nullable=False
    )


class BacktestRun(Base):
    """Reproducible Phase 3 portfolio simulation and its full report."""

    __tablename__ = "backtest_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    product: Mapped[str] = mapped_column(String(20), nullable=False)
    data_source: Mapped[str] = mapped_column(String(40), nullable=False)
    strategy_id: Mapped[str] = mapped_column(String(100), nullable=False)
    strategy_version: Mapped[str] = mapped_column(String(100), nullable=False)
    hmm_model_version: Mapped[str | None] = mapped_column(String(64))
    approval_ready: Mapped[bool] = mapped_column(
        default=False,
        nullable=False,
    )
    config_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    dataset_references: Mapped[dict] = mapped_column(JSON, nullable=False)
    results: Mapped[dict] = mapped_column(JSON, nullable=False)

    events: Mapped[list["BacktestEvent"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )


class BacktestEvent(Base):
    """Append-only simulation event linked to a reproducible backtest run."""

    __tablename__ = "backtest_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    backtest_run_id: Mapped[str] = mapped_column(
        ForeignKey("backtest_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)

    run: Mapped["BacktestRun"] = relationship(back_populates="events")


class Trade(Base):
    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    strategy_version_id: Mapped[int] = mapped_column(
        ForeignKey("strategy_versions.id"),
        nullable=False,
        index=True,
    )

    symbol: Mapped[str] = mapped_column(
        String(50), nullable=False,
        index=True,
    )

    entry_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    exit_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    entry_price: Mapped[float] = mapped_column(
        Float, nullable=False
    )

    exit_price: Mapped[float] = mapped_column(
        Float, nullable=False
    )

    quantity: Mapped[int] = mapped_column(
        Integer, nullable=False
    )

    gross_pnl: Mapped[float] = mapped_column(
        Float, nullable=False
    )

    trading_costs: Mapped[float] = mapped_column(
        Float, nullable=False
    )

    net_pnl: Mapped[float] = mapped_column(
        Float, nullable=False
    )

    outcome: Mapped[str] = mapped_column(
        String(20), nullable=False
    )

    features: Mapped[list["TradeFeature"]] = relationship(
        back_populates="trade",
        cascade="all, delete-orphan",
    )


class TradeFeature(Base):
    __tablename__ = "trade_features"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    trade_id: Mapped[int] = mapped_column(
        ForeignKey("trades.id"),
        nullable=False,
        index=True,
    )

    indicator_values: Mapped[dict] = mapped_column(
        JSON, nullable=False
    )

    market_regime: Mapped[str | None] = mapped_column(
        String(50)
    )

    trade: Mapped["Trade"] = relationship(
        back_populates="features"
    )


class MLModelVersion(Base):
    __tablename__ = "ml_model_versions"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    model_name: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    version: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    metrics: Mapped[dict | None] = mapped_column(JSON)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )


class LearningEvent(Base):
    __tablename__ = "learning_events"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    event_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    description: Mapped[str] = mapped_column(
        Text, nullable=False
    )

    details: Mapped[dict | None] = mapped_column(JSON)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )