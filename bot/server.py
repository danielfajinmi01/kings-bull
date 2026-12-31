"""24/7 live paper-trading daemon + local JSON API server (stdlib only)."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal as D
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import signal
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid

from .alerts import TelegramNotifier
from .engine import BotState, _execute_sell, _revalue, count_consecutive_losses, step_bot
from .market import ALLOWED_GRANULARITIES, CoinbaseFeed, SUPPORTED_PRODUCTS, Tick
from .storage import PaperStore, SupabaseSync, load_dotenv
from .strategies import STRATEGY_META

ROOT_DIR = Path(__file__).resolve().parent.parent


def _slug_id(name: str, product: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", f"{product}-{name}".lower()).strip("-")[:32]
    return f"{base or 'bot'}-{uuid.uuid4().hex[:6]}"


def _validate_bot_payload(payload: Dict[str, Any]) -> BotState:
    name = str(payload.get("name", "")).strip() or "Custom Paper Bot"
    strategy = str(payload.get("strategy", "ema_crossover")).strip()
    if strategy not in STRATEGY_META:
        raise ValueError(f"Unsupported strategy '{strategy}'")

    product = str(payload.get("product", "BTC-USD")).strip().upper()
    if product not in SUPPORTED_PRODUCTS:
        raise ValueError(f"Unsupported product '{product}'. Allowed: {', '.join(SUPPORTED_PRODUCTS)}")

    timeframe_sec = int(payload.get("timeframe_sec", 21600))
    if timeframe_sec not in ALLOWED_GRANULARITIES:
        raise ValueError(f"Unsupported timeframe {timeframe_sec}. Allowed: {ALLOWED_GRANULARITIES}")

    starting_capital = D(str(payload.get("starting_capital", "10000")))
    if starting_capital < D("100") or starting_capital > D("10000000"):
        raise ValueError("starting_capital must be between $100 and $10,000,000")

    allocation_pct = D(str(payload.get("allocation_pct", "0.25")))
    if allocation_pct <= D("0") or allocation_pct > D("1"):
        raise ValueError("allocation_pct must be in (0, 1]")

    fee_rate = D(str(payload.get("fee_rate", "0.0025")))
    slippage_rate = D(str(payload.get("slippage_rate", "0.0005")))
    stop_loss_pct = D(str(payload.get("stop_loss_pct", "0.07")))
    take_profit_pct = D(str(payload.get("take_profit_pct", "0")))
    trailing_stop_pct = D(str(payload.get("trailing_stop_pct", "0")))
    max_daily_loss_pct = D(str(payload.get("max_daily_loss_pct", "0.05")))
    cooldown_sec = max(0, int(payload.get("cooldown_sec", 43200)))

    for label, val in [
        ("fee_rate", fee_rate),
        ("slippage_rate", slippage_rate),
        ("stop_loss_pct", stop_loss_pct),
        ("take_profit_pct", take_profit_pct),
        ("trailing_stop_pct", trailing_stop_pct),
        ("max_daily_loss_pct", max_daily_loss_pct),
    ]:
        if val < D("0") or val > D("0.5"):
            raise ValueError(f"{label} must be between 0 and 0.5")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    bot = BotState(
        id=str(payload.get("id") or _slug_id(name, product)),
        name=name[:60],
        strategy=strategy,
        product=product,
        timeframe_sec=timeframe_sec,
        starting_capital=starting_capital,
        allocation_pct=allocation_pct,
        fee_rate=fee_rate,
        slippage_rate=slippage_rate,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        trailing_stop_pct=trailing_stop_pct,
        max_daily_loss_pct=max_daily_loss_pct,
        cooldown_sec=cooldown_sec,
        cash=starting_capital,
        equity=starting_capital,
        peak_equity=starting_capital,
        day_start_utc=today,
        day_start_equity=starting_capital,
    )
    return bot


class BotRunner:
    """Coordinates live Coinbase polling, strategy evaluation, and persistence."""

    def __init__(
        self,
        store: PaperStore,
        feed: CoinbaseFeed,
        poll_seconds: int = 10,
        snapshot_seconds: int = 60,
        notifier: Optional[TelegramNotifier] = None,
        portfolio_max_dd_pct: D = D("0.10"),
    ):
        self.store = store
        self.feed = feed
        self.notifier = notifier if notifier is not None else TelegramNotifier()
        self.portfolio_max_dd_pct = max(D("0"), portfolio_max_dd_pct)
        self.poll_seconds = max(3, poll_seconds)
        self.snapshot_seconds = max(15, snapshot_seconds)
        self._cycle_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_snapshot_ts: Dict[str, float] = {}
        self._portfolio_peak_equity = D("0")
        self._consecutive_errors = 0
        self.last_cycle_at: Optional[str] = None
        self.last_cycle_error: Optional[str] = None
        self.cycle_count = 0

    def start(self) -> None:
        self.store.ensure_seeded()
        self._thread = threading.Thread(target=self._loop, name="paper-bot-loop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.run_once()
            except Exception as exc:
                self.last_cycle_error = str(exc)
                self._consecutive_errors += 1
                print(f"[bot] cycle error: {exc}", flush=True)
                if self._consecutive_errors >= 6:
                    self.notifier.notify_error(
                        "cycle",
                        f"{self._consecutive_errors} consecutive cycle failures: {exc}",
                    )
            self._stop_event.wait(self.poll_seconds)

    def _process_supabase_commands(self) -> None:
        if not self.store.supabase.enabled:
            return
        commands = self.store.supabase.fetch_pending_commands()
        for cmd in commands:
            cmd_id = cmd.get("id")
            action = cmd.get("action")
            bot_id = cmd.get("bot_id")
            payload = cmd.get("payload") or {}
            try:
                if action == "pause" and bot_id:
                    self.set_bot_status(bot_id, "paused")
                elif action == "resume" and bot_id:
                    self.set_bot_status(bot_id, "running")
                elif action == "reset" and bot_id:
                    self.reset_bot(bot_id)
                elif action == "delete" and bot_id:
                    self.delete_bot(bot_id)
                elif action == "create":
                    self.create_bot(payload)
                else:
                    raise ValueError(f"Invalid command {action} / {bot_id}")
                self.store.supabase.mark_command(cmd_id, "done")
            except Exception as exc:
                self.store.supabase.mark_command(cmd_id, "error", str(exc))

    def _check_portfolio_guard(
        self,
        bots: List[BotState],
        ticks: Dict[str, Tick],
        recent_trades: List[Dict[str, Any]],
        now_mono: float,
    ) -> int:
        """Pause all running active bots if combined equity drops >= portfolio_max_dd_pct."""
        if self.portfolio_max_dd_pct <= 0:
            return 0
        active = [b for b in bots if b.strategy != "buy_hold"]
        running = [b for b in active if b.status == "running"]
        if not active or not running:
            return 0
        if not all(b.product in ticks for b in active):
            return 0

        combined_equity = D("0")
        combined_start = D("0")
        combined_bot_peaks = D("0")
        for b in active:
            _revalue(b, ticks[b.product])
            combined_equity += b.equity
            combined_start += b.starting_capital
            combined_bot_peaks += b.peak_equity

        self._portfolio_peak_equity = max(
            self._portfolio_peak_equity, combined_start, combined_bot_peaks, combined_equity
        )
        if self._portfolio_peak_equity <= 0:
            return 0

        dd = (self._portfolio_peak_equity - combined_equity) / self._portfolio_peak_equity
        if dd < self.portfolio_max_dd_pct:
            return 0

        now_dt = datetime.now(timezone.utc)
        reason = (
            f"Portfolio drawdown guard (-{(dd * D(100)).quantize(D('0.01'))}% "
            f">= -{(self.portfolio_max_dd_pct * D(100)).quantize(D('0.01'))}% limit)"
        )
        trades_fired = 0
        for b in running:
            tick = ticks[b.product]
            trade = None
            if b.base_qty > 0:
                streak = count_consecutive_losses(recent_trades, b.id)
                trade = _execute_sell(
                    b,
                    tick,
                    reason,
                    now_dt,
                    set_cooldown=True,
                    recent_loss_streak=streak,
                )
            b.status = "circuit_breaker"
            b.last_signal = "PAUSED"
            b.last_reason = reason
            _revalue(b, tick)
            b.updated_at = now_dt.isoformat()
            self.store.save_bot(b)
            if trade is not None:
                self.store.save_trade(trade)
                self.store.save_snapshot(b)
                self._last_snapshot_ts[b.id] = now_mono
                trades_fired += 1
                self.notifier.notify_trade(b, trade)
            self.notifier.notify_circuit_breaker(b)
        self.notifier.notify_error(
            "portfolio_guard",
            f"All running active bots paused: {reason}",
        )
        return trades_fired

    def run_once(self) -> Dict[str, Any]:
        with self._cycle_lock:
            if not self.store.list_bots():
                self.store.ensure_seeded()
            self._process_supabase_commands()
            bots = self.store.list_bots()
            products: Set[str] = {"BTC-USD", "ETH-USD", "SOL-USD"}
            for b in bots:
                products.add(b.product)

            ticks: Dict[str, Tick] = {}
            errors: List[str] = []
            for product in sorted(products):
                try:
                    tick = self.feed.fetch_tick(product)
                    ticks[product] = tick
                    self.store.save_tick(tick)
                except Exception as exc:
                    errors.append(f"{product}: {exc}")

            candle_cache: Dict[Tuple[str, int], List[Any]] = {}
            recent_trades = self.store.list_trades(limit=120)
            trades_fired = 0
            now_mono = time.monotonic()

            trades_fired += self._check_portfolio_guard(bots, ticks, recent_trades, now_mono)

            for bot in bots:
                tick = ticks.get(bot.product)
                if not tick:
                    continue

                candles = []
                btc_candles = None
                if bot.strategy != "buy_hold":
                    key = (bot.product, bot.timeframe_sec)
                    if key not in candle_cache:
                        try:
                            candle_cache[key] = self.feed.fetch_closed_candles(
                                bot.product, granularity=bot.timeframe_sec, limit=250
                            )
                        except Exception as exc:
                            errors.append(f"{bot.product} candles: {exc}")
                            candle_cache[key] = []
                    candles = candle_cache[key]

                    if bot.product != "BTC-USD":
                        btc_key = ("BTC-USD", bot.timeframe_sec)
                        if btc_key not in candle_cache:
                            try:
                                candle_cache[btc_key] = self.feed.fetch_closed_candles(
                                    "BTC-USD", granularity=bot.timeframe_sec, limit=250
                                )
                            except Exception as exc:
                                errors.append(f"BTC-USD leader candles: {exc}")
                                candle_cache[btc_key] = []
                        btc_candles = candle_cache[btc_key]

                prev_status = bot.status
                loss_streak = count_consecutive_losses(recent_trades, bot.id)
                updated_bot, trade = step_bot(
                    bot,
                    tick,
                    candles,
                    btc_candles=btc_candles,
                    recent_loss_streak=loss_streak,
                )
                self.store.save_bot(updated_bot)

                last_snap = self._last_snapshot_ts.get(updated_bot.id, 0.0)
                if trade is not None:
                    self.store.save_trade(trade)
                    self.store.save_snapshot(updated_bot)
                    self._last_snapshot_ts[updated_bot.id] = now_mono
                    trades_fired += 1
                    recent_trades.insert(0, trade.to_record())
                    self.notifier.notify_trade(updated_bot, trade)
                    print(
                        f"[trade] {trade.side.upper()} {trade.product} | {trade.bot_name} "
                        f"| qty={trade.qty:.6f} @ ${trade.price:.2f} | {trade.reason}",
                        flush=True,
                    )
                elif (now_mono - last_snap) >= self.snapshot_seconds:
                    self.store.save_snapshot(updated_bot)
                    self._last_snapshot_ts[updated_bot.id] = now_mono

                if prev_status != "circuit_breaker" and updated_bot.status == "circuit_breaker":
                    self.notifier.notify_circuit_breaker(updated_bot)

            self.cycle_count += 1
            self.last_cycle_at = datetime.now(timezone.utc).isoformat()
            self.last_cycle_error = "; ".join(errors) if errors else None
            if errors:
                self._consecutive_errors += 1
                if self._consecutive_errors >= 6:
                    self.notifier.notify_error(
                        "market_feed",
                        f"{self._consecutive_errors} consecutive cycles with errors: {self.last_cycle_error}",
                    )
            else:
                self._consecutive_errors = 0
            return {
                "cycle": self.cycle_count,
                "ticks": len(ticks),
                "trades_fired": trades_fired,
                "errors": errors,
                "at": self.last_cycle_at,
            }

    def create_bot(self, payload: Dict[str, Any]) -> BotState:
        bot = _validate_bot_payload(payload)
        self.store.save_bot(bot)
        return bot

    def set_bot_status(self, bot_id: str, status: str) -> BotState:
        bot = self.store.get_bot(bot_id)
        if not bot:
            raise KeyError(f"Bot not found: {bot_id}")
        bot.status = status
        bot.last_reason = "Paused by user" if status == "paused" else "Resumed by user"
        bot.updated_at = datetime.now(timezone.utc).isoformat()
        self.store.save_bot(bot)
        return bot

    def reset_bot(self, bot_id: str) -> BotState:
        bot = self.store.get_bot(bot_id)
        if not bot:
            raise KeyError(f"Bot not found: {bot_id}")
        self.store.clear_bot_history(bot_id)
        bot.reset()
        self.store.save_bot(bot)
        self._last_snapshot_ts.pop(bot_id, None)
        return bot

    def delete_bot(self, bot_id: str) -> bool:
        self._last_snapshot_ts.pop(bot_id, None)
        return self.store.delete_bot(bot_id)

    def get_state_payload(self) -> Dict[str, Any]:
        return {
            "server": {
                "mode": "supabase+local" if self.store.supabase.enabled else "local",
                "supabase_enabled": self.store.supabase.enabled,
                "supabase_last_sync_at": self.store.supabase.last_sync_at,
                "supabase_last_error": self.store.supabase.last_error,
                "poll_seconds": self.poll_seconds,
                "cycle_count": self.cycle_count,
                "last_cycle_at": self.last_cycle_at,
                "last_cycle_error": self.last_cycle_error,
                "telegram_enabled": self.notifier.enabled,
                "telegram_last_sent_at": self.notifier.last_sent_at,
                "telegram_last_error": self.notifier.last_error,
                "portfolio_max_dd_pct": str(self.portfolio_max_dd_pct),
                "supported_products": list(SUPPORTED_PRODUCTS),
                "strategies": STRATEGY_META,
            },
            "ticks": self.store.list_ticks(),
            "bots": [b.to_record() for b in self.store.list_bots()],
            "trades": self.store.list_trades(limit=120),
            "snapshots": self.store.list_snapshots(limit_per_bot=240),
        }


def make_handler(runner: BotRunner):
    class ApiHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            # Keep terminal focused on trade & status output
            pass

        def _send_json(self, code: int, body: Dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            return json.loads(raw) if raw.strip() else {}

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/", "/api/health", "/health"):
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "service": "paperdesk-bot",
                        "cycle_count": runner.cycle_count,
                        "last_cycle_at": runner.last_cycle_at,
                        "supabase_enabled": runner.store.supabase.enabled,
                        "supabase_last_sync_at": runner.store.supabase.last_sync_at,
                        "supabase_last_error": runner.store.supabase.last_error,
                        "telegram_enabled": runner.notifier.enabled,
                        "telegram_last_sent_at": runner.notifier.last_sent_at,
                        "telegram_last_error": runner.notifier.last_error,
                    },
                )
                return
            if path == "/api/state":
                self._send_json(200, runner.get_state_payload())
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            try:
                if path == "/api/tick":
                    res = runner.run_once()
                    self._send_json(200, res)
                    return

                if path == "/api/bots":
                    payload = self._read_json()
                    bot = runner.create_bot(payload)
                    self._send_json(201, {"bot": bot.to_record()})
                    return

                m = re.match(r"^/api/bots/([^/]+)/(pause|resume|reset)$", path)
                if m:
                    bot_id, action = m.group(1), m.group(2)
                    if action == "pause":
                        bot = runner.set_bot_status(bot_id, "paused")
                    elif action == "resume":
                        bot = runner.set_bot_status(bot_id, "running")
                    else:
                        bot = runner.reset_bot(bot_id)
                    self._send_json(200, {"bot": bot.to_record()})
                    return

                self._send_json(404, {"error": "Not found"})
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})

        def do_DELETE(self) -> None:
            path = self.path.split("?", 1)[0]
            m = re.match(r"^/api/bots/([^/]+)$", path)
            if m:
                deleted = runner.delete_bot(m.group(1))
                if not deleted:
                    self._send_json(404, {"error": "Bot not found"})
                    return
                self._send_json(200, {"deleted": m.group(1)})
                return
            self._send_json(404, {"error": "Not found"})

    return ApiHandler


def main() -> None:
    load_dotenv(ROOT_DIR / ".env")

    in_cloud = bool(os.environ.get("PORT") or os.environ.get("RENDER"))
    env_host = (os.environ.get("BOT_API_HOST") or "").strip()
    if in_cloud and env_host in ("", "127.0.0.1", "localhost"):
        default_host = "0.0.0.0"
    else:
        default_host = env_host or "127.0.0.1"
    default_port = int(os.environ.get("PORT") or os.environ.get("BOT_API_PORT") or "8787")

    parser = argparse.ArgumentParser(description="Live Crypto Paper-Trading Bot Runner")
    parser.add_argument("--host", default=default_host)
    parser.add_argument("--port", type=int, default=default_port)
    parser.add_argument("--poll", type=int, default=int(os.environ.get("BOT_POLL_SECONDS", "10")))
    parser.add_argument("--snapshot", type=int, default=int(os.environ.get("BOT_SNAPSHOT_SECONDS", "60")))
    parser.add_argument("--db", default=os.environ.get("BOT_DB_PATH", "data/paperbot.db"))
    parser.add_argument("--once", action="store_true", help="Run a single live polling cycle and exit")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ROOT_DIR / db_path

    supabase = SupabaseSync(
        url=(
            os.environ.get("SUPABASE_URL")
            or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
            or ""
        ),
        service_role_key=(
            os.environ.get("SUPABASE_SECRET_KEY")
            or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
            or ""
        ),
    )
    notifier = TelegramNotifier(
        bot_token=os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        chat_id=os.environ.get("TELEGRAM_CHAT_ID", ""),
    )
    portfolio_dd_raw = (os.environ.get("BOT_PORTFOLIO_MAX_DD_PCT") or "0.10").strip()
    try:
        portfolio_max_dd_pct = D(portfolio_dd_raw)
    except Exception:
        portfolio_max_dd_pct = D("0.10")
    store = PaperStore(db_path=db_path, supabase=supabase)
    feed = CoinbaseFeed()
    runner = BotRunner(
        store=store,
        feed=feed,
        poll_seconds=args.poll,
        snapshot_seconds=args.snapshot,
        notifier=notifier,
        portfolio_max_dd_pct=portfolio_max_dd_pct,
    )

    if args.once:
        store.ensure_seeded()
        result = runner.run_once()
        print(json.dumps(result, indent=2))
        store.close()
        return

    runner.start()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(runner))

    mode = "Supabase Free + Local SQLite" if supabase.enabled else "Local SQLite (set SUPABASE_URL to sync)"
    tg_mode = "enabled" if notifier.enabled else "disabled (set TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID)"
    print(f"[bot] Paper-Trading Engine running on http://{args.host}:{args.port}", flush=True)
    print(f"[bot] Storage: {mode} | Poll: every {args.poll}s | Telegram: {tg_mode}", flush=True)
    if notifier.enabled:
        notifier.notify_startup(len(store.list_bots()), "Supabase+Local" if supabase.enabled else "Local")

    def handle_sig(signum, frame):
        print("\n[bot] Shutting down cleanly...", flush=True)
        runner.stop()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, handle_sig)
    signal.signal(signal.SIGTERM, handle_sig)

    try:
        server.serve_forever()
    finally:
        runner.stop()
        store.close()


if __name__ == "__main__":
    main()
