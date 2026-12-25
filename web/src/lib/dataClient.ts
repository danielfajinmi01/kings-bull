import { createClient, SupabaseClient } from '@supabase/supabase-js';
import {
  AuthUser,
  Bot,
  ConnectionMode,
  CreateBotInput,
  EquitySnapshot,
  MarketTick,
  ServerMeta,
  SupabaseRuntimeConfig,
  Trade,
} from '../types';
import { num } from './format';

const STORAGE_KEY = 'paperdesk_supabase_config_v1';
const AUTH_REMEMBER_KEY = 'paperdesk_auth_remember_v1';
const AUTH_EXPIRES_KEY = 'paperdesk_auth_expires_at_v1';
const SIXTY_DAYS_MS = 60 * 24 * 60 * 60 * 1000;

function getRememberMode(): '60d' | 'session' {
  try {
    return localStorage.getItem(AUTH_REMEMBER_KEY) === 'session' ? 'session' : '60d';
  } catch {
    return '60d';
  }
}

function getRememberExpiry(): number | null {
  try {
    const raw = localStorage.getItem(AUTH_EXPIRES_KEY);
    if (!raw) return null;
    const ts = Number(raw);
    return Number.isFinite(ts) ? ts : null;
  } catch {
    return null;
  }
}

function isRememberWindowExpired(): boolean {
  const exp = getRememberExpiry();
  return exp !== null && Date.now() > exp;
}

const hybridAuthStorage = {
  getItem(key: string): string | null {
    try {
      if (isRememberWindowExpired()) {
        localStorage.removeItem(key);
        localStorage.removeItem(AUTH_EXPIRES_KEY);
        localStorage.removeItem(AUTH_REMEMBER_KEY);
        sessionStorage.removeItem(key);
        return null;
      }
      return sessionStorage.getItem(key) ?? localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  setItem(key: string, value: string): void {
    try {
      if (getRememberMode() === 'session') {
        sessionStorage.setItem(key, value);
        localStorage.removeItem(key);
      } else {
        localStorage.setItem(key, value);
        sessionStorage.removeItem(key);
      }
    } catch {
      // ignore storage quota / private mode failures
    }
  },
  removeItem(key: string): void {
    try {
      localStorage.removeItem(key);
      sessionStorage.removeItem(key);
    } catch {
      // ignore
    }
  },
};

export function getSavedSupabaseConfig(): SupabaseRuntimeConfig {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<SupabaseRuntimeConfig>;
      if (parsed.url && parsed.anonKey) {
        return { url: parsed.url.trim(), anonKey: parsed.anonKey.trim() };
      }
    }
  } catch {
    // ignore storage failures
  }
  const env = import.meta.env as Record<string, string | undefined>;
  const envUrl = (env.VITE_SUPABASE_URL || env.NEXT_PUBLIC_SUPABASE_URL || '').trim();
  const envKey = (
    env.VITE_SUPABASE_ANON_KEY ||
    env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY ||
    env.NEXT_PUBLIC_SUPABASE_ANON_KEY ||
    ''
  ).trim();
  return { url: envUrl, anonKey: envKey };
}

export function saveSupabaseConfig(cfg: SupabaseRuntimeConfig): void {
  const cleaned = { url: cfg.url.trim().replace(/\/+$/, ''), anonKey: cfg.anonKey.trim() };
  if (!cleaned.url || !cleaned.anonKey) {
    localStorage.removeItem(STORAGE_KEY);
  } else {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(cleaned));
  }
}

export function clearSupabaseConfig(): void {
  localStorage.removeItem(STORAGE_KEY);
}

function normalizeTick(row: Record<string, unknown>): MarketTick {
  return {
    product: String(row.product ?? ''),
    price: num(row.price),
    bid: num(row.bid),
    ask: num(row.ask),
    open_24h: row.open_24h != null ? num(row.open_24h) : null,
    change_24h_pct: row.change_24h_pct != null ? num(row.change_24h_pct) : null,
    volume_24h: row.volume_24h != null ? num(row.volume_24h) : null,
    updated_at: String(row.updated_at ?? new Date().toISOString()),
  };
}

