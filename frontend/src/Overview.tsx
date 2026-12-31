import { useEffect, useState } from "react";

const API = import.meta.env.VITE_API_URL ?? "";
type Trade = { symbol: string; pnl: number; closed_at: string };
type History = { trades: Trade[]; active: { name: string; stop_loss_percent: string; target_r_multiple: string } | null; summary: { net: number; win_rate: number; count: number; max_drawdown: number } };
type Position = { symbol: string; quantity: number; entry_price: string; stop_price: string; target_price: string };

const money = (v: number) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(v);
const day = (d: Date) => d.toLocaleDateString("sv-SE", { timeZone: "Asia/Kolkata" });
const card = "rounded-2xl border border-emerald-900/60 bg-[#10201c] p-5";

function marketOpen() {
  const now = new Date(new Date().toLocaleString("en-US", { timeZone: "Asia/Kolkata" }));
  const minutes = now.getHours() * 60 + now.getMinutes();
  return now.getDay() % 6 !== 0 && minutes >= 555 && minutes < 930;
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: number }) {
  const color = !tone ? "" : tone > 0 ? "text-emerald-400" : "text-red-400";
  return <div className={card}><p className="text-sm text-slate-400">{label}</p><p className={"mt-1 text-2xl font-semibold tabular-nums " + color}>{value}</p></div>;
}

export default function Overview({ token }: { token: string }) {
  const [history, setHistory] = useState<History | null>(null);
  const [status, setStatus] = useState<{ stopped: boolean; state: string | null } | null>(null);
  const [cash, setCash] = useState<number | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const get = async (path: string) => {
      const response = await fetch(API + path, { headers: { Authorization: `Bearer ${token}` } });
      if (!response.ok) throw new Error(path);
      return response.json();
    };
    const load = () => {
      Promise.all([get("/api/auto/history"), get("/api/auto/status")])
        .then(([h, s]) => { setHistory(h); setStatus(s); setError(""); })
        .catch(() => setError("Could not refresh. Figures may be out of date."));
      get("/api/angelone/funds")
        .then((r) => { const value = Number((r.funds ?? r.data ?? r).availablecash); setCash(Number.isFinite(value) ? value : null); })
        .catch(() => setCash(null));
    };
    load();
    const timer = window.setInterval(load, 10_000);
    return () => window.clearInterval(timer);
  }, [token]);

  const trades = history?.trades ?? [];
  const today = trades.filter((t) => day(new Date(t.closed_at)) === day(new Date())).reduce((sum, t) => sum + t.pnl, 0);
  const wins = trades.filter((t) => t.pnl > 0).reduce((sum, t) => sum + t.pnl, 0);
  const losses = -trades.filter((t) => t.pnl < 0).reduce((sum, t) => sum + t.pnl, 0);
  const curve = trades.reduce((all, t) => [...all, all[all.length - 1] + t.pnl], [0]);
  const low = Math.min(...curve), range = Math.max(...curve) - low || 1;
  const points = curve.map((v, i) => `${(i / Math.max(curve.length - 1, 1)) * 600},${150 - ((v - low) / range) * 140}`).join(" ");
  let position: Position | null = null;
  try { position = JSON.parse(status?.state ?? "{}").position ?? null; } catch { position = null; }

  return (
    <section className="space-y-4">
      {error && <p role="alert" className="text-amber-300">{error}</p>}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="P&L today" value={money(today)} tone={today} />
        <Stat label="Total P&L" value={money(history?.summary.net ?? 0)} tone={history?.summary.net} />
        <Stat label="Available cash" value={cash === null ? "Not connected" : money(cash)} />
        <Stat label="Win rate" value={`${history?.summary.win_rate ?? 0}%`} />
        <Stat label="Exits" value={String(history?.summary.count ?? 0)} />
        <Stat label="Profit factor" value={losses ? (wins / losses).toFixed(2) : "No losses yet"} />
        <Stat label="Max drawdown" value={money(history?.summary.max_drawdown ?? 0)} />
        <Stat label="NSE session (ignores holidays)" value={marketOpen() ? "Open" : "Closed"} />
      </div>
      <div className={card}>
        <h2 className="mb-3 font-semibold">Cumulative P&L</h2>
        {trades.length ? (
          <svg viewBox="0 0 600 160" className="w-full" role="img" aria-label="Cumulative profit and loss by exit">
            <polyline points={points} fill="none" stroke="#fbbf24" strokeWidth="2" />
          </svg>
        ) : <p className="text-sm text-slate-400">The curve appears after your first completed trade.</p>}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className={card}>
          <h2 className="mb-2 font-semibold">Open position</h2>
          <p className="text-sm">{position ? `${position.symbol} × ${position.quantity} at ₹${position.entry_price}. Stop ₹${position.stop_price}, target ₹${position.target_price}.` : "No open position."}</p>
        </div>
        <div className={card}>
          <h2 className="mb-2 font-semibold">Strategy</h2>
          <p className="text-sm">{history?.active ? `${history.active.name}: stop ${history.active.stop_loss_percent}%, target ${history.active.target_r_multiple}R` : "None activated."}</p>
          <p className="mt-2 text-sm text-slate-400">{status?.stopped ? "New entries are stopped." : "New entries are not stopped."}</p>
        </div>
      </div>
    </section>
  );
}
