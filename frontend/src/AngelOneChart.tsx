import { useEffect, useRef } from "react";
import {
  CandlestickSeries,
  HistogramSeries,
  LineSeries,
  createSeriesMarkers,
  createChart,
  type IChartApi,
  type ISeriesMarkersPluginApi,
  type Time,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";

export type Candle = [string, number, number, number, number, number];

// The chart labels its axis in UTC, so shift timestamps to show Indian time.
const IST_OFFSET_SECONDS = 5.5 * 60 * 60;

export default function AngelOneChart({
  candles,
  viewKey,
  trades = [],
  vwap = false,
}: {
  vwap?: boolean;
  trades?: { entry: number; exit: number; opened_at: string; closed_at: string }[];
  candles: Candle[];
  viewKey: string;
}) {
  const container = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const extras = useRef<{
    volume: ISeriesApi<"Histogram">;
    fast: ISeriesApi<"Line">;
    slow: ISeriesApi<"Line">;
    markers: ISeriesMarkersPluginApi<Time>;
    average: ISeriesApi<"Line">;
  } | null>(null);
  const fittedView = useRef("");

  useEffect(() => {
    const created = createChart(container.current!, {
      autoSize: true,
      layout: { background: { color: "#0f172a" }, textColor: "#94a3b8" },
      grid: {
        vertLines: { color: "#1e293b" },
        horzLines: { color: "#1e293b" },
      },
      timeScale: { timeVisible: true, secondsVisible: false },
    });
    chart.current = created;
    series.current = created.addSeries(CandlestickSeries, {
      upColor: "#22c55e",
      downColor: "#ef4444",
      wickUpColor: "#22c55e",
      wickDownColor: "#ef4444",
      borderVisible: false,
    });
    const volume = created.addSeries(HistogramSeries, { priceScaleId: "vol", color: "#334155" });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    extras.current = {
      volume,
      fast: created.addSeries(LineSeries, { color: "#38bdf8", lineWidth: 1, title: "EMA 9" }),
      slow: created.addSeries(LineSeries, { color: "#f59e0b", lineWidth: 1, title: "EMA 21" }),
      markers: createSeriesMarkers(series.current),
      average: created.addSeries(LineSeries, { color: "#c084fc", lineWidth: 1, title: "VWAP" }),
    };
    return () => {
      created.remove();
      chart.current = null;
      series.current = null;
      fittedView.current = "";
    };
  }, []);

  useEffect(() => {
    series.current?.setData(
      candles.map(([time, open, high, low, close]) => ({
        time: (Math.floor(Date.parse(time) / 1000) +
          IST_OFFSET_SECONDS) as UTCTimestamp,
        open,
        high,
        low,
        close,
      }))
    );
    const times = candles.map(([t]) => (Math.floor(Date.parse(t) / 1000) + IST_OFFSET_SECONDS) as UTCTimestamp);
    const ema = (period: number) => {
      let value = candles[0]?.[4] ?? 0;
      return candles.map((c, i) => ({ time: times[i], value: (value += (2 / (period + 1)) * (c[4] - value)) }));
    };
    extras.current?.volume.setData(candles.map((c, i) => ({ time: times[i], value: c[5] })));
    extras.current?.fast.setData(ema(9));
    extras.current?.slow.setData(ema(21));
    let day = "", value = 0, volumes = 0;
    extras.current?.average.setData(!vwap ? [] : candles.map((c, i) => {
      if (c[0].slice(0, 10) !== day) { day = c[0].slice(0, 10); value = 0; volumes = 0; }
      value += ((c[2] + c[3] + c[4]) / 3) * c[5];
      volumes += c[5];
      return { time: times[i], value: volumes ? value / volumes : c[4] };
    }));
    // Snap each fill to the candle that contains it.
    const at = (stamp: string) => times.filter((t) => t <= Date.parse(stamp) / 1000 + IST_OFFSET_SECONDS).at(-1);
    extras.current?.markers.setMarkers(
      trades
        .flatMap((t) => [
          { time: at(t.opened_at), position: "belowBar" as const, shape: "arrowUp" as const, color: "#22c55e", text: `B ${t.entry}` },
          { time: at(t.closed_at), position: "aboveBar" as const, shape: "arrowDown" as const, color: "#ef4444", text: `S ${t.exit}` },
        ])
        .flatMap((m) => (m.time === undefined ? [] : [{ ...m, time: m.time }]))
        .sort((a, b) => a.time - b.time)
    );
    // Fit only for a new stock or interval, so refreshes keep the user's zoom.
    if (candles.length && fittedView.current !== viewKey) {
      chart.current?.timeScale().fitContent();
      fittedView.current = viewKey;
    }
  }, [candles, viewKey, trades, vwap]);

  return <div ref={container} className="h-96 w-full" />;
}