function normalizeBot(row: Record<string, unknown>): Bot {
  return {
    id: String(row.id ?? ''),
    name: String(row.name ?? ''),
    strategy: String(row.strategy ?? ''),
    product: String(row.product ?? ''),
    timeframe_sec: num(row.timeframe_sec, 300),
    starting_capital: num(row.starting_capital, 10000),
    allocation_pct: num(row.allocation_pct, 0.25),
    fee_rate: num(row.fee_rate, 0.0025),
    slippage_rate: num(row.slippage_rate, 0.0005),
    stop_loss_pct: num(row.stop_loss_pct, 0.02),
    take_profit_pct: num(row.take_profit_pct, 0.04),
    trailing_stop_pct: num(row.trailing_stop_pct, 0),
    max_daily_loss_pct: num(row.max_daily_loss_pct, 0.05),
    cooldown_sec: num(row.cooldown_sec, 900),
    status: String(row.status ?? 'running'),
    cash: num(row.cash, 10000),
    base_qty: num(row.base_qty, 0),
    avg_entry_price: num(row.avg_entry_price, 0),
    highest_since_entry: num(row.highest_since_entry, 0),
    equity: num(row.equity, 10000),
    net_pnl: num(row.net_pnl, 0),
    net_return_pct: num(row.net_return_pct, 0),
    peak_equity: num(row.peak_equity, 10000),
    max_drawdown_pct: num(row.max_drawdown_pct, 0),
    day_start_utc: String(row.day_start_utc ?? ''),
    day_start_equity: num(row.day_start_equity, 10000),
    total_fees: num(row.total_fees, 0),
    total_slippage: num(row.total_slippage, 0),
    wins: num(row.wins, 0),
    losses: num(row.losses, 0),
    trades_count: num(row.trades_count, 0),
    cooldown_until: row.cooldown_until ? String(row.cooldown_until) : null,
    last_price: num(row.last_price, 0),
    last_bid: num(row.last_bid, 0),
    last_ask: num(row.last_ask, 0),
    last_signal: String(row.last_signal ?? 'HOLD'),
    last_reason: String(row.last_reason ?? ''),
    created_at: String(row.created_at ?? ''),
    updated_at: String(row.updated_at ?? ''),
  };
}

function normalizeTrade(row: Record<string, unknown>): Trade {
  return {
    id: String(row.id ?? ''),
    bot_id: String(row.bot_id ?? ''),
    bot_name: String(row.bot_name ?? ''),
    product: String(row.product ?? ''),
    side: row.side === 'sell' ? 'sell' : 'buy',
    qty: num(row.qty),
    quote_amount: num(row.quote_amount),
    price: num(row.price),
    mid_price: num(row.mid_price),
    fee: num(row.fee),
    slippage: num(row.slippage),
    realized_pnl: row.realized_pnl != null ? num(row.realized_pnl) : null,
    reason: String(row.reason ?? ''),
    executed_at: String(row.executed_at ?? ''),
  };
}

function normalizeSnapshot(row: Record<string, unknown>): EquitySnapshot {
  return {
    bot_id: String(row.bot_id ?? ''),
    equity: num(row.equity),
    cash: num(row.cash),
    position_value: num(row.position_value),
    price: num(row.price),
    drawdown_pct: num(row.drawdown_pct),
    recorded_at: String(row.recorded_at ?? ''),
  };
}

export interface SnapshotPayload {
  connectionMode: ConnectionMode;
  server: ServerMeta | null;
  ticks: MarketTick[];
  bots: Bot[];
  trades: Trade[];
  snapshots: Record<string, EquitySnapshot[]>;
}

export class PaperDataClient {
  public readonly mode: ConnectionMode;
  private supabase: SupabaseClient | null = null;
  private localBase: string;

