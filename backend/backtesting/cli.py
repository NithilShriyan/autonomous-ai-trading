"""Read-only data loading and portfolio-level Phase 3 backtest reports."""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from backend.backtesting.walk_forward import WalkForwardBacktester
from backend.backtesting.portfolio import PortfolioWalkForwardBacktester
from backend.core.trading_settings import load_trading_settings
from backend.market_data.csv_provider import load_csv_ohlcv
from backend.market_data.models import Timeframe
from backend.market_data.synthetic_provider import generate_synthetic_ohlcv
from backend.market_data.yahoo_provider import load_yahoo_ohlcv
from backend.market_data.validator import (
    validate_nse_intraday_sessions,
    validate_ohlcv,
)


LOCAL_ZONE = ZoneInfo("Asia/Kolkata")


def _date_start(value: str) -> datetime:
    return datetime.combine(
        datetime.strptime(value, "%Y-%m-%d").date(),
        time.min,
        tzinfo=LOCAL_ZONE,
    )


def _date_end(value: str) -> datetime:
    return datetime.combine(
        datetime.strptime(value, "%Y-%m-%d").date(),
        time.max,
        tzinfo=LOCAL_ZONE,
    )


def _csv_for_symbol(path: str, symbol: str, symbol_count: int) -> pd.DataFrame:
    source = Path(path)
    if "{symbol}" in path:
        selected = Path(path.format(symbol=symbol))
    elif source.is_dir():
        selected = source / f"{symbol}.csv"
    elif symbol_count == 1:
        selected = source
    else:
        raise ValueError(
            "MULTI_SYMBOL_CSV_REQUIRES_DIRECTORY_OR_{symbol}_TEMPLATE"
        )
    return load_csv_ohlcv(selected)


def _load_data(
    *,
    source: str,
    symbols: list[str],
    start: datetime,
    end: datetime,
    timeframe: Timeframe,
    settings,
    csv_path: str | None,
    proxy_csv: str | None,
    volume_csv: str | None,
) -> tuple[
    dict[str, pd.DataFrame],
    pd.DataFrame,
    pd.DataFrame | None,
    bool,
    dict | None,
]:
    verified = source == "angelone"
    symbol_bars: dict[str, pd.DataFrame] = {}
    proxy_bars: pd.DataFrame
    volume_bars: pd.DataFrame | None = None
    if source == "synthetic":
        for index, symbol in enumerate(symbols):
            symbol_bars[symbol] = generate_synthetic_ohlcv(
                start=start,
                end=end,
                timeframe=timeframe,
                seed=42 + index,
                initial_close=1000 + 100 * index,
            )
        proxy_bars = symbol_bars[symbols[0]]
        volume_bars = generate_synthetic_ohlcv(
            start=start,
            end=end,
            timeframe=timeframe,
            seed=4201,
            initial_close=300,
        )
    elif source == "csv":
        if not csv_path:
            raise ValueError("CSV_BACKTEST_PATH_REQUIRED")
        symbol_bars = {
            symbol: _csv_for_symbol(csv_path, symbol, len(symbols))
            for symbol in symbols
        }
        proxy_bars = (
            load_csv_ohlcv(proxy_csv)
            if proxy_csv
            else symbol_bars[symbols[0]]
        )
        volume_bars = load_csv_ohlcv(volume_csv) if volume_csv else None
    elif source == "yahoo":
        symbol_bars = {
            symbol: load_yahoo_ohlcv(
                symbol,
                start=start,
                end=end,
                timeframe=timeframe,
            )
            for symbol in symbols
        }
        proxy_bars = load_yahoo_ohlcv(
            settings.broker.market_proxy,
            start=start,
            end=end,
            timeframe=timeframe,
        )
        volume_bars = load_yahoo_ohlcv(
            settings.broker.volume_proxy,
            start=start,
            end=end,
            timeframe=timeframe,
        )
    else:
        from backend.brokers.angelone import AngelOneClient
        from backend.core.config import get_settings
        from backend.market_data.angelone_history import load_angelone_history

        client = AngelOneClient(get_settings())
        if not client.connected:
            if not client.automatic_login_configured:
                raise ValueError("ANGELONE_AUTO_LOGIN_NOT_CONFIGURED")
            client.login_from_settings()
        symbol_bars = {
            symbol: load_angelone_history(
                client,
                symbol=symbol,
                start=start,
                end=end,
                timeframe=timeframe,
            )
            for symbol in symbols
        }
        proxy_bars = load_angelone_history(
            client,
            symbol=settings.broker.market_proxy,
            start=start,
            end=end,
            timeframe=timeframe,
        )
        volume_bars = load_angelone_history(
            client,
            symbol=settings.broker.volume_proxy,
            start=start,
            end=end,
            timeframe=timeframe,
        )

    start_utc = pd.Timestamp(start).tz_convert("UTC")
    end_utc = pd.Timestamp(end).tz_convert("UTC")

    def within_range(frame: pd.DataFrame) -> pd.DataFrame:
        filtered = frame.loc[
            (frame["timestamp"] >= start_utc)
            & (frame["timestamp"] <= end_utc)
        ].reset_index(drop=True)
        if filtered.empty:
            raise ValueError("BACKTEST_DATE_RANGE_HAS_NO_MARKET_DATA")
        return filtered

    symbol_bars = {
        symbol: within_range(frame)
        for symbol, frame in symbol_bars.items()
    }
    proxy_bars = within_range(proxy_bars)
    if volume_bars is not None:
        volume_bars = within_range(volume_bars)

    all_frames = [proxy_bars, *symbol_bars.values()]
    if volume_bars is not None:
        all_frames.append(volume_bars)
    common = pd.DatetimeIndex(all_frames[0]["timestamp"])
    for frame in all_frames[1:]:
        common = common.intersection(pd.DatetimeIndex(frame["timestamp"]))
    if len(common) == 0:
        raise ValueError("BACKTEST_DATASETS_HAVE_NO_COMMON_TIMESTAMPS")

    def align(frame: pd.DataFrame) -> pd.DataFrame:
        return validate_ohlcv(
            frame.set_index("timestamp").loc[common].reset_index()
        )

    aligned_symbols = {
        symbol: align(frame) for symbol, frame in symbol_bars.items()
    }
    aligned_proxy = align(proxy_bars)
    aligned_volume = align(volume_bars) if volume_bars is not None else None
    intraday_quality = None
    holidays = {
        date.fromisoformat(item)
        for item in settings.market_holidays
    }
    if timeframe == Timeframe.MINUTE_5:
        intraday_quality = {
            symbol: validate_nse_intraday_sessions(frame, holidays)
            for symbol, frame in aligned_symbols.items()
        }
        intraday_quality["market_proxy"] = validate_nse_intraday_sessions(
            aligned_proxy,
            holidays,
        )
        if aligned_volume is not None:
            intraday_quality["volume_proxy"] = validate_nse_intraday_sessions(
                aligned_volume,
                holidays,
            )
    return (
        aligned_symbols,
        aligned_proxy,
        aligned_volume,
        verified,
        intraday_quality,
    )


