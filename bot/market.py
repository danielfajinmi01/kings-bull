"""Public Coinbase Exchange market data feed (no API keys required)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal as D
import json
import os
import ssl
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://api.exchange.coinbase.com"
USER_AGENT = "PaperTradingBotPWA/2.0"

SUPPORTED_PRODUCTS = ("BTC-USD", "ETH-USD", "SOL-USD", "AVAX-USD", "LINK-USD", "DOGE-USD")
ALLOWED_GRANULARITIES = (60, 300, 900, 3600, 21600, 86400)


def build_ssl_context() -> ssl.SSLContext:
    """Create a verified TLS context that also loads system and extra CA bundles."""
    ctx = ssl.create_default_context()
    for path in (
        "/etc/ssl/cert.pem",
        os.environ.get("SSL_CERT_FILE"),
        os.environ.get("REQUESTS_CA_BUNDLE"),
        os.environ.get("NODE_EXTRA_CA_CERTS"),
    ):
        if path and os.path.exists(path):
            try:
                ctx.load_verify_locations(cafile=path)
            except Exception:
                pass
    return ctx


@dataclass(frozen=True)
class Tick:
    product: str
    price: D
    bid: D
    ask: D
    open_24h: Optional[D]
    change_24h_pct: Optional[D]
    volume_24h: Optional[D]
    updated_at: str


@dataclass(frozen=True)
class Candle:
    ts: int
    low: D
    high: D
    open: D
    close: D
    volume: D


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class CoinbaseFeed:
    """Lightweight public REST client with validation and short-TTL stats caching."""

    def __init__(self, timeout: float = 12.0, stats_ttl_sec: int = 60):
        self.timeout = timeout
        self.stats_ttl_sec = stats_ttl_sec
        self._ssl_ctx = build_ssl_context()
        self._stats_cache: Dict[str, Tuple[float, Dict[str, D]]] = {}
        self._candle_cache: Dict[Tuple[str, int], Tuple[float, List[Candle]]] = {}

    def _get_json(self, path: str, params: Optional[Dict[str, object]] = None):
        url = BASE_URL + path
        if params:
            url += "?" + urlencode(params)
        req = Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            },
        )
        last_err: Optional[Exception] = None
        for attempt in range(2):
            try:
                with urlopen(req, timeout=self.timeout, context=self._ssl_ctx) as resp:
                    return json.load(resp, parse_float=D)
            except Exception as exc:
                last_err = exc
                if attempt == 0:
                    time.sleep(0.5)
        raise RuntimeError(f"Coinbase request failed for {path}: {last_err}")

    def fetch_stats_24h(self, product: str) -> Dict[str, D]:
        now = time.monotonic()
        cached = self._stats_cache.get(product)
        if cached and (now - cached[0]) < self.stats_ttl_sec:
            return cached[1]
        raw = self._get_json(f"/products/{product}/stats")
        stats = {
            "open": D(str(raw["open"])),
            "high": D(str(raw["high"])),
            "low": D(str(raw["low"])),
            "volume": D(str(raw["volume"])),
        }
        self._stats_cache[product] = (now, stats)
        return stats

    def fetch_tick(self, product: str) -> Tick:
        raw = self._get_json(f"/products/{product}/ticker")
        price = D(str(raw["price"]))
        bid = D(str(raw["bid"]))
        ask = D(str(raw["ask"]))
        if price <= 0 or bid <= 0 or ask <= 0:
            raise ValueError(f"Invalid ticker prices for {product}: {raw}")
        if bid > ask:
            # Normalize rare crossed-book snapshot conservatively
            bid, ask = ask, bid

        open_24h: Optional[D] = None
        change_24h_pct: Optional[D] = None
        volume_24h: Optional[D] = None
        try:
            stats = self.fetch_stats_24h(product)
            open_24h = stats["open"]
            volume_24h = stats["volume"]
            if open_24h > 0:
                change_24h_pct = ((price - open_24h) / open_24h) * D("100")
        except Exception:
            if "volume" in raw:
                volume_24h = D(str(raw["volume"]))

        return Tick(
            product=product,
            price=price,
            bid=bid,
            ask=ask,
            open_24h=open_24h,
            change_24h_pct=change_24h_pct,
            volume_24h=volume_24h,
            updated_at=utc_now_iso(),
        )

    def fetch_closed_candles(
        self, product: str, granularity: int = 300, limit: int = 250
    ) -> List[Candle]:
        """Return strictly closed OHLCV candles sorted oldest -> newest (no repainting)."""
        if granularity not in ALLOWED_GRANULARITIES:
            raise ValueError(f"Unsupported granularity {granularity}")

        cache_key = (product, granularity)
        now_mono = time.monotonic()
        # Cache candles briefly (~20s) so multiple bots on same pair share one call
        cached = self._candle_cache.get(cache_key)
        if cached and (now_mono - cached[0]) < 20:
            return cached[1][-limit:]

        raw = self._get_json(
            f"/products/{product}/candles",
            params={"granularity": granularity},
        )
        now_epoch = int(time.time())
        current_bucket = (now_epoch // granularity) * granularity

        by_ts: Dict[int, Candle] = {}
        for row in raw:
            ts = int(row[0])
            # Exclude currently open candle to prevent lookahead / repainting
            if ts >= current_bucket:
                continue
            low, high, op, close, vol = (D(str(row[i])) for i in range(1, 6))
            if not (D(0) < low <= min(op, close) <= max(op, close) <= high):
                continue
            by_ts[ts] = Candle(
                ts=ts, low=low, high=high, open=op, close=close, volume=vol
            )

        ordered = [by_ts[ts] for ts in sorted(by_ts.keys())]
        self._candle_cache[cache_key] = (now_mono, ordered)
        return ordered[-limit:]
