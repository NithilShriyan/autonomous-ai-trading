import { useEffect, useState, type FormEvent } from "react";

import {
  tradingApi,
  type BacktestMetrics,
  type StrategyResearchResult,
  type StrategyRuleGroup,
  type UpstoxStatus,
} from "./services/api";

type Timeframe = "5m" | "15m" | "1h" | "1d";

function toDateInputValue(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function dateRangeForTimeframe(timeframe: Timeframe): {
  start: string;
  end: string;
} {
  const end = new Date();
  end.setDate(end.getDate() - 1);
  const start = new Date(end);
  const maxDays = {
    "5m": 31,
    "15m": 31,
    "1h": 92,
    "1d": 3652,
  }[timeframe];
  start.setDate(start.getDate() - (maxDays - 1));
  return {
    start: toDateInputValue(start),
    end: toDateInputValue(end),
  };
}

function formatPercent(value: number): string {
  return `${(value * 100).toFixed(2)}%`;
}

function formatMoney(value: number): string {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
  }).format(value);
}

function formatRuleGroup(group: StrategyRuleGroup): string {
  return group.conditions
    .map(
      (condition) =>
        `${condition.left} ${condition.operator.replace(/_/g, " ")} ${condition.right}`
    )
    .join(` ${group.operator} `);
}

function EquityChart({ values }: { values: number[] }) {
  if (values.length < 2) {
    return (
      <p className="text-sm text-slate-400">
        Not enough holdout equity points to draw a chart.
      </p>
    );
  }

  const min = Math.min(...values);
  const max = Math.max(...values);
  const spread = max - min || 1;
  const points = values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * 600;
      const y = 170 - ((value - min) / spread) * 150;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <div>
      <svg
        role="img"
        aria-label="Holdout backtest equity curve"
        viewBox="0 0 600 180"
        className="h-52 w-full"
        preserveAspectRatio="none"
      >
        <line
          x1="0"
          y1="170"
          x2="600"
          y2="170"
          stroke="#475569"
          strokeWidth="1"
        />
        <polyline
          fill="none"
          stroke="#22d3ee"
          strokeWidth="2"
          points={points}
        />
      </svg>
      <div className="flex justify-between text-xs text-slate-500">
        <span>Holdout start</span>
        <span>{formatMoney(max)} peak</span>
        <span>Holdout end</span>
      </div>
    </div>
  );
}

function Metric({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-lg border border-slate-700 bg-slate-950 p-3">
      <p className="text-xs text-slate-400">{label}</p>
      <p className="mt-1 font-semibold text-slate-100">{value}</p>
    </div>
  );
}

function MetricsGrid({ metrics }: { metrics: BacktestMetrics }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      <Metric label="Return" value={formatPercent(metrics.total_return)} />
      <Metric label="Net profit" value={formatMoney(metrics.net_profit)} />
      <Metric label="Max drawdown" value={formatPercent(metrics.max_drawdown)} />
      <Metric label="Trades" value={String(metrics.number_of_trades)} />
      <Metric label="Win rate" value={formatPercent(metrics.win_rate)} />
      <Metric
        label="Profit factor"
        value={
          metrics.profit_factor === null
            ? "N/A"
            : metrics.profit_factor.toFixed(2)
        }
      />
    </div>
  );
}

