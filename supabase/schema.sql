-- ============================================================================
-- Paper Trading Bot — Supabase Free Schema
-- Paste this entire file into Supabase Dashboard -> SQL Editor -> Run
-- ============================================================================

-- 1. Latest live market prices (1 row per crypto pair, upserted in place)
create table if not exists public.market_ticks (
  product text primary key,
  price numeric(20, 8) not null,
  bid numeric(20, 8) not null,
  ask numeric(20, 8) not null,
  open_24h numeric(20, 8),
  change_24h_pct numeric(10, 4),
  volume_24h numeric(24, 8),
  updated_at timestamptz not null default now()
);

-- 2. Paper trading bots (one row per simulated wallet / strategy)
create table if not exists public.bots (
  id text primary key,
  name text not null,
  strategy text not null,
  product text not null,
  timeframe_sec integer not null default 300,
  starting_capital numeric(20, 4) not null default 10000,
  allocation_pct numeric(8, 4) not null default 0.25,
  fee_rate numeric(8, 6) not null default 0.0025,
  slippage_rate numeric(8, 6) not null default 0.0005,
  stop_loss_pct numeric(8, 4) not null default 0.02,
  take_profit_pct numeric(8, 4) not null default 0.04,
  trailing_stop_pct numeric(8, 4) not null default 0.0,
  max_daily_loss_pct numeric(8, 4) not null default 0.05,
  cooldown_sec integer not null default 900,
  status text not null default 'running', -- running | paused | circuit_breaker
  cash numeric(20, 8) not null default 10000,
  base_qty numeric(24, 10) not null default 0,
  avg_entry_price numeric(20, 8) not null default 0,
  highest_since_entry numeric(20, 8) not null default 0,
  equity numeric(20, 4) not null default 10000,
  net_pnl numeric(20, 4) not null default 0,
  net_return_pct numeric(12, 4) not null default 0,
  peak_equity numeric(20, 4) not null default 10000,
  max_drawdown_pct numeric(10, 4) not null default 0,
  day_start_utc text not null default '',
  day_start_equity numeric(20, 4) not null default 10000,
  total_fees numeric(20, 6) not null default 0,
  total_slippage numeric(20, 6) not null default 0,
  wins integer not null default 0,
  losses integer not null default 0,
  trades_count integer not null default 0,
  cooldown_until timestamptz,
  last_price numeric(20, 8) not null default 0,
  last_bid numeric(20, 8) not null default 0,
  last_ask numeric(20, 8) not null default 0,
  last_signal text not null default 'HOLD',
  last_reason text not null default 'Initializing...',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- 3. Immutable simulated fill ledger
create table if not exists public.trades (
  id text primary key,
  bot_id text not null references public.bots(id) on delete cascade,
  bot_name text not null,
  product text not null,
  side text not null check (side in ('buy', 'sell')),
  qty numeric(24, 10) not null,
  quote_amount numeric(20, 6) not null,
  price numeric(20, 8) not null,
  mid_price numeric(20, 8) not null,
  fee numeric(20, 6) not null,
  slippage numeric(20, 6) not null,
  realized_pnl numeric(20, 6),
  reason text not null,
  executed_at timestamptz not null default now()
);

create index if not exists idx_trades_bot_time on public.trades (bot_id, executed_at desc);
create index if not exists idx_trades_time on public.trades (executed_at desc);

-- 4. Equity curve snapshots (throttled to keep Supabase Free storage tiny)
create table if not exists public.equity_snapshots (
  id bigint generated always as identity primary key,
  bot_id text not null references public.bots(id) on delete cascade,
  equity numeric(20, 4) not null,
  cash numeric(20, 4) not null,
  position_value numeric(20, 4) not null,
  price numeric(20, 8) not null,
  drawdown_pct numeric(10, 4) not null default 0,
  recorded_at timestamptz not null default now()
);

create index if not exists idx_equity_bot_time on public.equity_snapshots (bot_id, recorded_at desc);

-- 5. Remote command queue so the PWA can pause/resume/reset/create bots from anywhere
create table if not exists public.bot_commands (
  id bigint generated always as identity primary key,
  action text not null check (action in ('pause', 'resume', 'reset', 'create', 'delete')),
  bot_id text,
  payload jsonb not null default '{}'::jsonb,
  status text not null default 'pending' check (status in ('pending', 'done', 'error')),
  error_message text,
  created_at timestamptz not null default now(),
  processed_at timestamptz
);

create index if not exists idx_commands_status on public.bot_commands (status, created_at asc);

-- ============================================================================
-- Row Level Security (RLS)
-- The Python bot uses the service_role key (bypasses RLS) to write ticks,
-- bots, trades, and snapshots. The PWA uses the anon key to read live data
-- and queue bot commands.
-- NOTE: If you deploy the PWA publicly, add Supabase Auth and tighten the
-- bot_commands insert policy to `auth.role() = 'authenticated'`.
-- ============================================================================

-- Explicit table & sequence grants (required on newer Supabase projects)
grant usage on schema public to anon, authenticated, service_role;
grant select on public.market_ticks, public.bots, public.trades, public.equity_snapshots, public.bot_commands to anon, authenticated;
revoke insert on public.bot_commands from anon;
grant insert on public.bot_commands to authenticated;
grant usage, select on all sequences in schema public to anon, authenticated;
grant all on all tables in schema public to service_role;
grant all on all sequences in schema public to service_role;

alter table public.market_ticks enable row level security;
alter table public.bots enable row level security;
alter table public.trades enable row level security;
alter table public.equity_snapshots enable row level security;
alter table public.bot_commands enable row level security;

drop policy if exists "Public read market_ticks" on public.market_ticks;
create policy "Public read market_ticks" on public.market_ticks
  for select using (true);

drop policy if exists "Public read bots" on public.bots;
create policy "Public read bots" on public.bots
  for select using (true);

drop policy if exists "Public read trades" on public.trades;
create policy "Public read trades" on public.trades
  for select using (true);

drop policy if exists "Public read equity_snapshots" on public.equity_snapshots;
create policy "Public read equity_snapshots" on public.equity_snapshots
  for select using (true);

drop policy if exists "Public read bot_commands" on public.bot_commands;
create policy "Public read bot_commands" on public.bot_commands
  for select using (true);

drop policy if exists "PWA enqueue bot_commands" on public.bot_commands;
drop policy if exists "Authenticated owner enqueue bot_commands" on public.bot_commands;
create policy "Authenticated owner enqueue bot_commands" on public.bot_commands
  for insert to authenticated with check (auth.role() = 'authenticated');

-- ============================================================================
-- Enable Supabase Realtime so the PWA updates live without polling
-- ============================================================================

do $$
begin
  if not exists (
    select 1 from pg_publication_tables
    where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'market_ticks'
  ) then
    alter publication supabase_realtime add table public.market_ticks;
  end if;

  if not exists (
    select 1 from pg_publication_tables
    where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'bots'
  ) then
    alter publication supabase_realtime add table public.bots;
  end if;

  if not exists (
    select 1 from pg_publication_tables
    where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'trades'
  ) then
    alter publication supabase_realtime add table public.trades;
  end if;

  if not exists (
    select 1 from pg_publication_tables
    where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'equity_snapshots'
  ) then
    alter publication supabase_realtime add table public.equity_snapshots;
  end if;
end $$;
