import { useEffect, useState } from "react";

import {
  tradingApi,
  type Account,
  type Position,
  type Trade,
  type GeneratedStrategy,
  type MarketRegime,
} from "./services/api";

type DashboardPage =
  | "dashboard"
  | "strategies"
  | "positions"
  | "trades"
  | "market";

export default function App() {
  const [page, setPage] = useState<DashboardPage>("dashboard");

  const [account, setAccount] = useState<Account | null>(null);
  const [positions, setPositions] = useState<Position[]>([]);
  const [trades, setTrades] = useState<Trade[]>([]);
  const [strategies, setStrategies] = useState<GeneratedStrategy[]>([]);
  const [regime, setRegime] = useState<MarketRegime | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string>("");

  const formatMoney = (value: string | number): string => {
    return new Intl.NumberFormat("en-IN", {
      style: "currency",
      currency: "INR",
    }).format(Number(value));
  };

  async function loadDashboard(): Promise<void> {
    setLoading(true);
    setError("");

    try {
      const [accountData, positionData, tradeData] =
        await Promise.all([
          tradingApi.account(),
          tradingApi.positions(),
          tradingApi.trades(),
        ]);

      setAccount(accountData);
      setPositions(positionData);
      setTrades(tradeData);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to connect to FastAPI."
      );
    } finally {
      setLoading(false);
    }
  }

  async function generateStrategies(): Promise<void> {
    setError("");

    try {
      const result = await tradingApi.strategies(5);
      setStrategies(result);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Strategy generation failed."
      );
    }
  }

  async function analyzeMarket(): Promise<void> {
    setError("");

    try {
      const result = await tradingApi.regime("NSE_TEST");
      setRegime(result);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Market analysis failed."
      );
    }
  }

  useEffect(() => {
    void loadDashboard();
  }, []);

  const totalPnL = trades.reduce(
    (sum, trade) => sum + Number(trade.net_pnl),
    0
  );

  const navigation: {
    id: DashboardPage;
    label: string;
  }[] = [
    { id: "dashboard", label: "Dashboard" },
    { id: "strategies", label: "Strategy Discovery" },
    { id: "positions", label: "Paper Positions" },
    { id: "trades", label: "Trade History" },
    { id: "market", label: "Market Regime" },
  ];

  return (
    <div className="min-h-screen bg-slate-950 text-white md:flex">
      <aside className="border-b border-slate-800 bg-slate-900 p-6 md:min-h-screen md:w-64 md:border-b-0 md:border-r">
        <h1 className="text-xl font-bold text-cyan-400">
          Autonomous AI
        </h1>

        <p className="mb-8 mt-1 text-sm text-slate-400">
          Trading Platform
        </p>

        <nav className="flex flex-wrap gap-2 md:flex-col">
          {navigation.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setPage(item.id)}
              className={`rounded-lg px-4 py-3 text-left text-sm ${
                page === item.id
                  ? "bg-cyan-600 text-white"
                  : "text-slate-300 hover:bg-slate-800"
              }`}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </aside>

      <main className="min-w-0 flex-1 p-6 md:p-10">
        <header className="mb-8 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-3xl font-bold">
              Autonomous Trading Dashboard
            </h2>

            <p className="mt-2 text-sm text-slate-400">
              NSE Cash Equities | Upstox integration pending
            </p>
          </div>

          <span className="rounded-full border border-green-700 bg-green-950 px-4 py-2 text-sm text-green-300">
            PAPER MODE
          </span>
        </header>

        {error && (
          <div
            role="alert"
            className="mb-6 rounded-lg border border-red-700 bg-red-950 p-4 text-red-300"
          >
            {error}
          </div>
        )}

        {loading && (
          <p className="mb-5 text-slate-400">
            Loading account information...
          </p>
        )}

        {page === "dashboard" && (
          <>
            <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
              <MetricCard
                title="Available Cash"
                value={
                  account
                    ? formatMoney(account.cash)
                    : "Unavailable"
                }
              />

              <MetricCard
                title="Realized P&L"
                value={account ? formatMoney(totalPnL) : "Unavailable"}
              />

              <MetricCard
                title="Open Positions"
                value={account ? String(positions.length) : "Unavailable"}
              />

              <MetricCard
                title="Completed Trades"
                value={account ? String(trades.length) : "Unavailable"}
              />
            </div>

            <section className="mt-8 rounded-xl border border-slate-800 bg-slate-900 p-6">
              <h3 className="text-xl font-semibold">
                Trading System Status
              </h3>

              <div className="mt-5 space-y-3 text-slate-300">
                <p>Market: NSE Cash Equities</p>
                <p>Broker: Upstox (not connected)</p>
                <p>Execution Mode: PAPER</p>
                <p>Live Trading: Disabled</p>
                <p>
                  Initial Capital:{" "}
                  {account
                    ? formatMoney(account.initial_capital)
                    : "Unavailable"}
                </p>
              </div>

              <button
                type="button"
                onClick={() => void loadDashboard()}
                className="mt-6 rounded-lg bg-cyan-600 px-5 py-3 font-medium hover:bg-cyan-500"
              >
                Refresh Dashboard
              </button>
            </section>
          </>
        )}

        {page === "strategies" && (
          <section className="rounded-xl border border-slate-800 bg-slate-900 p-6">
            <h3 className="text-xl font-semibold">
              Autonomous Strategy Discovery
            </h3>

            <p className="mt-3 text-slate-400">
              Generate research candidates automatically using
              technical indicator combinations.
            </p>

            <button
              type="button"
              onClick={() => void generateStrategies()}
              className="mt-6 rounded-lg bg-cyan-600 px-5 py-3 hover:bg-cyan-500"
            >
              Generate Strategies
            </button>

            <div className="mt-6 space-y-4">
              {strategies.map((strategy, index) => (
                <div
                  key={`${strategy.name}-${index}`}
                  className="rounded-lg border border-slate-700 bg-slate-800 p-4"
                >
                  <h4 className="font-semibold text-cyan-300">
                    {strategy.name}
                  </h4>

                  <p className="mt-2 text-sm">
                    Trading Style: {strategy.trading_style}
                  </p>

                  <p className="text-sm">
                    Version: {strategy.version}
                  </p>

                  <p className="mt-2 text-xs text-amber-300">
                    Research candidate only. Not validated for trading.
                  </p>
                </div>
              ))}
            </div>
          </section>
        )}

        {page === "positions" && (
          <section className="rounded-xl border border-slate-800 bg-slate-900 p-6">
            <h3 className="mb-5 text-xl font-semibold">
              Open Paper Positions
            </h3>

            {positions.length === 0 ? (
              <p className="text-slate-400">
                No open positions.
              </p>
            ) : (
              positions.map((position, index) => (
                <div
                  key={`${position.symbol}-${index}`}
                  className="border-b border-slate-700 py-4"
                >
                  <p className="font-medium">{position.symbol}</p>

                  <p className="text-sm text-slate-400">
                    Quantity: {position.quantity}
                  </p>

                  <p className="text-sm">
                    Entry: {formatMoney(position.entry_price)}
                  </p>
                </div>
              ))
            )}
          </section>
        )}

        {page === "trades" && (
          <section className="rounded-xl border border-slate-800 bg-slate-900 p-6">
            <h3 className="mb-5 text-xl font-semibold">
              Completed Paper Trades
            </h3>

            {trades.length === 0 ? (
              <p className="text-slate-400">
                No completed trades.
              </p>
            ) : (
              trades.map((trade, index) => (
                <div
                  key={index}
                  className="border-b border-slate-700 py-4"
                >
                  <p className="font-medium">{trade.symbol}</p>

                  <p className="text-sm">
                    Quantity: {trade.quantity}
                  </p>

                  <p className="text-sm">
                    Net P&L: {formatMoney(trade.net_pnl)}
                  </p>

                  <p className="text-sm text-slate-400">
                    Exit Reason: {trade.exit_reason}
                  </p>
                </div>
              ))
            )}
          </section>
        )}

        {page === "market" && (
          <section className="rounded-xl border border-slate-800 bg-slate-900 p-6">
            <h3 className="text-xl font-semibold">
              Market Regime Detection
            </h3>

            <p className="mt-3 text-sm text-amber-300">
              SIMULATED MARKET DATA ONLY
            </p>

            <button
              type="button"
              onClick={() => void analyzeMarket()}
              className="mt-6 rounded-lg bg-cyan-600 px-5 py-3 hover:bg-cyan-500"
            >
              Analyse Simulated Market
            </button>

            {regime && (
              <div className="mt-6 space-y-3">
                <p>Trend: {regime.trend}</p>
                <p>Volatility: {regime.volatility}</p>
                <p>
                  Breakout: {regime.breakout ? "Yes" : "No"}
                </p>
                <p>
                  Rule-Based Score:{" "}
                  {regime.confidence.toFixed(2)}
                </p>

                <p className="text-sm text-slate-400">
                  {regime.explanation}
                </p>
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  );
}

interface MetricCardProps {
  title: string;
  value: string;
}

function MetricCard({ title, value }: MetricCardProps) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-6">
      <p className="text-sm text-slate-400">
        {title}
      </p>

      <p className="mt-3 text-2xl font-bold">
        {value}
      </p>
    </div>
  );
}