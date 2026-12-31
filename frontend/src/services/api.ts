export interface Account {
  mode: string;
  initial_capital: string;
  cash: string;
  open_positions: number;
  closed_trades: number;
  position_book_value: string;
  realized_pnl: string;
  daily_realized_pnl: string;
  emergency_stopped: boolean;
  safety_locked: boolean;
  safety_lock_reason: string;
}

export interface Position {
  symbol: string;
  quantity: number;
  entry_price: string;
  entry_time: string;
}

export interface Trade {
  symbol: string;
  quantity: number;
  entry_price: string;
  exit_price: string;
  net_pnl: string;
  gross_pnl: string;
  entry_cost: string;
  exit_cost: string;
  closed_at: string;
  exit_reason: string;
}

export interface MarketRegime {
  data_source: string;
  instrument: string;
  trend: string;
  volatility: string;
  breakout: boolean;
  confidence: number;
  explanation: string;
}

export interface GeneratedStrategy {
  name: string;
  version: number;
  trading_style: string;
  entry_rules: StrategyRuleGroup;
  exit_rules: StrategyRuleGroup;
  risk: {
    stop_loss_percent: number;
    take_profit_percent: number;
    trailing_stop_percent?: number | null;
  };
  parameters: Record<string, number>;
}

export interface StrategyRuleGroup {
  operator: string;
  conditions: {
    left: string;
    operator: string;
    right: string | number;
  }[];
}

export interface BacktestMetrics {
  net_profit: number;
  total_return: number;
  win_rate: number;
  profit_factor: number | null;
  max_drawdown: number;
  sharpe_ratio_unannualized: number | null;
  average_profit: number;
  average_loss: number;
  number_of_trades: number;
  expectancy: number;
  total_trading_costs: number;
}

export interface RankedResearchCandidate {
  strategy_name: string;
  score: number;
  eligible: boolean;
  reason: string;
  metrics: BacktestMetrics;
}

export interface StrategyResearchResult {
  research_run_id: string;
  data_source: string;
  symbol: string;
  instrument_key: string;
  timeframe: string;
  candles_count: number;
  candidate_count: number;
  selection_method: string;
  training_range: {
    start: string;
    end: string;
    candles: number;
  };
  holdout_range: {
    start: string;
    end: string;
    candles: number;
  };
  selected_strategy: {
    definition: GeneratedStrategy;
    training_score: number;
    training_eligible: boolean;
    training_reason: string;
    training_metrics: BacktestMetrics;
    holdout_score: number;
    holdout_eligible: boolean;
    holdout_reason: string;
    holdout_metrics: BacktestMetrics;
    optimization: {
      attempted: boolean;
      reason: string;
      trials: number;
      validation_eligible: boolean;
      validation_score?: number;
      validation_metrics?: BacktestMetrics;
      best_parameters?: Record<string, number>;
    };
    holdout_equity_curve: number[];
  };
  training_alternatives: RankedResearchCandidate[];
  disclaimer: string;
}

export interface UpstoxStatus {
  configured: boolean;
  connected: boolean;
  live_orders_enabled: boolean;
  live_trading_enabled: boolean;
  admin_token_configured: boolean;
}

export interface AngelOneInstrument {
  tradingsymbol: string;
  symboltoken: string;
}

export interface AngelOneStatus {
  configured: boolean;
  connected: boolean;
  automatic_login_configured: boolean;
  live_orders_enabled: false;
}

export interface AngelOneProfile {
  client_code: string;
  exchanges: string[];
  source: "ANGELONE_SMARTAPI";
  live_orders_enabled: false;
}

export interface AngelOneReadOnlyAccount {
  source: "ANGELONE_SMARTAPI";
  funds: Record<string, unknown>;
}

export interface AngelOneReadOnlyList {
  source: "ANGELONE_SMARTAPI";
  positions?: Record<string, unknown>[];
  orders?: Record<string, unknown>[];
}

export interface UpstoxFunds {
  source: "UPSTOX_REAL_ACCOUNT";
  available_to_trade: string;
  cash_available_to_trade: string;
  pledge_available_to_trade: string;
  fetched_at: string;
}

export interface LiveOrderReview {
  approval_id: string;
  symbol: string;
  instrument_key: string;
  side: "BUY" | "SELL";
  quantity: number;
  order_type: "LIMIT";
  product: "I";
  validity: "DAY";
  limit_price: string;
  quote_price: string;
  quote_timestamp: string;
  notional_value: string;
  status: string;
  created_at: string;
  expires_at: string;
  upstox_order_id: string | null;
  broker_status: string | null;
  filled_quantity: number;
  pending_quantity: number;
  average_price: string | null;
  status_message: string | null;
  error_code: string | null;
}

async function request<T>(
  endpoint: string,
  options?: RequestInit
): Promise<T> {
  const response = await fetch(endpoint, options);

  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const error = (await response.json()) as { detail?: string };
      if (error.detail) detail = error.detail;
    } catch {
      // Keep the HTTP status when the server does not return JSON.
    }
    throw new Error(
      `API request failed: ${detail}`
    );
  }

  return (await response.json()) as T;
}

function adminOptions(token: string, options?: RequestInit): RequestInit {
  const headers = new Headers(options?.headers);
  headers.set("Authorization", `Bearer ${token}`);
  return {
    ...options,
    headers,
  };
}