def _aggregate_metrics(
    results: list,
    total_initial: float,
) -> tuple[list[float], list[str], dict]:
    timestamps = results[0].equity_timestamps
    if any(result.equity_timestamps != timestamps for result in results[1:]):
        raise ValueError("PORTFOLIO_EQUITY_TIMESTAMPS_MUST_ALIGN")
    equity = [
        sum(result.equity_curve[index] for result in results)
        for index in range(len(timestamps))
    ]
    trades = sorted(
        [trade for result in results for trade in result.trades],
        key=lambda trade: trade["exit_time"],
    )
    regime_history = [
        item for result in results for item in result.regime_history
    ]
    product = results[0].product
    metrics = WalkForwardBacktester._metrics(
        total_initial,
        sum(result.final_equity for result in results),
        equity,
        timestamps,
        trades,
        product,
        regime_history,
    )
    return equity, timestamps, metrics


def _aggregate_exposure(results: list, equity: list[float]) -> list[dict]:
    rows = []
    for index, first in enumerate(results[0].exposure_history):
        total_equity = max(equity[index], 1e-9)
        actual = 0.0
        raw_target = 0.0
        capped_target = 0.0
        symbol_exposure = {}
        for result in results:
            record = result.exposure_history[index]
            symbol_value = (
                result.equity_curve[index]
                * record["actual_exposure_pct"]
            )
            symbol_exposure[record["symbol"]] = symbol_value / total_equity
            actual += symbol_value
            raw_target += (
                result.equity_curve[index] * record["raw_target_pct"]
            )
            capped_target += (
                result.equity_curve[index] * record["capped_target_pct"]
            )
        rows.append(
            {
                "timestamp": first["timestamp"],
                "raw_target_pct": raw_target / total_equity,
                "capped_target_pct": capped_target / total_equity,
                "actual_exposure_pct": actual / total_equity,
                "single_name_exposure_pct": max(
                    symbol_exposure.values(),
                    default=0.0,
                ),
            }
        )
    return rows


