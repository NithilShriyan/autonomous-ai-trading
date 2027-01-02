"""Command-line runner for integrated shared-portfolio HMM backtests."""

from __future__ import annotations

import argparse
import json
import warnings
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from backend.backtesting.cli import _date_end, _date_start, _load_data
from backend.backtesting.persistence import persist_portfolio_backtest
from backend.backtesting.portfolio import PortfolioWalkForwardBacktester
from backend.core.trading_settings import TradingSettings, load_trading_settings
from backend.market_data.models import Timeframe


def persist_run(
    settings: TradingSettings,
    result,
    *,
    source: str,
    bars_by_symbol: dict[str, pd.DataFrame],
    proxy_bars: pd.DataFrame,
    volume_bars: pd.DataFrame | None,
    dataset_snapshot_dir: Path | None = None,
) -> str:
    from backend.db.session import SessionLocal

    with SessionLocal() as session:
        return persist_portfolio_backtest(
            session,
            result,
            settings,
            data_source=source.upper(),
            bars_by_symbol=bars_by_symbol,
            market_proxy_bars=proxy_bars,
            market_proxy_volume_bars=volume_bars,
            dataset_snapshot_dir=dataset_snapshot_dir,
        )


def run_portfolio_backtest_cli(
    argv: list[str] | None = None,
    *,
    settings_loader=load_trading_settings,
    backtester_factory=PortfolioWalkForwardBacktester,
    persistence_fn=persist_run,
    data_loader=_load_data,
) -> int:
    parser = argparse.ArgumentParser(
        description="Run a shared-capital HMM portfolio backtest."
    )
    parser.add_argument("--symbols", nargs="+")
    parser.add_argument("--start", default="2014-01-01")
    parser.add_argument("--end", default=datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat())
    parser.add_argument(
        "--product",
        choices=["delivery", "intraday"],
        default="delivery",
    )
    parser.add_argument(
        "--data-source",
        choices=["angelone", "csv", "yahoo", "synthetic"],
        default="synthetic",
    )
    parser.add_argument("--csv")
    parser.add_argument("--proxy-csv")
    parser.add_argument("--volume-csv")
    parser.add_argument("--output-dir", default="backtest_output")
    args = parser.parse_args(argv)

    settings = settings_loader()
    symbols = [
        symbol.strip().upper()
        for symbol in (args.symbols or settings.active_symbols)
    ]
    if not symbols:
        warnings.warn(
            "WATCHLIST_EMPTY: configure an active watchlist or pass --symbols; "
            "no implicit sample instrument will be selected.",
            RuntimeWarning,
            stacklevel=2,
        )
        parser.error("WATCHLIST_EMPTY: configure watchlist or pass --symbols")
    if len(symbols) != len(set(symbols)):
        raise ValueError("BACKTEST_SYMBOLS_MUST_BE_UNIQUE")
    if len(symbols) > settings.risk.max_concurrent:
        raise ValueError("BACKTEST_SYMBOLS_EXCEED_MAX_CONCURRENT")
    if (
        any(symbol.upper().endswith(".BO") for symbol in symbols)
        and args.data_source == "angelone"
    ):
        raise ValueError("BSE_ANGELONE_HISTORY_NOT_SUPPORTED_BY_PROVIDER")
    if not settings.backtest.initial_capital_confirmed:
        warnings.warn(
            "STARTING_CAPITAL_UNCONFIRMED: using the configured value only "
            "for research; report will not be approval-ready.",
            RuntimeWarning,
            stacklevel=2,
        )

    product = "DELIVERY" if args.product == "delivery" else "INTRADAY"
    delivery_preclose = (
        product == "DELIVERY"
        and settings.backtest.delivery_execution_model
        == "PRE_CLOSE_5M_NEXT_OPEN"
    )
    timeframe = (
        Timeframe.MINUTE_5
        if product == "INTRADAY" or delivery_preclose
        else Timeframe.DAY_1
    )
    start = _date_start(args.start)
    end = _date_end(args.end)
    if end <= start:
        raise ValueError("BACKTEST_DATE_RANGE_INVALID")
    (
        symbol_bars,
        proxy_bars,
        volume_bars,
        data_verified,
        intraday_quality,
    ) = data_loader(
        source=args.data_source,
        symbols=symbols,
        start=start,
        end=end,
        timeframe=timeframe,
        settings=settings,
        csv_path=args.csv,
        proxy_csv=args.proxy_csv,
        volume_csv=args.volume_csv,
    )
    result = backtester_factory(settings).run(
        symbol_bars,
        market_proxy_bars=proxy_bars,
        market_proxy_volume_bars=volume_bars,
        product=product,
        data_source=args.data_source.upper(),
        data_verified=data_verified,
    )
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    dataset_snapshot_dir = output / "datasets"
    run_id = persistence_fn(
        settings,
        result,
        source=args.data_source,
        bars_by_symbol=symbol_bars,
        proxy_bars=proxy_bars,
        volume_bars=volume_bars,
        dataset_snapshot_dir=dataset_snapshot_dir,
    )
    reports = {
        "backtest_id": run_id,
        "data_source": args.data_source.upper(),
        "data_verified": data_verified,
        "product": product,
        "execution_model": (
            settings.backtest.delivery_execution_model
            if product == "DELIVERY"
            else "INTRADAY_NEXT_BAR_OPEN"
        ),
        "live_execution": False,
        "approval_ready": result.approval_ready,
        "readiness_blockers": result.readiness_blockers,
        "data_provenance": {
            "symbols": symbols,
            "market_proxy": settings.broker.market_proxy,
            "volume_proxy": (
                settings.broker.volume_proxy
                if volume_bars is not None
                else "market proxy volume or CSV-provided data"
            ),
            "intraday_session_quality": intraday_quality,
        },
        "dataset_snapshot_directory": str(dataset_snapshot_dir),
        "configuration": settings.model_dump(mode="json"),
        "model_metadata": result.model_metadata,
        "final_equity": result.final_equity,
        "metrics": result.metrics,
        "benchmark_comparison": result.benchmark_comparison,
        "trades": result.trades,
        "rebalance_events": result.rebalance_events,
        "risk_events": result.risk_events,
        "regime_history": result.regime_history,
        "allocation_history": result.allocation_history,
    }
    pd.DataFrame(
        {
            "timestamp": result.equity_timestamps,
            "equity": result.equity_curve,
        }
    ).to_csv(output / "equity_curve.csv", index=False)
    pd.DataFrame(result.trades).to_csv(output / "trade_log.csv", index=False)
    pd.DataFrame(result.rebalance_events).to_csv(
        output / "rebalance_events.csv",
        index=False,
    )
    pd.DataFrame(result.risk_events).to_csv(
        output / "circuit_breaker_events.csv",
        index=False,
    )
    pd.DataFrame(result.regime_history).to_csv(
        output / "regime_history.csv",
        index=False,
    )
    pd.DataFrame(result.allocation_history).to_csv(
        output / "allocation_history.csv",
        index=False,
    )
    pd.DataFrame([result.benchmark_comparison]).to_csv(
        output / "benchmark_comparison.csv",
        index=False,
    )
    (output / "walk_forward_report.json").write_text(
        json.dumps(reports, indent=2, default=str, allow_nan=False),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "backtest_id": run_id,
                "output_dir": str(output),
                "live_execution": False,
                "approval_ready": result.approval_ready,
                "readiness_blockers": result.readiness_blockers,
                "symbols": symbols,
            },
            indent=2,
        )
    )
    return 0