export const tradingApi = {
  account: (): Promise<Account> =>
    request<Account>("/api/account"),

  positions: (): Promise<Position[]> =>
    request<Position[]>("/api/positions"),

  trades: (): Promise<Trade[]> =>
    request<Trade[]>("/api/trades"),

  strategies: (count: number = 5): Promise<GeneratedStrategy[]> =>
    request<GeneratedStrategy[]>(
      `/api/strategies/generate?count=${count}`
    ),

  researchStrategies: (
    token: string,
    research: {
      symbol: string;
      instrument_key: string;
      timeframe: "5m" | "15m" | "1h" | "1d";
      start_date: string;
      end_date: string;
      candidate_count: number;
      optimization_trials?: number;
    }
  ): Promise<StrategyResearchResult> =>
    request<StrategyResearchResult>(
      "/api/research/strategies",
      adminOptions(token, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(research),
      })
    ),

  regime: (instrument: string): Promise<MarketRegime> =>
    request<MarketRegime>("/api/market-regime", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        instrument,
        timeframe: "5m",
      }),
    }),

  upstoxStatus: (): Promise<UpstoxStatus> =>
    request<UpstoxStatus>("/api/upstox/status"),

  connectUpstox: (token: string): Promise<{ authorization_url: string }> =>
    request<{ authorization_url: string }>(
      "/api/upstox/connect",
      adminOptions(token)
    ),

  disconnectUpstox: (token: string): Promise<{ connected: boolean }> =>
    request<{ connected: boolean }>(
      "/api/upstox/disconnect",
      adminOptions(token, { method: "POST" })
    ),

  upstoxProfile: (
    token: string
  ): Promise<{
    user_name: string | null;
    is_active: boolean | null;
    exchanges: string[];
    products: string[];
    order_types: string[];
  }> =>
    request("/api/upstox/profile", adminOptions(token)),

  upstoxFunds: (token: string): Promise<UpstoxFunds> =>
    request<UpstoxFunds>("/api/upstox/funds", adminOptions(token)),

  previewUpstoxOrder: (
    token: string,
    order: {
      symbol: string;
      instrument_key: string;
      side: "BUY" | "SELL";
      quantity: number;
      limit_price?: string;
    }
  ): Promise<LiveOrderReview> =>
    request<LiveOrderReview>(
      "/api/upstox/orders/preview",
      adminOptions(token, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(order),
      })
    ),

  placeReviewedUpstoxOrder: (
    token: string,
    approvalId: string
  ): Promise<LiveOrderReview> =>
    request<LiveOrderReview>(
      `/api/upstox/orders/${approvalId}/place`,
      adminOptions(token, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm: true }),
      })
    ),

  cancelUpstoxOrderReview: (
    token: string,
    approvalId: string
  ): Promise<LiveOrderReview> =>
    request<LiveOrderReview>(
      `/api/upstox/orders/${approvalId}/cancel`,
      adminOptions(token, { method: "POST" })
    ),

  refreshUpstoxOrderStatus: (
    token: string,
    approvalId: string
  ): Promise<LiveOrderReview> =>
    request<LiveOrderReview>(
      `/api/upstox/orders/${approvalId}/status`,
      adminOptions(token)
    ),

  upstoxOrders: (token: string): Promise<LiveOrderReview[]> =>
    request<LiveOrderReview[]>(
      "/api/upstox/orders",
      adminOptions(token)
    ),

  angelOneStatus: (): Promise<AngelOneStatus> =>
    request<AngelOneStatus>("/api/angelone/status"),

  connectAngelOne: (
    token: string,
    credentials: { client_code: string; pin: string; totp: string }
  ): Promise<{ connected: true; live_orders_enabled: false }> =>
    request("/api/angelone/connect", adminOptions(token, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(credentials),
    })),

  connectAngelOneAutomatically: (
    token: string
  ): Promise<{ connected: true; live_orders_enabled: false }> =>
    request(
      "/api/angelone/connect/automatic",
      adminOptions(token, { method: "POST" })
    ),

  angelOneProfile: (token: string): Promise<AngelOneProfile> =>
    request<AngelOneProfile>(
      "/api/angelone/profile",
      adminOptions(token)
    ),

  angelOneFunds: (token: string): Promise<AngelOneReadOnlyAccount> =>
    request<AngelOneReadOnlyAccount>(
      "/api/angelone/funds",
      adminOptions(token)
    ),

  angelOnePositions: (token: string): Promise<AngelOneReadOnlyList> =>
    request<AngelOneReadOnlyList>(
      "/api/angelone/positions",
      adminOptions(token)
    ),

  angelOneOrders: (token: string): Promise<AngelOneReadOnlyList> =>
    request<AngelOneReadOnlyList>(
      "/api/angelone/orders",
      adminOptions(token)
    ),

  angelOneSearch: (
    token: string,
    text: string
  ): Promise<{ instruments: AngelOneInstrument[] }> =>
    request(
      `/api/angelone/instruments/search?${new URLSearchParams({ search_text: text })}`,
      adminOptions(token)
    ),

  angelOneQuote: (
    token: string,
    instrument: AngelOneInstrument
  ): Promise<{ quote: Record<string, unknown> }> =>
    request(
      `/api/angelone/quote?${new URLSearchParams({
        symbol: instrument.tradingsymbol,
        symbol_token: instrument.symboltoken,
      })}`,
      adminOptions(token)
    ),

  angelOneCandles: (
    token: string,
    query: { symbol_token: string; interval: string; from_date: string; to_date: string }
  ): Promise<{ candles: [string, number, number, number, number, number][] }> =>
    request(
      `/api/angelone/candles?${new URLSearchParams(query)}`,
      adminOptions(token)
    ),

  disconnectAngelOne: (
    token: string
  ): Promise<{ connected: false }> =>
    request("/api/angelone/disconnect", adminOptions(token, {
      method: "POST",
    })),
};