  constructor(supabaseCfg: SupabaseRuntimeConfig) {
    this.localBase =
      ((import.meta.env.VITE_LOCAL_API_URL as string | undefined) || '').replace(/\/+$/, '');
    if (supabaseCfg.url && supabaseCfg.anonKey) {
      this.mode = 'supabase';
      this.supabase = createClient(supabaseCfg.url, supabaseCfg.anonKey, {
        auth: {
          persistSession: true,
          autoRefreshToken: true,
          detectSessionInUrl: true,
          storage: hybridAuthStorage,
        },
      });
    } else {
      this.mode = 'local';
    }
  }

  async getAuthUser(): Promise<AuthUser | null> {
    if (this.mode !== 'supabase' || !this.supabase) return null;
    if (isRememberWindowExpired()) {
      await this.signOut();
      return null;
    }
    const { data, error } = await this.supabase.auth.getSession();
    if (error || !data.session?.user) return null;
    return {
      id: data.session.user.id,
      email: data.session.user.email || 'Owner',
      rememberUntil: getRememberExpiry(),
    };
  }

  onAuthStateChange(onChange: (user: AuthUser | null) => void): () => void {
    if (this.mode !== 'supabase' || !this.supabase) {
      return () => {};
    }
    const { data } = this.supabase.auth.onAuthStateChange((_event, session) => {
      if (!session?.user || isRememberWindowExpired()) {
        onChange(null);
        return;
      }
      onChange({
        id: session.user.id,
        email: session.user.email || 'Owner',
        rememberUntil: getRememberExpiry(),
      });
    });
    return () => {
      data.subscription.unsubscribe();
    };
  }

  async signIn(email: string, password: string, remember60Days = true): Promise<AuthUser> {
    if (this.mode !== 'supabase' || !this.supabase) {
      throw new Error('Supabase connection is required for Owner Login.');
    }
    const rememberUntil = remember60Days ? Date.now() + SIXTY_DAYS_MS : null;
    try {
      localStorage.setItem(AUTH_REMEMBER_KEY, remember60Days ? '60d' : 'session');
      if (rememberUntil !== null) {
        localStorage.setItem(AUTH_EXPIRES_KEY, String(rememberUntil));
      } else {
        localStorage.removeItem(AUTH_EXPIRES_KEY);
      }
    } catch {
      // ignore storage errors
    }

    const { data, error } = await this.supabase.auth.signInWithPassword({
      email,
      password,
    });
    if (error || !data.user) {
      throw new Error(error?.message || 'Invalid email or password');
    }
    return {
      id: data.user.id,
      email: data.user.email || email,
      rememberUntil,
    };
  }

  async signOut(): Promise<void> {
    try {
      localStorage.removeItem(AUTH_EXPIRES_KEY);
      localStorage.removeItem(AUTH_REMEMBER_KEY);
    } catch {
      // ignore
    }
    if (this.supabase) {
      await this.supabase.auth.signOut();
    }
  }

