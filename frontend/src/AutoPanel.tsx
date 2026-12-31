import { useEffect, useState } from "react";

const API = import.meta.env.VITE_API_URL ?? "";
type Trade = { symbol: string; quantity: number; entry: number; exit: number; pnl: number; strategy: string; closed_at: string };
type History = { trades: Trade[]; active: Record<string, unknown> | null; summary: Record<string, number> };
type Row = { id: number; source: string; active: boolean; config: { name: string }; metrics: { test?: { net_percent: number; trades: number; win_rate: number } } };
const button = "rounded-lg px-4 py-2 font-medium disabled:opacity-50 ";

export default function AutoPanel() {
  const [token, setToken] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [note, setNote] = useState("Connect Angel One below, then enter the same admin token here.");
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ name: "My strategy", kind: "breakout", breakout_lookback: 20, volume_multiplier: 1.5, stop_loss_percent: 0.5, target_r_multiple: 1.5 });

  const [past, setPast] = useState<History | null>(null);
  useEffect(() => {
    if (!token) return;
    const load = () => call("/history", undefined, "GET").then(setPast).catch(() => setPast(null));
    void load();
    const timer = window.setInterval(load, 10_000);
    return () => window.clearInterval(timer);
  }, [token]);

  async function call(path: string, body?: unknown, method = "POST") {
    const response = await fetch(`${API}/api/auto${path}`, {
      method,
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(JSON.stringify(result.detail));
    return result;
  }
  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setNote("Working...");
    try {
      const result = await action();
      setRows(await call("/strategies", undefined, "GET"));
      setNote(result ? JSON.stringify(result) : "Done");
    } catch (error) {
      setNote(String(error));
    }
    setBusy(false);
  }
  const off = busy || !token;

  return (
    <section className="mx-auto max-w-6xl space-y-4 p-4 md:p-8">
      <h2 className="text-2xl font-bold">Auto intraday (real money)</h2>
      <input type="password" placeholder="App admin token" value={token} onChange={(e) => setToken(e.target.value)} className="w-full rounded-lg border border-slate-700 bg-slate-900 p-2" />
      <div className="flex flex-wrap gap-2">
        <button disabled={off} className={button + "bg-red-700"} onClick={() => run(() => call("/stop?stopped=true"))}>STOP and square off</button>
        <button disabled={off} className={button + "bg-green-700"} onClick={() => window.confirm("Allow the worker to place real orders?") && run(() => call("/stop?stopped=false"))}>Allow entries</button>
        <button disabled={off} className={button + "bg-slate-700"} onClick={() => run(() => call("/status", undefined, "GET"))}>Status</button>
        <button disabled={off} className={button + "bg-cyan-700"} onClick={() => run(() => call("/scan"))}>Find breakout stocks</button>
        <button disabled={off} className={button + "bg-cyan-700"} onClick={() => run(() => call("/generate"))}>Bot: create strategy</button>
      </div>
      <p role="status" className="break-all text-sm text-amber-200">{note}</p>
      <div className="grid gap-2 sm:grid-cols-3">
        {Object.entries(form).map(([key, value]) => (
          <label key={key} className="text-sm text-slate-400">{key.replaceAll("_", " ")}
            <input value={value} onChange={(e) => setForm({ ...form, [key]: e.target.value })} className="w-full rounded-lg border border-slate-700 bg-slate-900 p-2 text-white" />
          </label>
        ))}
      </div>
      <button disabled={off} className={button + "bg-slate-700"} onClick={() => run(() => call("/strategies", form))}>Save my strategy (kind: breakout or ema)</button>
      {rows.map((row) => (
        <div key={row.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 py-2 text-sm">
          <span>{row.config.name} ({row.source}){row.metrics.test && `: test ${row.metrics.test.net_percent}%, ${row.metrics.test.trades} trades, ${row.metrics.test.win_rate}% wins`}</span>
          <button disabled={off || row.active} className={button + "bg-slate-700"} onClick={() => window.confirm("Use this strategy for real orders?") && run(() => call(`/strategies/${row.id}/activate`))}>{row.active ? "Active" : "Activate"}</button>
        </div>
      ))}
      {past && (
        <div className="space-y-3 text-sm">
          <p><b>Current strategy:</b> {past.active ? `${past.active.name} (${past.active.kind}, stop ${past.active.stop_loss_percent}%, target ${past.active.target_r_multiple}R)` : "none activated"}</p>
          <p><b>Performance:</b> {past.summary.count} exits, net ₹{past.summary.net}, {past.summary.win_rate}% wins, max drawdown ₹{past.summary.max_drawdown}</p>
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead className="text-slate-400"><tr>{["Closed", "Stock", "Qty", "Entry", "Exit", "P&L", "Strategy"].map((h) => <th key={h} className="pr-3">{h}</th>)}</tr></thead>
              <tbody>
                {[...past.trades].reverse().map((t, i) => (
                  <tr key={i} className="border-t border-slate-800">
                    <td className="pr-3">{new Date(t.closed_at).toLocaleString("en-IN")}</td><td>{t.symbol}</td><td>{t.quantity}</td><td>{t.entry}</td><td>{t.exit}</td>
                    <td className={t.pnl >= 0 ? "text-green-400" : "text-red-400"}>{t.pnl.toFixed(2)}</td><td>{t.strategy}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
