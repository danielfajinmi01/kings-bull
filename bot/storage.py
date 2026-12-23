"""Dual-mode persistence: durable local SQLite + optional Supabase Free REST sync."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal as D
import json
import os
from pathlib import Path
import sqlite3
import threading
from typing import Any, Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .engine import BotState, TradeFill, default_bots, upgrade_legacy_default_bot
from .market import Tick, build_ssl_context


def load_dotenv(path: Path) -> None:
    """Minimal .env loader (no external dependencies)."""
    if not path.exists():
        return
    for raw_line in path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


class SupabaseSync:
    """Zero-dependency PostgREST client for Supabase Free tier."""

    def __init__(self, url: str, service_role_key: str, timeout: float = 10.0):
        self.url = url.rstrip("/")
        self.key = service_role_key.strip()
        self.timeout = timeout
        self.enabled = bool(self.url and self.key)
        self._ssl_ctx = build_ssl_context()
        self.last_error: Optional[str] = None
        self.last_sync_at: Optional[str] = None

    def _request(
        self,
        method: str,
        table: str,
        payload: Any = None,
        params: Optional[Dict[str, str]] = None,
        prefer: Optional[str] = None,
    ) -> Any:
        if not self.enabled:
            return None
        endpoint = f"{self.url}/rest/v1/{table}"
        if params:
            endpoint += "?" + urlencode(params)
        headers = {
            "apikey": self.key,
            "Content-Type": "application/json",
        }
        # Legacy JWT service_role keys use Bearer auth; new sb_secret_ keys authenticate via apikey.
        if self.key.startswith("eyJ"):
            headers["Authorization"] = f"Bearer {self.key}"
        if prefer:
            headers["Prefer"] = prefer
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = Request(endpoint, data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=self.timeout, context=self._ssl_ctx) as resp:
                body = resp.read().decode("utf-8")
                self.last_error = None
                self.last_sync_at = datetime.now(timezone.utc).isoformat()
                return json.loads(body) if body else None
        except (HTTPError, URLError, Exception) as exc:
            detail = str(exc)
            if isinstance(exc, HTTPError):
                try:
                    detail = f"HTTP {exc.code}: {exc.read().decode('utf-8')[:240]}"
                except Exception:
                    pass
            self.last_error = detail
            return None

    def upsert_tick(self, tick: Tick) -> None:
        if not self.enabled:
            return
        row = {
            "product": tick.product,
            "price": str(tick.price),
            "bid": str(tick.bid),
            "ask": str(tick.ask),
            "open_24h": str(tick.open_24h) if tick.open_24h is not None else None,
            "change_24h_pct": (
                str(tick.change_24h_pct.quantize(D("0.0001")))
                if tick.change_24h_pct is not None
                else None
            ),
            "volume_24h": str(tick.volume_24h) if tick.volume_24h is not None else None,
            "updated_at": tick.updated_at,
        }
        self._request(
            "POST",
            "market_ticks",
            payload=row,
            params={"on_conflict": "product"},
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def upsert_bot(self, bot: BotState) -> None:
        if not self.enabled:
            return
        self._request(
            "POST",
            "bots",
            payload=bot.to_record(),
            params={"on_conflict": "id"},
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def delete_bot(self, bot_id: str) -> None:
        if not self.enabled:
            return
        self._request(
            "DELETE",
            "bots",
            params={"id": f"eq.{bot_id}"},
            prefer="return=minimal",
        )

    def delete_bot_history(self, bot_id: str) -> None:
        if not self.enabled:
            return
        self._request("DELETE", "trades", params={"bot_id": f"eq.{bot_id}"}, prefer="return=minimal")
        self._request("DELETE", "equity_snapshots", params={"bot_id": f"eq.{bot_id}"}, prefer="return=minimal")

    def insert_trade(self, trade: TradeFill) -> None:
        if not self.enabled:
            return
        self._request(
            "POST",
            "trades",
            payload=trade.to_record(),
            params={"on_conflict": "id"},
            prefer="resolution=ignore-duplicates,return=minimal",
        )

    def insert_snapshot(self, snap: Dict[str, Any]) -> None:
        if not self.enabled:
            return
        self._request(
            "POST",
            "equity_snapshots",
            payload=snap,
            prefer="return=minimal",
        )

    def fetch_bots(self) -> Optional[List[BotState]]:
        if not self.enabled:
            return None
        res = self._request(
            "GET",
            "bots",
            params={"select": "*", "order": "created_at.asc"},
        )
        if not isinstance(res, list):
            return None
        return [BotState.from_record(row) for row in res]

    def fetch_pending_commands(self) -> List[Dict[str, Any]]:
        if not self.enabled:
            return []
        res = self._request(
            "GET",
            "bot_commands",
            params={
                "status": "eq.pending",
                "order": "created_at.asc",
                "limit": "20",
            },
        )
        return res if isinstance(res, list) else []

    def mark_command(self, cmd_id: int, status: str, error: Optional[str] = None) -> None:
        if not self.enabled:
            return
        self._request(
            "PATCH",
            "bot_commands",
            payload={
                "status": status,
                "error_message": error,
                "processed_at": datetime.now(timezone.utc).isoformat(),
            },
            params={"id": f"eq.{cmd_id}"},
            prefer="return=minimal",
        )


class PaperStore:
    """Thread-safe local SQLite store with transparent Supabase Free mirroring."""

    def __init__(self, db_path: Path, supabase: Optional[SupabaseSync] = None):
        self.db_path = db_path
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        except PermissionError:
            self.db_path = Path("/tmp/paperbot.db")
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            print(f"[storage] Falling back to writable SQLite path: {self.db_path}", flush=True)
        self.supabase = supabase or SupabaseSync("", "")
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS market_ticks (
                    product TEXT PRIMARY KEY,
                    price TEXT NOT NULL,
                    bid TEXT NOT NULL,
                    ask TEXT NOT NULL,
                    open_24h TEXT,
                    change_24h_pct TEXT,
                    volume_24h TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS bots (
                    id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trades (
                    id TEXT PRIMARY KEY,
                    bot_id TEXT NOT NULL,
                    executed_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_trades_time ON trades(executed_at DESC);
                CREATE INDEX IF NOT EXISTS idx_trades_bot ON trades(bot_id, executed_at DESC);
                CREATE TABLE IF NOT EXISTS equity_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_id TEXT NOT NULL,
                    equity TEXT NOT NULL,
                    cash TEXT NOT NULL,
                    position_value TEXT NOT NULL,
                    price TEXT NOT NULL,
                    drawdown_pct TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_snap_bot_time ON equity_snapshots(bot_id, recorded_at DESC);
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _save_bot_local(self, bot: BotState) -> None:
        rec = bot.to_record()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO bots (id, payload, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at
                """,
                (bot.id, json.dumps(rec), bot.updated_at),
            )
            self._conn.commit()

    def ensure_seeded(self) -> List[BotState]:
        """Hydrate from Supabase on stateless cloud boot; only seed defaults if empty."""
        if self.supabase.enabled:
            remote = self.supabase.fetch_bots()
            if remote:
                upgraded: List[BotState] = []
                with self._lock:
                    self._conn.execute("DELETE FROM bots")
                    for b in remote:
                        if upgrade_legacy_default_bot(b):
                            upgraded.append(b)
                        rec = b.to_record()
                        self._conn.execute(
                            "INSERT INTO bots (id, payload, updated_at) VALUES (?, ?, ?)",
                            (b.id, json.dumps(rec), b.updated_at),
                        )
                    self._conn.commit()
                for b in upgraded:
                    self.supabase.upsert_bot(b)
                    print(
                        f"[storage] Upgraded legacy 5m bot '{b.id}' -> {b.timeframe_sec}s timeframe",
                        flush=True,
                    )
                return self.list_bots()
            if remote is None:
                # Transient network failure: never overwrite remote Supabase state with defaults
                return self.list_bots()

        bots = self.list_bots()
        if bots:
            for b in bots:
                if upgrade_legacy_default_bot(b):
                    self._save_bot_local(b)
                self.supabase.upsert_bot(b)
            return self.list_bots()
        seeded = default_bots()
        for b in seeded:
            self.save_bot(b)
        return seeded

    def save_tick(self, tick: Tick) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO market_ticks (product, price, bid, ask, open_24h, change_24h_pct, volume_24h, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(product) DO UPDATE SET
                    price=excluded.price,
                    bid=excluded.bid,
                    ask=excluded.ask,
                    open_24h=excluded.open_24h,
                    change_24h_pct=excluded.change_24h_pct,
                    volume_24h=excluded.volume_24h,
                    updated_at=excluded.updated_at
                """,
                (
                    tick.product,
                    str(tick.price),
                    str(tick.bid),
                    str(tick.ask),
                    str(tick.open_24h) if tick.open_24h is not None else None,
                    (
                        str(tick.change_24h_pct.quantize(D("0.0001")))
                        if tick.change_24h_pct is not None
                        else None
                    ),
                    str(tick.volume_24h) if tick.volume_24h is not None else None,
                    tick.updated_at,
                ),
            )
            self._conn.commit()
        self.supabase.upsert_tick(tick)

    def list_ticks(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM market_ticks ORDER BY product ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def save_bot(self, bot: BotState) -> None:
        rec = bot.to_record()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO bots (id, payload, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at
                """,
                (bot.id, json.dumps(rec), bot.updated_at),
            )
            self._conn.commit()
        self.supabase.upsert_bot(bot)

    def get_bot(self, bot_id: str) -> Optional[BotState]:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM bots WHERE id = ?", (bot_id,)
            ).fetchone()
            if not row:
                return None
            return BotState.from_record(json.loads(row["payload"]))

    def list_bots(self) -> List[BotState]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM bots ORDER BY rowid ASC"
            ).fetchall()
            return [BotState.from_record(json.loads(r["payload"])) for r in rows]

    def delete_bot(self, bot_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM bots WHERE id = ?", (bot_id,))
            self._conn.execute("DELETE FROM trades WHERE bot_id = ?", (bot_id,))
            self._conn.execute("DELETE FROM equity_snapshots WHERE bot_id = ?", (bot_id,))
            self._conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            self.supabase.delete_bot(bot_id)
        return deleted

    def clear_bot_history(self, bot_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM trades WHERE bot_id = ?", (bot_id,))
            self._conn.execute("DELETE FROM equity_snapshots WHERE bot_id = ?", (bot_id,))
            self._conn.commit()
        self.supabase.delete_bot_history(bot_id)

    def save_trade(self, trade: TradeFill) -> None:
        rec = trade.to_record()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO trades (id, bot_id, executed_at, payload)
                VALUES (?, ?, ?, ?)
                """,
                (trade.id, trade.bot_id, trade.executed_at, json.dumps(rec)),
            )
            self._conn.commit()
        self.supabase.insert_trade(trade)

    def list_trades(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM trades ORDER BY executed_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [json.loads(r["payload"]) for r in rows]

    def save_snapshot(self, bot: BotState) -> None:
        pos_val = bot.equity - bot.cash
        snap = {
            "bot_id": bot.id,
            "equity": str(bot.equity.quantize(D("0.0001"))),
            "cash": str(bot.cash.quantize(D("0.0001"))),
            "position_value": str(pos_val.quantize(D("0.0001"))),
            "price": str(bot.last_price.quantize(D("0.00000001"))),
            "drawdown_pct": str(bot.max_drawdown_pct.quantize(D("0.0001"))),
            "recorded_at": bot.updated_at,
        }
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO equity_snapshots (bot_id, equity, cash, position_value, price, drawdown_pct, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snap["bot_id"],
                    snap["equity"],
                    snap["cash"],
                    snap["position_value"],
                    snap["price"],
                    snap["drawdown_pct"],
                    snap["recorded_at"],
                ),
            )
            # Keep local table bounded to last 5,000 points per bot
            self._conn.execute(
                """
                DELETE FROM equity_snapshots
                WHERE bot_id = ? AND id NOT IN (
                    SELECT id FROM equity_snapshots WHERE bot_id = ? ORDER BY id DESC LIMIT 5000
                )
                """,
                (bot.id, bot.id),
            )
            self._conn.commit()
        self.supabase.insert_snapshot(snap)

    def list_snapshots(self, limit_per_bot: int = 240) -> Dict[str, List[Dict[str, Any]]]:
        with self._lock:
            bots = self.list_bots()
            out: Dict[str, List[Dict[str, Any]]] = {}
            for b in bots:
                rows = self._conn.execute(
                    """
                    SELECT bot_id, equity, cash, position_value, price, drawdown_pct, recorded_at
                    FROM equity_snapshots
                    WHERE bot_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (b.id, limit_per_bot),
                ).fetchall()
                out[b.id] = [dict(r) for r in reversed(rows)]
            return out