export default function ResearchPanel({
  onOpenUpstox,
}: {
  onOpenUpstox: () => void;
}) {
  const [dates] = useState(() => dateRangeForTimeframe("1h"));
  const [latestCompleteDay] = useState(() => {
    const date = new Date();
    date.setDate(date.getDate() - 1);
    return toDateInputValue(date);
  });
  const [adminToken, setAdminToken] = useState("");
  const [symbol, setSymbol] = useState("");
  const [instrumentKey, setInstrumentKey] = useState("");
  const [timeframe, setTimeframe] = useState<Timeframe>("1h");
  const [startDate, setStartDate] = useState(dates.start);
  const [endDate, setEndDate] = useState(dates.end);
  const [candidateCount, setCandidateCount] = useState(16);
  const [connected, setConnected] = useState<boolean | null>(null);
  const [upstoxStatus, setUpstoxStatus] = useState<UpstoxStatus | null>(null);
  const [connectionError, setConnectionError] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<StrategyResearchResult | null>(null);

  useEffect(() => {
    void tradingApi
      .upstoxStatus()
      .then((status) => {
        setUpstoxStatus(status);
        setConnected(status.connected);
      })
      .catch((statusError: unknown) => {
        setConnected(false);
        setConnectionError(
          statusError instanceof Error
            ? statusError.message
            : "Unable to verify the Upstox connection."
        );
      });
  }, []);

  async function runResearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setError("");
    setResult(null);

    try {
      const research = await tradingApi.researchStrategies(adminToken, {
        symbol,
        instrument_key: instrumentKey,
        timeframe,
        start_date: startDate,
        end_date: endDate,
        candidate_count: candidateCount,
      });
      setResult(research);
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Historical strategy research failed."
      );
    } finally {
      setLoading(false);
    }
  }

  const selected = result?.selected_strategy;

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-800 bg-slate-900 p-6">
        <h3 className="text-xl font-semibold">Historical Strategy Research</h3>
        <p className="mt-2 text-sm text-slate-400">
          Search generated indicator strategies against real Upstox historical
          candles. Candidates are ranked on the first 70% of the data; only the
          top-ranked candidate is tested on the later, untouched 30%.
        </p>

        <div className="mt-4 flex flex-wrap items-center gap-3">
          <span
            className={`rounded-full px-3 py-1 text-sm ${
              connected
                ? "bg-green-950 text-green-300"
                : "bg-amber-950 text-amber-300"
            }`}
          >
            {connected === null
              ? "Checking Upstox connection..."
              : connected
                ? "Upstox connected"
                : "Upstox not connected"}
          </span>
          {!connected && (
            <button
              type="button"
              onClick={onOpenUpstox}
              className="text-sm text-cyan-300 underline hover:text-cyan-200"
            >
              Open Upstox connection
            </button>
          )}
        </div>
        {connectionError && (
          <p role="alert" className="mt-2 text-sm text-red-300">
            {connectionError}
          </p>
        )}
        {upstoxStatus &&
          (!upstoxStatus.configured ||
            !upstoxStatus.admin_token_configured) && (
            <p className="mt-3 text-sm text-amber-300">
              Configure UPSTOX_CLIENT_ID, UPSTOX_CLIENT_SECRET,
              UPSTOX_REDIRECT_URI, and APP_ADMIN_TOKEN in the backend&apos;s
              local .env file, then restart the API before connecting.
            </p>
          )}

        <form
          onSubmit={(event) => void runResearch(event)}
          className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3"
        >
          <label className="text-sm text-slate-300">
            App admin token
            <input
              type="password"
              autoComplete="current-password"
              value={adminToken}
              onChange={(event) => setAdminToken(event.target.value)}
              required
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </label>
          <label className="text-sm text-slate-300">
            NSE symbol
            <input
              value={symbol}
              onChange={(event) => setSymbol(event.target.value.toUpperCase())}
              placeholder="RELIANCE"
              required
              maxLength={30}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </label>
          <label className="text-sm text-slate-300">
            Upstox instrument key
            <input
              value={instrumentKey}
              onChange={(event) => setInstrumentKey(event.target.value.trim())}
              placeholder="NSE_EQ|INE002A01018"
              required
              maxLength={100}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </label>
          <label className="text-sm text-slate-300">
            Timeframe
            <select
              value={timeframe}
              onChange={(event) => {
                const nextTimeframe = event.target.value as Timeframe;
                const nextDates = dateRangeForTimeframe(nextTimeframe);
                setTimeframe(nextTimeframe);
                setStartDate(nextDates.start);
                setEndDate(nextDates.end);
              }}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            >
              <option value="5m">5 minutes (last 31 days)</option>
              <option value="15m">15 minutes (last 31 days)</option>
              <option value="1h">1 hour (last 92 days)</option>
              <option value="1d">1 day (last 10 years)</option>
            </select>
          </label>
          <label className="text-sm text-slate-300">
            From date
            <input
              type="date"
              value={startDate}
              onChange={(event) => setStartDate(event.target.value)}
              required
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </label>
          <label className="text-sm text-slate-300">
            Through date
            <input
              type="date"
              value={endDate}
              max={latestCompleteDay}
              onChange={(event) => setEndDate(event.target.value)}
              required
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </label>
          <label className="text-sm text-slate-300">
            Candidate strategies
            <input
              type="number"
              value={candidateCount}
              onChange={(event) =>
                setCandidateCount(Number(event.target.value))
              }
              min={1}
              max={30}
              required
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </label>
          <div className="flex items-end">
            <button
              type="submit"
              disabled={loading || !connected}
              className="w-full rounded-lg bg-cyan-600 px-5 py-2.5 font-medium text-white hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? "Fetching candles and backtesting..." : "Run research"}
            </button>
          </div>
        </form>

        <p className="mt-3 text-xs text-slate-500">
          Upstox historical limits apply. At least 300 candles are required for
          the chronological research split; Optuna optimization also requires
          at least 300 candles in the training partition. This research form
          never places orders.
        </p>
        {error && (
          <p
            role="alert"
            className="mt-4 rounded-lg border border-red-800 bg-red-950 p-3 text-sm text-red-300"
          >
            {error}
          </p>
        )}
      </section>

      {result && selected && (
        <>
          <section className="rounded-xl border border-slate-800 bg-slate-900 p-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <h3 className="text-xl font-semibold">
                  Research result: {result.symbol} · {result.timeframe}
                </h3>
                <p className="mt-2 text-sm text-slate-400">
                  {result.candles_count.toLocaleString()} candles from Upstox;
                  {" "}{result.candidate_count} candidate strategies ranked.
                </p>
              </div>
              <span className="rounded-full bg-amber-950 px-3 py-1 text-sm text-amber-300">
                Research only — not approved for trading
              </span>
            </div>

            <p className="mt-4 text-sm text-slate-300">
              {result.selection_method}
            </p>
            <p className="mt-2 text-sm text-slate-400">
              Research run ID: {result.research_run_id}
            </p>
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              <div className="rounded-lg bg-slate-950 p-3 text-sm">
                <p className="font-medium text-cyan-300">Training</p>
                <p className="mt-1 text-slate-400">
                  {new Date(result.training_range.start).toLocaleString()} –{" "}
                  {new Date(result.training_range.end).toLocaleString()}
                  {" · "}{result.training_range.candles} candles
                </p>
              </div>
              <div className="rounded-lg bg-slate-950 p-3 text-sm">
                <p className="font-medium text-cyan-300">Untouched holdout</p>
                <p className="mt-1 text-slate-400">
                  {new Date(result.holdout_range.start).toLocaleString()} –{" "}
                  {new Date(result.holdout_range.end).toLocaleString()}
                  {" · "}{result.holdout_range.candles} candles
                </p>
              </div>
            </div>
          </section>

          <section className="rounded-xl border border-slate-800 bg-slate-900 p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="text-xl font-semibold">
                Top training candidate: {selected.definition.name}
              </h3>
              <span
                className={`rounded-full px-3 py-1 text-sm ${
                  selected.holdout_eligible
                    ? "bg-green-950 text-green-300"
                    : "bg-red-950 text-red-300"
                }`}
              >
                Holdout: {selected.holdout_reason.replace(/_/g, " ")}
              </span>
            </div>

            <div className="mt-4 space-y-2 text-sm text-slate-300">
              <p>
                <span className="text-slate-400">Entry:</span>{" "}
                {formatRuleGroup(selected.definition.entry_rules)}
              </p>
              <p>
                <span className="text-slate-400">Exit:</span>{" "}
                {formatRuleGroup(selected.definition.exit_rules)}
              </p>
              <p>
                Stop loss {selected.definition.risk.stop_loss_percent}% · Take
                profit {selected.definition.risk.take_profit_percent}%
              </p>
              <p className="text-xs text-slate-500">
                Training selection: {selected.training_reason.replace(/_/g, " ")}
              </p>
            </div>

            <h4 className="mb-3 mt-6 font-semibold">Training performance</h4>
            <MetricsGrid metrics={selected.training_metrics} />
            <div className="mt-5 rounded-lg border border-slate-800 bg-slate-950 p-4">
              <h4 className="font-semibold">Optuna validation</h4>
              <p className="mt-2 text-sm text-slate-300">
                {selected.optimization.attempted
                  ? `Ran ${selected.optimization.trials} trials · ${
                      selected.optimization.validation_eligible
                        ? "validation eligible"
                        : "validation rejected"
                    }`
                  : `Not run · ${selected.optimization.reason.replace(/_/g, " ")}`}
              </p>
              {selected.optimization.validation_metrics && (
                <div className="mt-4">
                  <MetricsGrid
                    metrics={selected.optimization.validation_metrics}
                  />
                </div>
              )}
            </div>
            <h4 className="mb-3 mt-6 font-semibold">
              Out-of-sample holdout performance
            </h4>
            <MetricsGrid metrics={selected.holdout_metrics} />

            <div className="mt-6 rounded-lg border border-slate-800 bg-slate-950 p-4">
              <h4 className="mb-3 font-semibold">Holdout equity curve</h4>
              <EquityChart values={selected.holdout_equity_curve} />
            </div>
            <p className="mt-4 text-sm text-amber-300">{result.disclaimer}</p>
          </section>

          {result.training_alternatives.length > 0 && (
            <section className="rounded-xl border border-slate-800 bg-slate-900 p-6">
              <h3 className="text-xl font-semibold">
                Other candidates ranked on training data
              </h3>
              <div className="mt-4 overflow-x-auto">
                <table className="w-full min-w-[600px] text-left text-sm">
                  <thead className="text-slate-400">
                    <tr className="border-b border-slate-700">
                      <th className="py-2 pr-4">Strategy</th>
                      <th className="py-2 pr-4">Training eligibility</th>
                      <th className="py-2 pr-4">Return</th>
                      <th className="py-2 pr-4">Drawdown</th>
                      <th className="py-2">Trades</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.training_alternatives.map((candidate) => (
                      <tr
                        key={candidate.strategy_name}
                        className="border-b border-slate-800"
                      >
                        <td className="py-3 pr-4">{candidate.strategy_name}</td>
                        <td className="py-3 pr-4">
                          {candidate.reason.replace(/_/g, " ")}
                        </td>
                        <td className="py-3 pr-4">
                          {formatPercent(candidate.metrics.total_return)}
                        </td>
                        <td className="py-3 pr-4">
                          {formatPercent(candidate.metrics.max_drawdown)}
                        </td>
                        <td className="py-3">
                          {candidate.metrics.number_of_trades}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