  async fetchState(): Promise<SnapshotPayload> {
    if (this.mode === 'supabase' && this.supabase) {
      const [ticksRes, botsRes, tradesRes, snapsRes] = await Promise.all([
        this.supabase.from('market_ticks').select('*').order('product', { ascending: true }),
        this.supabase.from('bots').select('*').order('created_at', { ascending: true }),
        this.supabase.from('trades').select('*').order('executed_at', { ascending: false }).limit(120),
        this.supabase
          .from('equity_snapshots')
          .select('bot_id,equity,cash,position_value,price,drawdown_pct,recorded_at')
          .order('recorded_at', { ascending: false })
          .limit(800),
      ]);

      const firstErr = ticksRes.error || botsRes.error || tradesRes.error || snapsRes.error;
      if (firstErr) {
        throw new Error(`Supabase query failed: ${firstErr.message}`);
      }

      const grouped: Record<string, EquitySnapshot[]> = {};
      for (const row of (snapsRes.data || []).reverse()) {
        const snap = normalizeSnapshot(row as Record<string, unknown>);
        if (!grouped[snap.bot_id]) grouped[snap.bot_id] = [];
        grouped[snap.bot_id].push(snap);
      }

      return {
        connectionMode: 'supabase',
        server: null,
        ticks: (ticksRes.data || []).map((r) => normalizeTick(r as Record<string, unknown>)),
        bots: (botsRes.data || []).map((r) => normalizeBot(r as Record<string, unknown>)),
        trades: (tradesRes.data || []).map((r) => normalizeTrade(r as Record<string, unknown>)),
        snapshots: grouped,
      };
    }

    const res = await fetch(`${this.localBase}/api/state`, { cache: 'no-store' });
    const contentType = res.headers.get('content-type') || '';
    if (!res.ok || !contentType.includes('application/json')) {
      throw new Error(
        'No local bot API at /api/state. Click "Connect Supabase" in the top bar (or set VITE_SUPABASE_URL / NEXT_PUBLIC_SUPABASE_URL on Vercel).'
      );
    }
    const json = (await res.json()) as {
      server: ServerMeta;
      ticks: Record<string, unknown>[];
      bots: Record<string, unknown>[];
      trades: Record<string, unknown>[];
      snapshots: Record<string, Record<string, unknown>[]>;
    };

    const grouped: Record<string, EquitySnapshot[]> = {};
    for (const [botId, arr] of Object.entries(json.snapshots || {})) {
      grouped[botId] = arr.map(normalizeSnapshot);
    }

    return {
      connectionMode: 'local',
      server: json.server,
      ticks: (json.ticks || []).map(normalizeTick),
      bots: (json.bots || []).map(normalizeBot),
      trades: (json.trades || []).map(normalizeTrade),
      snapshots: grouped,
    };
  }

  subscribeRealtime(onChange: () => void): () => void {
    if (this.mode !== 'supabase' || !this.supabase) {
      return () => {};
    }
    let timer: number | undefined;
    const debounced = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(onChange, 250);
    };

    const channel = this.supabase
      .channel('paperdesk-live')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'market_ticks' }, debounced)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'bots' }, debounced)
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'trades' }, debounced)
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'equity_snapshots' }, debounced)
      .subscribe();

    return () => {
      window.clearTimeout(timer);
      this.supabase?.removeChannel(channel);
    };
  }

  async sendBotAction(botId: string, action: 'pause' | 'resume' | 'reset' | 'delete'): Promise<void> {
    if (this.mode === 'supabase' && this.supabase) {
      const user = await this.getAuthUser();
      if (!user) {
        throw new Error('Owner login required to manage bots.');
      }
      const { error } = await this.supabase.from('bot_commands').insert({
        action,
        bot_id: botId,
        payload: {},
      });
      if (error) {
        if (error.code === '42501' || /row-level security|permission/i.test(error.message)) {
          throw new Error('Not authorized to control bots. Sign in with the owner account.');
        }
        throw new Error(error.message);
      }
      return;
    }

    if (action === 'delete') {
      const res = await fetch(`${this.localBase}/api/bots/${encodeURIComponent(botId)}`, {
        method: 'DELETE',
      });
      if (!res.ok) throw new Error(`Failed to delete bot (HTTP ${res.status})`);
      return;
    }

    const res = await fetch(`${this.localBase}/api/bots/${encodeURIComponent(botId)}/${action}`, {
      method: 'POST',
    });
    if (!res.ok) throw new Error(`Failed to ${action} bot (HTTP ${res.status})`);
  }

  async createBot(input: CreateBotInput): Promise<void> {
    if (this.mode === 'supabase' && this.supabase) {
      const user = await this.getAuthUser();
      if (!user) {
        throw new Error('Owner login required to create bots.');
      }
      const { error } = await this.supabase.from('bot_commands').insert({
        action: 'create',
        payload: input,
      });
      if (error) {
        if (error.code === '42501' || /row-level security|permission/i.test(error.message)) {
          throw new Error('Not authorized to create bots. Sign in with the owner account.');
        }
        throw new Error(error.message);
      }
      return;
    }

    const res = await fetch(`${this.localBase}/api/bots`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.error || `Failed to create bot (HTTP ${res.status})`);
    }
  }

  async forceTick(): Promise<void> {
    if (this.mode !== 'local') return;
    await fetch(`${this.localBase}/api/tick`, { method: 'POST' });
  }
}
