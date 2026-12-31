import { useEffect, useRef } from "react";
import {
  CandlestickSeries,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";

export type Candle = [string, number, number, number, number, number];

// The chart labels its axis in UTC, so shift timestamps to show Indian time.
const IST_OFFSET_SECONDS = 5.5 * 60 * 60;

export default function AngelOneChart({
  candles,
  viewKey,
}: {
  candles: Candle[];
  viewKey: string;
}) {
  const container = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Candlestick"> | null>(null);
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
    // Fit only for a new stock or interval, so refreshes keep the user's zoom.
    if (candles.length && fittedView.current !== viewKey) {
      chart.current?.timeScale().fitContent();
      fittedView.current = viewKey;
    }
  }, [candles, viewKey]);

  return <div ref={container} className="h-96 w-full" />;
}
