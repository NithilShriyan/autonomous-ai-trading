export interface Account {
  mode: string;
  initial_capital: string;
  cash: string;
  open_positions: number;
  closed_trades: number;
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
  entry_rules: unknown;
  exit_rules: unknown;
  risk: unknown;
  parameters: Record<string, number>;
}

async function request<T>(
  endpoint: string,
  options?: RequestInit
): Promise<T> {
  const response = await fetch(endpoint, options);

  if (!response.ok) {
    throw new Error(
      `API request failed: ${response.status} ${response.statusText}`
    );
  }

  return (await response.json()) as T;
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
};