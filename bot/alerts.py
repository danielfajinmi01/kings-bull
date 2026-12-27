"""Zero-dependency Telegram Bot API notifier for live trade & risk alerts."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal as D
import html
import json
import threading
import time
from typing import Callable, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .engine import BotState, TradeFill
from .market import build_ssl_context


def _fmt_usd(val: D) -> str:
    sign = "-" if val < 0 else ""
    return f"{sign}${abs(val):,.2f}"


def _fmt_signed_usd(val: D) -> str:
    sign = "+" if val >= 0 else "-"
    return f"{sign}${abs(val):,.2f}"


def _fmt_price(val: D) -> str:
    if val >= D("1000"):
        return f"${val:,.2f}"
    if val >= D("1"):
        return f"${val:,.4f}"
    return f"${val:,.6f}"


def _fmt_qty(val: D) -> str:
    text = f"{val:.8f}".rstrip("0").rstrip(".")
    return text or "0"


def _scrub(text: str, secret: str) -> str:
    if secret and secret in text:
        return text.replace(secret, "***")
    return text


def format_trade_message(bot: BotState, trade: TradeFill) -> str:
    """Build a concise HTML-formatted Telegram message for a trade fill."""
    name = html.escape(trade.bot_name)
    product = html.escape(trade.product)
    reason = html.escape(trade.reason or "—")
    equity = _fmt_usd(bot.equity)
    ret_sign = "+" if bot.net_return_pct >= 0 else ""
    net_ret = f"{ret_sign}{bot.net_return_pct:.2f}%"

    if trade.side.lower() == "buy":
        lines = [
            f"🟢 <b>BUY {product}</b> · {name}",
            f"Fill: <b>{_fmt_price(trade.price)}</b>  |  Size: {_fmt_qty(trade.qty)}",
            f"Budget: {_fmt_usd(trade.quote_amount)}  |  Fee: {_fmt_usd(trade.fee)}",
            f"Equity: {equity} ({net_ret})",
            f"Reason: {reason}",
        ]
        return "\n".join(lines)

    pnl = trade.realized_pnl or D("0")
    badge = "✅" if pnl > 0 else "🔴"
    if trade.quote_amount > 0:
        entry_cost = trade.quote_amount - pnl
        pnl_pct_str = f" ({'+' if pnl >= 0 else ''}{(pnl / entry_cost * D('100')):.2f}%)" if entry_cost > 0 else ""
    else:
        pnl_pct_str = ""

    lines = [
        f"{badge} <b>SELL {product}</b> · {name}",
        f"Fill: <b>{_fmt_price(trade.price)}</b>  |  Size: {_fmt_qty(trade.qty)}",
        f"Realized P&amp;L: <b>{_fmt_signed_usd(pnl)}{pnl_pct_str}</b>  |  Fee: {_fmt_usd(trade.fee)}",
        f"Record: {bot.wins}W / {bot.losses}L  |  Equity: {equity} ({net_ret})",
        f"Reason: {reason}",
    ]
    return "\n".join(lines)


def format_circuit_breaker_message(bot: BotState) -> str:
    """Build a warning message when a bot trips its daily max-loss circuit breaker."""
    name = html.escape(bot.name)
    product = html.escape(bot.product)
    reason = html.escape(bot.last_reason or "Daily loss limit reached")
    return "\n".join(
        [
            f"🛑 <b>CIRCUIT BREAKER</b> · {name} ({product})",
            f"Equity: {_fmt_usd(bot.equity)}  |  Max DD: {bot.max_drawdown_pct:.2f}%",
            f"Reason: {reason}",
            "Paused until next UTC day (or manual resume).",
        ]
    )


def format_startup_message(bot_count: int, mode: str) -> str:
    return "\n".join(
        [
            "🤖 <b>KingsBull PaperDesk Online</b>",
            f"Tracking {bot_count} bot(s) · Mode: {html.escape(mode)}",
            "Alerts active for buys, sells, stops, and circuit breakers.",
        ]
    )


class TelegramNotifier:
    """Sends optional HTML alerts via Telegram Bot API without external dependencies."""

    def __init__(
        self,
        bot_token: str = "",
        chat_id: str = "",
        timeout: float = 8.0,
        error_cooldown_sec: int = 1800,
        sender: Optional[Callable[[str], bool]] = None,
    ):
        self.bot_token = (bot_token or "").strip()
        self.chat_id = (chat_id or "").strip()
        self.timeout = timeout
        self.error_cooldown_sec = max(60, int(error_cooldown_sec))
        self._custom_sender = sender
        self.enabled = bool(
            self._custom_sender is not None or (self.bot_token and self.chat_id)
        )
        self._ssl_ctx = build_ssl_context()
        self._lock = threading.Lock()
        self._last_error_alert: Dict[str, float] = {}
        self.last_error: Optional[str] = None
        self.last_sent_at: Optional[str] = None

    def send_text(self, text: str, *, background: bool = False) -> bool:
        """Send an HTML message. When background=True, dispatch on a daemon thread."""
        if not self.enabled or not text:
            return False
        if background:
            t = threading.Thread(
                target=self._deliver,
                args=(text,),
                name="telegram-alert",
                daemon=True,
            )
            t.start()
            return True
        return self._deliver(text)

    def _deliver(self, text: str) -> bool:
        if self._custom_sender is not None:
            try:
                ok = bool(self._custom_sender(text))
                if ok:
                    self.last_error = None
                    self.last_sent_at = datetime.now(timezone.utc).isoformat()
                return ok
            except Exception as exc:
                self.last_error = _scrub(str(exc), self.bot_token)[:240]
                return False

        endpoint = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text[:4000],
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        req = Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=self.timeout, context=self._ssl_ctx) as resp:
                raw = resp.read().decode("utf-8")
                parsed = json.loads(raw) if raw else {}
                if not parsed.get("ok", True):
                    self.last_error = _scrub(str(parsed.get("description", "Telegram API error")), self.bot_token)[:240]
                    return False
                self.last_error = None
                self.last_sent_at = datetime.now(timezone.utc).isoformat()
                return True
        except HTTPError as exc:
            detail = f"HTTP {exc.code}"
            try:
                body = exc.read().decode("utf-8")[:200]
                if body:
                    detail = f"{detail}: {body}"
            except Exception:
                pass
            self.last_error = _scrub(detail, self.bot_token)[:240]
            return False
        except (URLError, Exception) as exc:
            self.last_error = _scrub(str(exc), self.bot_token)[:240]
            return False

    def notify_trade(
        self, bot: BotState, trade: TradeFill, *, background: bool = True
    ) -> bool:
        return self.send_text(format_trade_message(bot, trade), background=background)

    def notify_circuit_breaker(self, bot: BotState, *, background: bool = True) -> bool:
        return self.send_text(format_circuit_breaker_message(bot), background=background)

    def notify_startup(
        self, bot_count: int, mode: str, *, background: bool = True
    ) -> bool:
        return self.send_text(
            format_startup_message(bot_count, mode), background=background
        )

    def notify_error(
        self, key: str, message: str, *, background: bool = True
    ) -> bool:
        """Send a throttled error alert so transient hiccups do not spam the user."""
        if not self.enabled:
            return False
        now = time.monotonic()
        with self._lock:
            last = self._last_error_alert.get(key)
            if last is not None and (now - last) < self.error_cooldown_sec:
                return False
            self._last_error_alert[key] = now
        body = "\n".join(
            [
                f"⚠️ <b>KingsBull Alert</b> · {html.escape(key)}",
                html.escape(message[:600]),
            ]
        )
        return self.send_text(body, background=background)
