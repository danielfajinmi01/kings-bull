-- ============================================================================
-- KingsBull PaperDesk — Lock Bot Controls to Authenticated Owner Only
-- Run this once in Supabase Dashboard -> SQL Editor -> Run
--
-- Keeps live prices, bots, trades, and charts publicly readable (view-only),
-- while blocking anonymous visitors from pausing, resetting, deleting, or
-- creating bots even if they call the Supabase REST API directly.
--
-- The 24/7 Python bot uses SUPABASE_SECRET_KEY (service_role), which bypasses
-- RLS and continues running uninterrupted.
-- ============================================================================

-- 1. Revoke anonymous INSERT permission on bot_commands
revoke insert on public.bot_commands from anon;
grant insert on public.bot_commands to authenticated;

-- 2. Replace permissive insert policy with authenticated-only policy
drop policy if exists "PWA enqueue bot_commands" on public.bot_commands;
drop policy if exists "Authenticated owner enqueue bot_commands" on public.bot_commands;

create policy "Authenticated owner enqueue bot_commands" on public.bot_commands
  for insert
  to authenticated
  with check (auth.role() = 'authenticated');

-- Optional extra lock: uncomment the block below and replace with your email
-- if you want to restrict commands to one specific email address even if
-- another Supabase user is ever created:
--
-- drop policy if exists "Authenticated owner enqueue bot_commands" on public.bot_commands;
-- create policy "Authenticated owner enqueue bot_commands" on public.bot_commands
--   for insert
--   to authenticated
--   with check (lower(auth.jwt() ->> 'email') = lower('your-email@example.com'));
