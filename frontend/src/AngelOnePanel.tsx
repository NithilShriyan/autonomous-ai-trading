import { useCallback, useEffect, useState } from "react";

import AngelOneChart, { type Candle } from "./AngelOneChart";

import {
  tradingApi,
  type AngelOneInstrument,
  type AngelOneProfile,
  type AngelOneStatus,
} from "./services/api";

const INTERVALS = [
  { value: "ONE_MINUTE", label: "1 min", days: 5 },
  { value: "FIVE_MINUTE", label: "5 min", days: 15 },
  { value: "FIFTEEN_MINUTE", label: "15 min", days: 40 },
  { value: "ONE_DAY", label: "1 day", days: 365 },
];

// SmartAPI expects "YYYY-MM-DD HH:MM" in Indian time.
const istStamp = (date: Date): string =>
  date.toLocaleString("sv-SE", { timeZone: "Asia/Kolkata" }).slice(0, 16);

const rupees = (value: unknown): string =>
  value === undefined || value === null || value === ""
    ? "-"
    : new Intl.NumberFormat("en-IN", {
        style: "currency",
        currency: "INR",
      }).format(Number(value));

export default function AngelOnePanel({ token }: { token: string }) {
  const [status, setStatus] = useState<AngelOneStatus | null>(null);
  const [profile, setProfile] = useState<AngelOneProfile | null>(null);
  const [accountData, setAccountData] = useState<{
    funds: Record<string, unknown>;
    positions: Record<string, unknown>[];
    orders: Record<string, unknown>[];
  } | null>(null);
  const [adminToken, setAdminToken] = useState(token);
  const [clientCode, setClientCode] = useState("");
  const [pin, setPin] = useState("");
  const [totp, setTotp] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [search, setSearch] = useState("");
  const [matches, setMatches] = useState<AngelOneInstrument[]>([]);
  const [instrument, setInstrument] = useState<AngelOneInstrument | null>(null);
  const [interval, setChartInterval] = useState("FIVE_MINUTE");
  const [candles, setCandles] = useState<Candle[]>([]);
  const [quote, setQuote] = useState<Record<string, unknown> | null>(null);
  const [chartError, setChartError] = useState("");

  const [trades, setTrades] = useState<{ symbol: string; entry: number; exit: number; opened_at: string; closed_at: string }[]>([]);
  useEffect(() => {
    if (!adminToken || !instrument) return;
    fetch(`${import.meta.env.VITE_API_URL ?? ""}/api/auto/history`, { headers: { Authorization: `Bearer ${adminToken}` } })
      .then((r) => r.json())
      .then((r) => setTrades((r.trades ?? []).filter((t: { symbol: string }) => t.symbol === instrument.tradingsymbol)))
      .catch(() => setTrades([]));
  }, [adminToken, instrument, candles]);

  const connected = Boolean(status?.connected);

  const loadChart = useCallback(
    async (isCurrent: () => boolean): Promise<void> => {
      if (!instrument) return;
      const days = INTERVALS.find((item) => item.value === interval)!.days;
      const now = new Date();
      try {
        const [candleResult, quoteResult] = await Promise.all([
          tradingApi.angelOneCandles(adminToken, {
            symbol_token: instrument.symboltoken,
            interval,
            from_date: istStamp(new Date(now.getTime() - days * 86_400_000)),
            to_date: istStamp(now),
          }),
          tradingApi.angelOneQuote(adminToken, instrument),
        ]);
        if (!isCurrent()) return;
        setCandles(candleResult.candles);
        setQuote(quoteResult.quote);
        setChartError(
          candleResult.candles.length ? "" : "No candles for this period."
        );
      } catch (err) {
        if (isCurrent()) {
          setChartError(
            err instanceof Error ? err.message : "Unable to load the chart."
          );
        }
      }
    },
    [adminToken, instrument, interval]
  );

  useEffect(() => {
    if (!connected || !instrument) return;
    let active = true;
    setCandles([]);
    setQuote(null);
    setChartError("");
    void loadChart(() => active);
    const timer = window.setInterval(() => void loadChart(() => active), 30_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [connected, instrument, loadChart]);

  async function findStock(): Promise<void> {
    setChartError("");
    try {
      const result = await tradingApi.angelOneSearch(
        adminToken,
        search.trim().toUpperCase()
      );
      const equities = result.instruments.filter((item) =>
        item.tradingsymbol.endsWith("-EQ")
      );
      setMatches(equities);
      if (equities.length === 1) setInstrument(equities[0]);
      if (!equities.length) setChartError("No NSE stock matches that name.");
    } catch (err) {
      setChartError(err instanceof Error ? err.message : "Search failed.");
    }
  }

  async function refreshStatus(): Promise<void> {
    try {
      setStatus(await tradingApi.angelOneStatus());
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Unable to read SmartAPI status."
      );
    }
  }

  useEffect(() => {
    let active = true;
    tradingApi
      .angelOneStatus()
      .then((result) => {
        if (active) setStatus(result);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Unable to read SmartAPI status."
          );
        }
      });
    return () => {
      active = false;
    };
  }, []);

  async function connect(): Promise<void> {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await tradingApi.connectAngelOne(adminToken, {
        client_code: clientCode.trim(),
        pin,
        totp,
      });
      setPin("");
      setTotp("");
      setMessage("Angel One account connected for read-only account access.");
      await refreshStatus();
      await loadAccountData();
    } catch (err) {
      setPin("");
      setTotp("");
      setError(err instanceof Error ? err.message : "SmartAPI login failed.");
    } finally {
      setBusy(false);
    }
  }

  async function connectAutomatically(): Promise<void> {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await tradingApi.connectAngelOneAutomatically(adminToken);
      setMessage("Angel One connected using server-side TOTP configuration.");
      await refreshStatus();
      await loadAccountData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "SmartAPI login failed.");
    } finally {
      setBusy(false);
    }
  }

  async function disconnect(): Promise<void> {
    setBusy(true);
    setError("");
    setProfile(null);
    setAccountData(null);
    try {
      await tradingApi.disconnectAngelOne(adminToken);
      setMessage("SmartAPI session token cleared from this server process.");
      await refreshStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to disconnect.");
    } finally {
      setBusy(false);
    }
  }

  async function loadAccountData(): Promise<void> {
    setBusy(true);
    setError("");
    try {
      const [profileResult, fundsResult, positionsResult, ordersResult] =
        await Promise.all([
        tradingApi.angelOneProfile(adminToken),
        tradingApi.angelOneFunds(adminToken),
        tradingApi.angelOnePositions(adminToken),
        tradingApi.angelOneOrders(adminToken),
      ]);
      setProfile(profileResult);
      setAccountData({
        funds: fundsResult.funds,
        positions: positionsResult.positions ?? [],
        orders: ordersResult.orders ?? [],
      });
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Unable to load account state."
      );
    } finally {
      setBusy(false);
    }
  }

  const inputClass =
    "mt-2 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white";

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-4 md:p-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Angel One</h1>
          <p className="mt-1 text-sm text-slate-400">
            {profile
              ? `Client ${profile.client_code}. ${profile.exchanges.join(", ")}`
              : "Read-only view. No orders are placed from this page."}
          </p>
        </div>
        <span
          className={`rounded-full border px-3 py-1 text-sm ${
            connected
              ? "border-green-700 bg-green-950 text-green-300"
              : "border-amber-700 bg-amber-950 text-amber-200"
          }`}
        >
          {connected ? "Connected" : "Not connected"}
        </span>
      </header>

      {(message || error) && (
        <div
          role={error ? "alert" : "status"}
          className={`rounded-lg border p-4 ${
            error
              ? "border-red-700 bg-red-950 text-red-200"
              : "border-green-700 bg-green-950 text-green-200"
          }`}
        >
          {error || message}
        </div>
      )}

      <section className="rounded-xl border border-slate-800 bg-slate-900 p-4 md:p-6">
        <h2 className="text-lg font-semibold">Connection</h2>
        <label className="mt-5 block text-sm text-slate-300">
          App admin token
          <input
            className={inputClass}
            type="password"
            autoComplete="off"
            value={adminToken}
            onChange={(event) => setAdminToken(event.target.value)}
            placeholder="Enter APP_ADMIN_TOKEN"
          />
        </label>
        <label className="mt-4 block text-sm text-slate-300">
          Angel One client code
          <input
            className={inputClass}
            autoComplete="off"
            value={clientCode}
            onChange={(event) => setClientCode(event.target.value)}
          />
        </label>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <label className="text-sm text-slate-300">
            Trading PIN
            <input
              className={inputClass}
              type="password"
              autoComplete="new-password"
              value={pin}
              onChange={(event) => setPin(event.target.value)}
            />
          </label>
          <label className="text-sm text-slate-300">
            Current 6-digit TOTP
            <input
              className={inputClass}
              type="password"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              value={totp}
              onChange={(event) =>
                setTotp(event.target.value.replace(/\D/g, "").slice(0, 6))
              }
            />
          </label>
        </div>
        <div className="mt-5 flex flex-wrap gap-3">
          <button
            type="button"
            disabled={
              busy ||
              !status?.automatic_login_configured ||
              !adminToken.trim()
            }
            onClick={() => void connectAutomatically()}
            className="rounded-lg bg-cyan-700 px-4 py-2 font-medium hover:bg-cyan-600 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Connect using server TOTP
          </button>
          <button
            type="button"
            disabled={
              busy ||
              !status?.configured ||
              !adminToken.trim() ||
              !clientCode.trim() ||
              !pin ||
              totp.length !== 6
            }
            onClick={() => void connect()}
            className="rounded-lg bg-cyan-600 px-4 py-2 font-medium hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Connect SmartAPI
          </button>
          <button
            type="button"
            disabled={busy || !adminToken.trim() || !connected}
            onClick={() => void loadAccountData()}
            className="rounded-lg bg-slate-700 px-4 py-2 hover:bg-slate-600 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Refresh account
          </button>
          <button
            type="button"
            disabled={busy || !adminToken.trim() || !status?.connected}
            onClick={() => void disconnect()}
            className="rounded-lg border border-slate-600 px-4 py-2 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Disconnect
          </button>
        </div>

        {!status?.configured && (
          <p className="mt-4 text-sm text-amber-300">
            Configure ANGELONE_API_KEY and the registered client local IP,
            public IP, and MAC address in the server environment.
          </p>
        )}
        {status?.configured && !status.automatic_login_configured && (
          <p className="mt-4 text-sm text-slate-400">
            Automatic login requires ANGELONE_CLIENT_CODE, ANGELONE_PIN, and
            ANGELONE_TOTP_SECRET in the server environment.
          </p>
        )}
      </section>

      <section className="grid gap-4 sm:grid-cols-3">
        {[
          ["Available cash", accountData?.funds.availablecash],
          ["Net balance", accountData?.funds.net],
          ["Unrealised P&L", accountData?.funds.m2munrealized],
        ].map(([label, value]) => (
          <div
            key={String(label)}
            className="rounded-xl border border-slate-800 bg-slate-900 p-4"
          >
            <p className="text-sm text-slate-400">{String(label)}</p>
            <p className="mt-1 text-2xl font-bold">{rupees(value)}</p>
          </div>
        ))}
      </section>

      <section className="rounded-xl border border-slate-800 bg-slate-900 p-4 md:p-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold">
              {instrument ? instrument.tradingsymbol : "Price chart"}
            </h2>
            {quote && (
              <p className="mt-1 text-sm text-slate-400">
                Last {rupees(quote.ltp)}, previous close {rupees(quote.close)}
              </p>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            <input
              aria-label="Stock name"
              className="w-40 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
              placeholder="SBIN"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && connected && search.trim()) {
                  void findStock();
                }
              }}
            />
            <button
              type="button"
              disabled={!connected || !adminToken.trim() || !search.trim()}
              onClick={() => void findStock()}
              className="rounded-lg bg-cyan-600 px-4 py-2 font-medium hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Search
            </button>
            <select
              aria-label="Candle interval"
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2"
              value={interval}
              onChange={(event) => setChartInterval(event.target.value)}
            >
              {INTERVALS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {matches.length > 1 && (
          <div className="mt-3 flex flex-wrap gap-2">
            {matches.map((item) => (
              <button
                key={item.symboltoken}
                type="button"
                onClick={() => setInstrument(item)}
                className="rounded-lg border border-slate-700 px-3 py-1 text-sm hover:bg-slate-800"
              >
                {item.tradingsymbol}
              </button>
            ))}
          </div>
        )}
        {chartError && (
          <p role="alert" className="mt-3 text-sm text-amber-300">
            {chartError}
          </p>
        )}
        {!instrument && (
          <p className="mt-3 text-sm text-slate-400">
            Connect, then search for a stock to see its chart.
          </p>
        )}
        <div className="mt-4">
          <AngelOneChart
            trades={trades}
            candles={connected ? candles : []}
            viewKey={`${instrument?.symboltoken}-${interval}`}
          />
        </div>
      </section>

      <DataTable
        title="Positions"
        empty={accountData ? "No open positions." : "Connect to see positions."}
        rows={accountData?.positions ?? []}
        columns={[
          ["tradingsymbol", "Stock"],
          ["netqty", "Quantity"],
          ["avgnetprice", "Average price"],
          ["ltp", "Last price"],
          ["pnl", "P&L"],
        ]}
      />
      <DataTable
        title="Orders"
        empty={accountData ? "No orders today." : "Connect to see orders."}
        rows={accountData?.orders ?? []}
        columns={[
          ["tradingsymbol", "Stock"],
          ["transactiontype", "Side"],
          ["quantity", "Quantity"],
          ["price", "Price"],
          ["status", "Status"],
        ]}
      />
    </main>
  );
}

function DataTable({
  title,
  empty,
  rows,
  columns,
}: {
  title: string;
  empty: string;
  rows: Record<string, unknown>[];
  columns: [string, string][];
}) {
  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900 p-4 md:p-6">
      <h2 className="text-lg font-semibold">{title}</h2>
      {rows.length === 0 ? (
        <p className="mt-2 text-sm text-slate-400">{empty}</p>
      ) : (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-slate-400">
              <tr>
                {columns.map(([key, label]) => (
                  <th key={key} className="py-2 pr-4 font-normal">
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={index} className="border-t border-slate-800">
                  {columns.map(([key]) => (
                    <td key={key} className="py-2 pr-4">
                      {String(row[key] ?? "-")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
