import { useState } from "react";

type Signal = { symbol: string; side: "bullish" | "bearish"; entry: number; stop: number; target: number; change_percent: number | null; volume: number; time: string; status: string };

export default function Breakouts({ token }: { token: string }) {
  const [signals, setSignals] = useState<Signal[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function scan() {
    setBusy(true);
    setError("");
    try {
      const response = await fetch(`${import.meta.env.VITE_API_URL ?? ""}/api/auto/signals`, { method: "POST", headers: { Authorization: `Bearer ${token}` } });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail ?? `Server error ${response.status}`);
      setSignals(body);
    } catch (problem) {
      setError(String(problem));
      setSignals(null);
    }
    setBusy(false);
  }

  return (
    <section className="space-y-4">
      <button disabled={busy} onClick={scan} className="rounded-lg bg-amber-400 px-4 py-2 font-semibold text-black disabled:opacity-50">{busy ? "Scanning…" : "Scan now"}</button>
      <p className="text-sm text-slate-400">Research signals from 5-minute candles. No orders are placed.</p>
      {error && <p role="alert" className="text-red-300">{error}</p>}
      {signals && (["bullish", "bearish"] as const).map((side) => {
        const rows = signals.filter((s) => s.side === side);
        return (
          <div key={side} className="overflow-x-auto rounded-2xl border border-emerald-900/60 bg-[#10201c] p-5">
            <h2 className={"mb-2 font-semibold capitalize " + (side === "bullish" ? "text-emerald-400" : "text-red-400")}>{side}</h2>
            {!rows.length ? <p className="text-sm text-slate-400">No stocks meet every rule right now.</p> : (
              <table className="w-full whitespace-nowrap text-left text-sm tabular-nums">
                <thead className="text-slate-400"><tr>{["Stock", "Entry", "Change", "Stop", "Target", "Volume", "Time", "Status"].map((h) => <th key={h} className="pr-4">{h}</th>)}</tr></thead>
                <tbody>{rows.map((s) => (
                  <tr key={s.symbol} className="border-t border-emerald-900/60">
                    <td className="py-2 pr-4 font-semibold"><a className="underline" href={`#stock/${encodeURIComponent(s.symbol)}`}>{s.symbol}</a></td><td>₹{s.entry}</td><td>{s.change_percent === null ? "–" : `${s.change_percent}%`}</td><td>₹{s.stop}</td><td>₹{s.target}</td><td>{s.volume.toLocaleString("en-IN")}</td><td>{new Date(s.time).toLocaleString("en-IN")}</td><td>{s.status}</td>
                  </tr>
                ))}</tbody>
              </table>
            )}
          </div>
        );
      })}
    </section>
  );
}
