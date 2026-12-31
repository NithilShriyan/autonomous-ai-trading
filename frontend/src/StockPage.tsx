import { useEffect, useState } from "react";
import AngelOneChart, { type Candle } from "./AngelOneChart";

// [label, API interval, days of history]
const FRAMES = [["1m", "ONE_MINUTE", 5], ["5m", "FIVE_MINUTE", 10], ["15m", "FIFTEEN_MINUTE", 30], ["1h", "ONE_HOUR", 90], ["1D", "ONE_DAY", 365]] as const;
const stamp = (d: Date) => d.toLocaleString("sv-SE", { timeZone: "Asia/Kolkata" }).slice(0, 16);

export async function api(token: string, path: string) {
  const response = await fetch((import.meta.env.VITE_API_URL ?? "") + path, { headers: { Authorization: `Bearer ${token}` } });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail ?? `Server error ${response.status}`);
  return body;
}

function rsi(closes: number[], period = 14) {
  if (closes.length <= period) return null;
  let gain = 0, loss = 0;
  for (let i = 1; i < closes.length; i++) {
    const change = closes[i] - closes[i - 1];
    const weight = i <= period ? i : period;
    gain += (Math.max(change, 0) - gain) / weight;
    loss += (Math.max(-change, 0) - loss) / weight;
  }
  return loss ? 100 - 100 / (1 + gain / loss) : 100;
}

export default function StockPage({ token, symbol }: { token: string; symbol: string }) {
  const [frame, setFrame] = useState(1);
  const [candles, setCandles] = useState<Candle[]>([]);
  const [message, setMessage] = useState("Loading…");

  useEffect(() => {
    let current = true;
    setCandles([]);
    setMessage("Loading…");
    const [, interval, days] = FRAMES[frame];
    let id = "";
    const load = async () => {
      try {
        if (!id) {
          const found = await api(token, `/api/angelone/instruments/search?search_text=${encodeURIComponent(symbol.replace(/-EQ$/, ""))}`);
          id = found.instruments.find((i: { tradingsymbol: string }) => i.tradingsymbol === symbol)?.symboltoken ?? "";
          if (!id) throw new Error("Stock not found on NSE.");
        }
        const query = new URLSearchParams({ symbol_token: id, interval, from_date: stamp(new Date(Date.now() - days * 86_400_000)), to_date: stamp(new Date()) });
        const result = await api(token, `/api/angelone/candles?${query}`);
        if (!current) return;
        setCandles(result.candles);
        setMessage(result.candles.length ? "" : "No candles for this period.");
      } catch (problem) {
        if (current) setMessage(`${String(problem)} Check the Angel One connection on the Broker page.`);
      }
    };
    load();
    const timer = window.setInterval(load, 30_000);
    return () => { current = false; window.clearInterval(timer); };
  }, [token, symbol, frame]);

  const last = candles.at(-1), prior = candles.slice(-21, -1);
  const strength = rsi(candles.map((c) => c[4]));
  return (
    <section className="space-y-3">
      <div className="flex gap-2">
        {FRAMES.map(([label], i) => <button key={label} aria-pressed={i === frame} onClick={() => setFrame(i)} className={"rounded-lg px-3 py-1 " + (i === frame ? "bg-amber-400 text-black" : "border border-emerald-900")}>{label}</button>)}
      </div>
      {message && <p role="status" className="text-amber-300">{message}</p>}
      {last && <p className="text-sm tabular-nums">Last ₹{last[4]} · Volume {last[5].toLocaleString("en-IN")} · RSI {strength?.toFixed(1) ?? "–"}{prior.length === 20 && ` · Support ₹${Math.min(...prior.map((c) => c[3]))} · Resistance ₹${Math.max(...prior.map((c) => c[2]))}`} · Candle {new Date(last[0]).toLocaleString("en-IN")}</p>}
      <AngelOneChart candles={candles} viewKey={`${symbol}-${frame}`} vwap={FRAMES[frame][0] !== "1D"} />
    </section>
  );
}
