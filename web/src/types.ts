export interface MarketTick {
  product: string;
  price: number;
  bid: number;
  ask: number;
  open_24h: number | null;
  change_24h_pct: number | null;
  volume_24h: number | null;
  updated_at: string;
}

export interface Bot {
  id: string;
  name: string;
  strategy: 'ema_crossover' | 'rsi_reversion' | 'donchian_breakout' | 'buy_hold' | string;
  product: string;
  timeframe_sec: number;
  starting_capital: number;
  allocation_pct: number;
  fee_rate: number;
  slippage_rate: number;
  stop_loss_pct: number;
  take_profit_pct: number;
  trailing_stop_pct: number;
  max_daily_loss_pct: number;
  cooldown_sec: number;
  status: 'running' | 'paused' | 'circuit_breaker' | string;
  cash: number;
  base_qty: number;
  avg_entry_price: number;
  highest_since_entry: number;
  equity: number;
  net_pnl: number;
  net_return_pct: number;
  peak_equity: number;
  max_drawdown_pct: number;
  day_start_utc: string;
  day_start_equity: number;
  total_fees: number;
  total_slippage: number;
  wins: number;
  losses: number;
  trades_count: number;
  cooldown_until: string | null;
  last_price: number;
  last_bid: number;
  last_ask: number;
  last_signal: string;
  last_reason: string;
  created_at: string;
  updated_at: string;
}

export interface Trade {
  id: string;
  bot_id: string;
  bot_name: string;
  product: string;
  side: 'buy' | 'sell';
  qty: number;
  quote_amount: number;
  price: number;
  mid_price: number;
  fee: number;
  slippage: number;
  realized_pnl: number | null;
  reason: string;
  executed_at: string;
}

export interface EquitySnapshot {
  bot_id: string;
  equity: number;
  cash: number;
  position_value: number;
  price: number;
  drawdown_pct: number;
  recorded_at: string;
}

export type ConnectionMode = 'supabase' | 'local';

export interface ServerMeta {
  mode: string;
  supabase_enabled: boolean;
  supabase_last_sync_at: string | null;
  supabase_last_error: string | null;
  poll_seconds: number;
  cycle_count: number;
  last_cycle_at: string | null;
  last_cycle_error: string | null;
}

export interface AppState {
  connectionMode: ConnectionMode;
  connected: boolean;
  error: string | null;
  lastUpdatedAt: string | null;
  server: ServerMeta | null;
  ticks: MarketTick[];
  bots: Bot[];
  trades: Trade[];
  snapshots: Record<string, EquitySnapshot[]>;
}

export interface CreateBotInput {
  name: string;
  strategy: string;
  product: string;
  timeframe_sec: number;
  starting_capital: number;
  allocation_pct: number;
  fee_rate: number;
  slippage_rate: number;
  stop_loss_pct: number;
  take_profit_pct: number;
  trailing_stop_pct: number;
  max_daily_loss_pct: number;
  cooldown_sec: number;
}

export interface SupabaseRuntimeConfig {
  url: string;
  anonKey: string;
}

export interface AuthUser {
  id: string;
  email: string;
  rememberUntil: number | null;
}