def _proxy_label(
    source: str,
    symbols: list[str],
    settings,
    proxy_csv: str | None,
) -> str:
    if source == "synthetic":
        return f"synthetic proxy derived from {symbols[0]}"
    if source == "csv" and not proxy_csv:
        return f"{symbols[0]} (no separate --proxy-csv supplied)"
    return settings.broker.market_proxy


def _run_legacy_candidate_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run read-only HMM walk-forward portfolio backtests."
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
    parser.add_argument("--proxy-csv")
    parser.add_argument("--volume-csv")
    parser.add_argument("--output-dir", default="backtest_output")
    args = parser.parse_args(argv)

    symbols = [symbol.upper() for symbol in args.symbols]
    if len(set(symbols)) != len(symbols):
        raise ValueError("BACKTEST_SYMBOLS_MUST_BE_UNIQUE")
    settings = load_trading_settings()
    if len(symbols) > settings.risk.max_concurrent:
        raise ValueError("BACKTEST_SYMBOLS_EXCEED_MAX_CONCURRENT")
    if len(symbols) > settings.risk.max_daily_trades:
        raise ValueError("BACKTEST_SYMBOLS_EXCEED_DAILY_TRADE_BUDGET")
    per_symbol_daily_trades = settings.risk.max_daily_trades // len(symbols)
    product = "DELIVERY" if args.product == "delivery" else "INTRADAY"
    timeframe = (
        Timeframe.DAY_1
        if product == "DELIVERY"
        else Timeframe.MINUTE_5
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
    ) = _load_data(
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
    capital_per_symbol = settings.backtest.initial_capital / len(symbols)
    subaccount_settings = settings.model_copy(deep=True)
    subaccount_settings.backtest.initial_capital = capital_per_symbol
    subaccount_settings.risk.max_daily_trades = per_symbol_daily_trades
    backtester = WalkForwardBacktester(subaccount_settings)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    reports: dict = {
        "data_source": args.data_source.upper(),
        "data_verified": data_verified,
        "data_provenance": {
            "source": args.data_source.upper(),
            "market_proxy": _proxy_label(
                args.data_source,
                symbols,
                settings,
                args.proxy_csv,
            ),
            "volume_proxy": (
                settings.broker.volume_proxy
                if volume_bars is not None and args.data_source != "csv"
                else "market proxy volume or CSV-provided data"
            ),
            "intraday_session_quality": intraday_quality,
        },
        "product": product,
        "live_execution": False,
        "portfolio": {
            "initial_capital": settings.backtest.initial_capital,
            "symbols": symbols,
            "subaccount_capital": capital_per_symbol,
            "per_symbol_single_name_cap": (
                settings.risk.max_single_position / len(symbols)
            ),
            "per_trade_risk_budget": (
                settings.risk.max_risk_per_trade / len(symbols)
            ),
            "max_exposure": settings.risk.max_exposure,
            "max_single_position": settings.risk.max_single_position,
            "max_concurrent": settings.risk.max_concurrent,
            "daily_trade_budget": settings.risk.max_daily_trades,
            "market_proxy": _proxy_label(
                args.data_source,
                symbols,
                settings,
                args.proxy_csv,
            ),
            "allocation_method": (
                "Equal, segregated subaccounts; each uses the configured "
                "exposure, per-trade risk and drawdown breakers. Daily trade "
                "budget is divided across symbols."
            ),
        },
        "results": {},
        "strategy_portfolios": {},
    }
    comparison_rows = []
    for strategy_name in ("SMA50", "EMA_RSI"):
        strategy_results = []
        for symbol in symbols:
            result = backtester.run(
                symbol_bars[symbol],
                symbol=symbol,
                strategy_name=strategy_name,
                product=product,
                market_proxy_bars=proxy_bars,
                market_proxy_volume_bars=volume_bars,
                data_source=args.data_source.upper(),
                data_verified=data_verified,
            )
            key = f"{symbol}_{strategy_name}"
            reports["results"][key] = asdict(result)
            strategy_results.append(result)
            frame = pd.DataFrame(
                {
                    "timestamp": result.equity_timestamps,
                    "equity": result.equity_curve,
                }
            )
            frame.to_csv(output / f"{key}_equity_curve.csv", index=False)
            pd.DataFrame(result.trades).to_csv(
                output / f"{key}_trade_log.csv",
                index=False,
            )
            pd.DataFrame(result.regime_history).to_csv(
                output / f"{key}_regime_history.csv",
                index=False,
            )
            pd.DataFrame(result.exposure_history).to_csv(
                output / f"{key}_exposure_history.csv",
                index=False,
            )
            pd.DataFrame(
                [result.benchmark_comparison]
            ).to_csv(
                output / f"{key}_benchmark_comparison.csv",
                index=False,
            )
            (output / f"{key}_stress_report.json").write_text(
                json.dumps(result.stress_report, indent=2),
                encoding="utf-8",
            )
            comparison_rows.append(
                {
                    "symbol": symbol,
                    "strategy": strategy_name,
                    "total_return": result.metrics["total_return"],
                    "cagr": result.metrics["cagr"],
                    "max_drawdown": result.metrics["max_drawdown"],
                    "sharpe_ratio": result.metrics["sharpe_ratio_annualized"],
                }
            )
        equity, timestamps, metrics = _aggregate_metrics(
            strategy_results,
            float(settings.backtest.initial_capital),
        )
        trades = sorted(
            [
                trade
                for result in strategy_results
                for trade in result.trades
            ],
            key=lambda trade: trade["exit_time"],
        )
        regime_history = [
            item
            for result in strategy_results
            for item in result.regime_history
        ]
        exposure_history = [
            item
            for result in strategy_results
            for item in result.exposure_history
        ]
        portfolio_exposure_history = _aggregate_exposure(
            strategy_results,
            equity,
        )
        risk_halts = [
            item
            for result in strategy_results
            for item in result.stress_report["observed_risk_halts"]
        ]
        benchmark_comparison = {
            "buy_and_hold_equal_weight": float(
                np_mean(
                    result.benchmark_comparison["buy_and_hold"]
                    for result in strategy_results
                )
            ),
            "random_entry_mean_equal_weight": float(
                np_mean(
                    result.benchmark_comparison["random_entry_mean"]
                    for result in strategy_results
                )
            ),
            "random_entry_seed_count": 100,
        }
        reports["strategy_portfolios"][strategy_name] = {
            "final_equity": sum(
                result.final_equity for result in strategy_results
            ),
            "metrics": metrics,
            "trades": trades,
            "benchmark_comparison": benchmark_comparison,
            "risk_realization": {
                "max_actual_exposure_pct": max(
                    (
                        item["actual_exposure_pct"]
                        for item in portfolio_exposure_history
                    ),
                    default=0.0,
                ),
                "max_single_name_exposure_pct": max(
                    (
                        item["single_name_exposure_pct"]
                        for item in portfolio_exposure_history
                    ),
                    default=0.0,
                ),
                "max_capped_target_pct": max(
                    (
                        item["capped_target_pct"]
                        for item in portfolio_exposure_history
                    ),
                    default=0.0,
                ),
            },
            "stress_report": backtester._stress_report(
                float(settings.backtest.initial_capital),
                equity,
                trades,
                risk_halts,
                regime_history,
                exposure_history,
            ),
        }
        pd.DataFrame(
            {"timestamp": timestamps, "equity": equity}
        ).to_csv(
            output / f"portfolio_{strategy_name}_equity_curve.csv",
            index=False,
        )
        pd.DataFrame(trades).to_csv(
            output / f"portfolio_{strategy_name}_trade_log.csv",
            index=False,
        )
        pd.DataFrame(regime_history).to_csv(
            output / f"portfolio_{strategy_name}_regime_history.csv",
            index=False,
        )
        pd.DataFrame(exposure_history).to_csv(
            output / f"portfolio_{strategy_name}_exposure_history.csv",
            index=False,
        )
        pd.DataFrame(portfolio_exposure_history).to_csv(
            output / f"portfolio_{strategy_name}_portfolio_exposure.csv",
            index=False,
        )
        pd.DataFrame(
            [benchmark_comparison]
        ).to_csv(
            output / f"portfolio_{strategy_name}_benchmark_comparison.csv",
            index=False,
        )
        (output / f"portfolio_{strategy_name}_stress_report.json").write_text(
            json.dumps(
                reports["strategy_portfolios"][strategy_name]["stress_report"],
                indent=2,
            ),
            encoding="utf-8",
        )
    reports["comparison"] = {
        "rows": comparison_rows,
        "automatically_selected": None,
        "selection_note": (
            "Descriptive out-of-sample results only. No strategy is selected "
            "from the same evaluation window; a separate untouched holdout "
            "is required before approval."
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
                "symbols": symbols,
            },
            indent=2,
        )
    )
    return 0


def np_mean(values) -> float:
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def run_backtest_cli(argv: list[str] | None = None) -> int:
    from backend.backtesting.portfolio_cli import run_portfolio_backtest_cli

    return run_portfolio_backtest_cli(
        argv,
        settings_loader=load_trading_settings,
        backtester_factory=PortfolioWalkForwardBacktester,
        data_loader=_load_data,
    )


if __name__ == "__main__":
    raise SystemExit(run_backtest_cli())
