"""Long-history backtest: each preset bot, on its own pair and timeframe, over consecutive windows.

    python3 -m bot.research --days 730
    python3 -m bot.research --days 730 --fee 0.006
    python3 -m bot.research --days 180 --bot eth-rsi-reversion

Downloads are cached in data/history/. Use --refresh to download again.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path
import time
from typing import Dict, List, Optional, Tuple

from .backtest import BacktestResult, run_backtest
from .engine import BotState, default_bots
from .market import Candle, CoinbaseFeed

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "history"
HISTORY = 250  # bars of context the live bot sees
FIELDS = ("ts", "low", "high", "open", "close", "volume")


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _valid_candle(low: D, high: D, op: D, close: D) -> bool:
    return D(0) < low <= min(op, close) <= max(op, close) <= high


def download(
    feed: CoinbaseFeed,
    product: str,
    gran: int,
    days: int,
    max_retries: int = 4,
) -> List[Candle]:
    """Paginate Coinbase public candles with rate-limit backoff and OHLC sanity checks."""
    end = int(time.time()) // gran * gran  # excludes the still-open candle
    cursor = end - days * 86400
    rows: Dict[int, Candle] = {}
    while cursor < end:
        stop = min(cursor + 299 * gran, end - gran)
        raw = None
        last_err: Optional[Exception] = None
        for attempt in range(max_retries):
            try:
                raw = feed._get_json(
                    f"/products/{product}/candles",
                    {"granularity": gran, "start": _iso(cursor), "end": _iso(stop)},
                )
                break
            except Exception as exc:
                last_err = exc
                backoff = min(8.0, 1.0 * (2 ** attempt))
                time.sleep(backoff)
        if raw is None:
            raise RuntimeError(
                f"Failed downloading {product} {gran}s chunk {_iso(cursor)}..{_iso(stop)}: {last_err}"
            )
        for r in raw:
            ts = int(r[0])
            if ts >= end:
                continue
            low, high, op, close, vol = (D(str(x)) for x in r[1:6])
            if not _valid_candle(low, high, op, close):
                continue
            rows[ts] = Candle(ts, low, high, op, close, vol)
        cursor = stop + gran
        time.sleep(0.2)  # stay under the public rate limit
    return [rows[t] for t in sorted(rows)]


def load(
    feed: CoinbaseFeed,
    product: str,
    gran: int,
    days: int,
    refresh: bool,
    cache_dir: Path = CACHE_DIR,
) -> List[Candle]:
    path = cache_dir / f"{product}_{gran}_{days}d.csv"
    if path.exists() and not refresh:
        with path.open(newline="") as f:
            return [
                Candle(int(r["ts"]), *(D(r[k]) for k in FIELDS[1:]))
                for r in csv.DictReader(f)
            ]
    print(f"Downloading {product} {gran}s, {days} days...", flush=True)
    candles = download(feed, product, gran, days)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(FIELDS)
        writer.writerows([getattr(c, k) for k in FIELDS] for c in candles)
    return candles


def metrics(result: BacktestResult) -> str:
    bot = result.bot
    pnls = [t.realized_pnl for t in result.trades if t.realized_pnl is not None]
    wins = [p for p in pnls if p > 0]
    losses = [-p for p in pnls if p <= 0]
    pf = f"{sum(wins) / sum(losses):.2f}" if sum(losses) else "n/a"
    avg_win = f"{sum(wins) / len(wins):.2f}" if wins else "n/a"
    avg_loss = f"{sum(losses) / len(losses):.2f}" if losses else "n/a"
    ret_dd = f"{bot.net_return_pct / bot.max_drawdown_pct:.2f}" if bot.max_drawdown_pct else "n/a"
    return (
        f"{bot.net_return_pct:>+8.2f}% {bot.max_drawdown_pct:>6.2f}% {ret_dd:>6} "
        f"{len(pnls):>6} {pf:>6} {avg_win:>8} {avg_loss:>8}"
    )


def evaluate(
    template: BotState,
    candles: List[Candle],
    windows: int,
    btc_candles: Optional[List[Candle]] = None,
) -> List[BacktestResult]:
    """Evaluate a bot template across consecutive non-overlapping windows with warmup."""
    size = (len(candles) - HISTORY) // windows
    if size < 100:
        print(f"{template.name}: not enough candles ({len(candles)})")
        return []
    print(f"\n{template.name} ({template.product}, {template.timeframe_sec}s)")
    print(
        f"{'Window':<24} {'Return':>9} {'MaxDD':>7} {'Ret/DD':>6} "
        f"{'Closed':>6} {'PF':>6} {'AvgWin':>8} {'AvgLoss':>8}"
    )
    results: List[BacktestResult] = []
    for n in range(windows):
        start = HISTORY + n * size
        stop = len(candles) if n == windows - 1 else start + size
        part = candles[start - HISTORY : stop]
        btc_part: Optional[List[Candle]] = None
        if btc_candles and template.product != "BTC-USD":
            min_ts = part[0].ts
            max_ts = part[-1].ts
            btc_part = [c for c in btc_candles if min_ts <= c.ts <= max_ts]
        result = run_backtest(template, part, warmup=HISTORY, btc_candles=btc_part)
        results.append(result)
        label = f"{_iso(candles[start].ts)[:10]} to {_iso(candles[stop - 1].ts)[:10]}"
        print(f"{label:<24} {metrics(result)}", flush=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Long-history backtest of the preset bots")
    parser.add_argument("--days", type=int, default=730)
    parser.add_argument("--windows", type=int, default=4)
    parser.add_argument("--fee", type=D, help="Override fee per side, e.g. 0.006")
    parser.add_argument("--bot", type=str, default="", help="Optional single bot ID filter")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()

    feed = CoinbaseFeed()
    loaded: Dict[Tuple[str, int], List[Candle]] = {}

    def get_candles(product: str, gran: int) -> List[Candle]:
        key = (product, gran)
        if key not in loaded:
            loaded[key] = load(feed, product, gran, args.days, args.refresh)
        return loaded[key]

    for bot in default_bots():
        if args.bot and bot.id != args.bot:
            continue
        if bot.strategy == "buy_hold" and bot.timeframe_sec < 3600:
            bot.timeframe_sec = 21600
        if args.fee is not None:
            bot.fee_rate = args.fee
        candles = get_candles(bot.product, bot.timeframe_sec)
        btc_candles = (
            get_candles("BTC-USD", bot.timeframe_sec)
            if bot.strategy != "buy_hold" and bot.product != "BTC-USD"
            else None
        )
        evaluate(bot, candles, args.windows, btc_candles=btc_candles)


if __name__ == "__main__":
    main()
