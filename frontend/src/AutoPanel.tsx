import { useEffect, useState } from "react";

const API = import.meta.env.VITE_API_URL ?? "";
type Trade = { symbol: string; quantity: number; entry: number; exit: number; pnl: number; strategy: string; closed_at: string };
type History = { trades: Trade[]; active: Record<string, unknown> | null; summary: Record<string, number> };
type Row = { id: number; source: string; active: boolean; config: { name: string }; metrics: { test?: { net_percent: number; trades: number; win_rate: number } } };
const HELP: Record<string, string> = {
  NOT_CONNECTED: "Angel One is not connected. Connect it in the broker section below, then try again.",
  SET_ANGELONE_ESTIMATED: "Set ANGELONE_ESTIMATED_ROUND_TRIP_COST in .env to your charges per trade in rupees, then restart.",
  CHARGES_EXCEED: "Your charges are larger than the amount you allow yourself to risk per trade, so no strategy can be sized.",
  NO_PROFITABLE: "No tested strategy made money after charges, so none was saved. This is a safety check, not a crash.",
  NOT_ENOUGH_TRADES: "Too few trades in the history to judge a strategy, so none was saved.",
};
type Pick = { symbol: string; distance_percent: number; volume_ratio: number };
const button = "rounded-lg px-4 py-2 font-medium disabled:opacity-50 ";

function downloadCsv(trades: Trade[]) {
  const keys = Object.keys(trades[0]) as (keyof Trade)[];
  const cell = (v: unknown) => `"${String(v ?? "").replaceAll('"', '""')}"`;
  const csv = [keys.join(","), ...trades.map((t) => keys.map((k) => cell(t[k])).join(","))].join("\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  link.download = "trade-history.csv";
  link.click();
  URL.revokeObjectURL(link.href);
}

export default function AutoPanel({ token, page }: { token: string; page: string }) {
  const [rows, setRows] = useState<Row[]>([]);
  const [note, setNote] = useState("Ready. Scans need an Angel One connection.");
  const [busy, setBusy] = useState(false);
  const [picks, setPicks] = useState<Pick[]>([]);
  const [form, setForm] = useState({ name: "My strategy", kind: "breakout", breakout_lookback: 20, volume_multiplier: 1.5, stop_loss_percent: 0.5, target_r_multiple: 1.5 });

  const [past, setPast] = useState<History | null>(null);
  useEffect(() => {
    call("/strategies", undefined, "GET").then(setRows).catch(() => {});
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
    const result = await response.json().catch(() => ({ detail: `Server error ${response.status}` }));
    if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
    return result;
  }
  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setNote("Working...");
    try {
      const result = await action();
      setRows(await call("/strategies", undefined, "GET"));
      if (Array.isArray(result) && result[0]?.symbol) setPicks(result);
      setNote(Array.isArray(result) && !result.length ? "No stocks matched right now." : "Done.");
    } catch (error) {
      const text = String(error);
      const key = Object.keys(HELP).find((k) => text.includes(k));
      setNote(key ? HELP[key] : text);
    }
    setBusy(false);
  }
  const off = busy;
  const card = "rounded-2xl border border-emerald-900/60 bg-[#10201c] p-5 space-y-3";

  return (
    <section hidden={!["scanner", "strategies", "history"].includes(page)} className="mx-auto max-w-6xl space-y-4 p-4">
      <div hidden={page !== "scanner"} className={card}>
        <h2 className="text-xl font-semibold">Today’s controls <span className="text-sm font-normal text-amber-300">Real money when live trading is on</span></h2>
        <div className="flex flex-wrap gap-2">
          <button disabled={off} className={button + "bg-amber-400 text-black"} onClick={() => run(() => call("/scan"))}>Find breakout stocks</button>
          <button disabled={off} className={button + "bg-emerald-600"} onClick={() => run(() => call("/generate"))}>Create strategy for me</button>
          <button disabled={off} className={button + "bg-slate-700"} onClick={() => window.confirm("Allow the worker to place real orders?") && run(() => call("/stop?stopped=false"))}>Allow entries</button>
          <button disabled={off} className={button + "bg-red-700"} onClick={() => run(() => call("/stop?stopped=true"))}>Stop and square off</button>
        </div>
        <p role="status" className="text-sm text-amber-200">{busy ? "Working. This can take a minute." : note}</p>
        {picks.map((p) => (
          <div key={p.symbol} className="flex justify-between border-t border-emerald-900/60 pt-2 text-sm">
            <b>{p.symbol}</b><span>{p.distance_percent <= 0 ? "Above recent high" : `${p.distance_percent}% below high`}, volume {p.volume_ratio}×</span>
          </div>
        ))}
      </div>
      <div hidden={page !== "strategies"} className={card}>
        <p role="status" className="text-sm text-amber-200">{busy ? "Working. This can take a minute." : note}</p>
        <h2 className="text-xl font-semibold">Strategies</h2>
        <div className="grid gap-2 sm:grid-cols-3">
          {Object.entries(form).map(([key, value]) => (
            <label key={key} className="text-sm capitalize text-slate-400">{key.replaceAll("_", " ")}
              <input value={value} onChange={(e) => setForm({ ...form, [key]: e.target.value })} className="w-full rounded-lg border border-emerald-900 bg-black/30 p-2 text-white" />
            </label>
          ))}
        </div>
        <button disabled={off} className={button + "bg-slate-700"} onClick={() => run(() => call("/strategies", form))}>Save my strategy</button>
        {rows.map((row) => (
          <div key={row.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-emerald-900/60 pt-2 text-sm">
            <span>{row.config.name} ({row.source}){row.metrics.test && `: test ${row.metrics.test.net_percent}%, ${row.metrics.test.trades} trades`}</span>
            <button disabled={off || row.active} className={button + "bg-slate-700"} onClick={() => window.confirm("Use this strategy for real orders?") && run(() => call(`/strategies/${row.id}/activate`))}>{row.active ? "Active" : "Activate"}</button>
          </div>
        ))}
      </div>
      {past && page === "history" && (
        <div className={card + " text-sm"}>
          <p><b>Current strategy:</b> {past.active ? `${past.active.name} (${past.active.kind}, stop ${past.active.stop_loss_percent}%, target ${past.active.target_r_multiple}R)` : "none activated"}</p>
          <p><b>Performance:</b> {past.summary.count} exits, net ₹{past.summary.net}, {past.summary.win_rate}% wins, max drawdown ₹{past.summary.max_drawdown}, profit factor {past.summary.profit_factor ?? "n/a"}, average per exit ₹{past.summary.expectancy}</p>
          <button disabled={!past.trades.length} className={button + "bg-slate-700"} onClick={() => downloadCsv(past.trades)}>Export CSV</button>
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
