"""Offline Phase 3 backtest command-line runner."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from backend.backtesting.walk_forward import WalkForwardBacktester
from backend.core.trading_settings import load_trading_settings
from backend.market_data.csv_provider import load_csv_ohlcv
from backend.market_data.models import Timeframe
from backend.market_data.synthetic_provider import generate_synthetic_ohlcv
from backend.market_data.yahoo_provider import load_yahoo_ohlcv


def _utc_date(value: str) -> datetime:
    parsed = datetime.strptime(value, "%Y-%m-%d")
    return parsed.replace(tzinfo=timezone.utc)


def run_backtest_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run offline HMM walk-forward strategy comparisons."
    )
    parser.add_argument("--symbols", nargs="+", default=["SBIN-EQ"])
    parser.add_argument("--start", default="2018-01-01")
    parser.add_argument("--end", default="2022-01-01")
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
    parser.add_argument("--output-dir", default="backtest_output")
    args = parser.parse_args(argv)

    settings = load_trading_settings()
    product = "DELIVERY" if args.product == "delivery" else "INTRADAY"
    start = _utc_date(args.start)
    end = _utc_date(args.end)
    if args.data_source == "synthetic":
        data_verified = False
        bars = generate_synthetic_ohlcv(
            start=start,
            end=end,
            timeframe=(
                Timeframe.DAY_1
                if product == "DELIVERY"
                else Timeframe.MINUTE_5
            ),
        )
    elif args.data_source == "csv":
        if not args.csv:
            raise ValueError("CSV_BACKTEST_PATH_REQUIRED")
        data_verified = False
        bars = load_csv_ohlcv(args.csv)
    elif args.data_source == "yahoo":
        data_verified = False
        bars = load_yahoo_ohlcv(
            args.symbols[0],
            start=start,
            end=end,
            timeframe=(
                Timeframe.DAY_1
                if product == "DELIVERY"
                else Timeframe.MINUTE_5
            ),
        )
    else:
        raise ValueError("ANGELONE_BACKTEST_PROVIDER_NOT_CONNECTED")

    backtester = WalkForwardBacktester(settings)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    reports: dict[str, dict] = {
        "data_source": args.data_source,
        "data_verified": data_verified,
        "product": product,
        "results": {},
    }
    comparison_rows = []
    for symbol in args.symbols:
        for strategy_name in ("SMA50", "EMA_RSI"):
            result = backtester.run(
                bars,
                symbol=symbol,
                strategy_name=strategy_name,
                product=product,
                data_source=args.data_source.upper(),
                data_verified=data_verified,
            )
            key = f"{symbol}_{strategy_name}"
            reports["results"][key] = asdict(result)
            comparison_rows.append(
                {
                    "symbol": symbol,
                    "strategy": strategy_name,
                    "total_return": result.metrics["total_return"],
                    "win_rate": result.metrics["win_rate"],
                    "max_drawdown": result.metrics["max_drawdown"],
                    "sharpe_ratio": result.metrics["sharpe_ratio_unannualized"],
                }
            )
            frame = pd.DataFrame(
                {
                    "equity": result.equity_curve,
                }
            )
            frame.to_csv(output / f"{key}_equity_curve.csv", index=False)
            pd.DataFrame(result.trades).to_csv(
                output / f"{key}_trade_log.csv",
                index=False,
            )
            pd.DataFrame(
                [result.benchmark_comparison]
            ).to_csv(
                output / f"{key}_benchmark_comparison.csv",
                index=False,
            )
    valid_rows = [
        row for row in comparison_rows
        if row["sharpe_ratio"] is not None
    ]
    better = (
        max(
            valid_rows,
            key=lambda row: (
                row["sharpe_ratio"],
                row["total_return"],
                -row["max_drawdown"],
            ),
        )
        if valid_rows
        else (
            max(comparison_rows, key=lambda row: row["total_return"])
            if comparison_rows
            else None
        )
    )
    reports["comparison"] = {
        "rows": comparison_rows,
        "automatically_selected": better,
        "selection_note": (
            "Synthetic, CSV, or public-data reports are not approved for live trading."
        ),
    }
    (output / "walk_forward_report.json").write_text(
        json.dumps(reports, indent=2, default=str),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "data_source": args.data_source,
                "data_verified": data_verified,
                "output_dir": str(output),
                "live_execution": False,
            },
            indent=2,
        )
    )
    return 0
