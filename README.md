# kings-bull — PaperDesk Live Crypto Paper-Trading Bot (PWA + Supabase Free)

24/7 **dummy-money** crypto paper-trading bot that runs transparent strategies against **real live Coinbase Exchange bid/ask rates**, syncs state to **Supabase Free (Realtime)**, and displays live P&L, return curves, and trade fills in an installable **Progressive Web App (PWA)**.

> **Zero real money & zero exchange API keys.** Simulated fills include real bid/ask spread, slippage, exchange fees, tick-level stop-loss/take-profit, trailing stops, cooldowns, and a max daily loss circuit breaker.

---

## Architecture

```
Python Bot Runner (Render Free / Local)
   │  fetches live Coinbase ticks & closed candles every 10s
   ▼
Supabase Free (PostgreSQL + Realtime)
   │  streams live updates & receives PWA commands
   ▼
Installable PWA on Vercel (web/)
```

---

## 1. Supabase Free Setup

1. Create a free project at [supabase.com](https://supabase.com).
2. Open **SQL Editor**, paste [`supabase/schema.sql`](supabase/schema.sql), and click **Run**.
3. Grab your keys from **Project Settings → API Keys**:
   - **Project URL** (`https://<id>.supabase.co`)
   - **Publishable / Anon key** (`sb_publishable_...`) → safe for the PWA (`web/`)
   - **Secret key** (`sb_secret_...`) → server-only for the Python bot (`bot/`)
4. **Lock down bot controls (Owner Login):**
   - In Supabase Dashboard → **Authentication → Sign In / Providers → Email**, disable **Allow new users to sign up** so strangers cannot register.
   - In **Authentication → Users → Add user → Create new user**, create your own email + password (with **Auto Confirm User** checked).
   - If upgrading an existing database, run [`supabase/enable_auth_rls.sql`](supabase/enable_auth_rls.sql) in **SQL Editor** so anonymous visitors can view the dashboard read-only while only your signed-in account can pause, reset, delete, or create bots (with 60-day device persistence).

---

## 2. Deploy Live (Free Stack)

### A. PWA Dashboard on Vercel
1. Import this repo into [vercel.com](https://vercel.com).
2. Set **Root Directory** to `web`.
3. Add environment variables:
   - `VITE_SUPABASE_URL` = your Supabase Project URL
   - `VITE_SUPABASE_ANON_KEY` = your Supabase Publishable key (`sb_publishable_...`)
4. Deploy → open the HTTPS URL on your phone → tap **Add to Home Screen** to install the PWA.

### B. 24/7 Bot Runner on Render Free
1. In [render.com](https://render.com), click **New → Blueprint** (uses [`render.yaml`](render.yaml) + [`Dockerfile`](Dockerfile)) and select this repo.
2. Add environment variables:
   - `SUPABASE_URL` = your Supabase Project URL
   - `SUPABASE_SECRET_KEY` = your Supabase Secret key (`sb_secret_...`)
3. Deploy → verify `https://<your-render-app>.onrender.com/api/health` returns `"ok": true`.
4. *(Keep awake 24/7 on Render Free)* Add a free 10-minute HTTP GET monitor at [cron-job.org](https://cron-job.org) pointing to `https://<your-render-app>.onrender.com/api/health`.
5. *(Optional: Telegram trade & risk alerts)* In Telegram, message `@BotFather` → `/newbot` to get `TELEGRAM_BOT_TOKEN`, send one message to your new bot, then grab your numeric chat ID (e.g. via `@userinfobot`). Add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` to Render env vars and redeploy. Leave blank to keep alerts safely disabled.

---

## 3. Run Locally

```bash
# Terminal 1 — Python 3 stdlib-only bot engine (no pip install needed)
cp .env.example .env   # optional: fill Supabase creds or leave blank for local SQLite
python3 -m bot.server

# Terminal 2 — PWA dev server
cd web && npm install && npm run dev
```

Open `http://localhost:5173`.

---

## 4. Tests & Backtesting

```bash
# Run all unit tests
python3 -m unittest -v test_paper.py bot/test_bot.py

# Compare strategies on live Coinbase historical candles (or offline with --candles-json)
python3 -m bot.backtest --product BTC-USD --granularity 3600

# Multi-year walk-forward backtest across consecutive windows (cached in data/history/)
python3 -m bot.research --days 730

# Monte Carlo bootstrap luck/drawdown test + maker/taker fee & slippage stress test
python3 -m bot.research --days 730 --monte-carlo --stress-fees

# Offline strategy research lab (vol sizing, 1d+6h filter, Supertrend, BB squeeze)
python3 -m bot.experiments --days 730
```

---

## Legacy Single-File Hourly Trial (`paper.py`)

The original standalone hourly BTC-USD forward simulator (`paper.py`, `test_paper.py`, `config.json`, `candles.json`, `report.json`) is preserved untouched. Run with `python3 paper.py update --dir .` or initialize a new trial directory with `python3 paper.py init --dir NEW_TRIAL`.
