"""Long-history backtest: each preset bot, on its own pair and timeframe, over consecutive windows.

    python3 -m bot.research --days 730
    python3 -m bot.research --days 730 --fee 0.006
    python3 -m bot.research --days 730 --monte-carlo
    python3 -m bot.research --days 730 --stress-fees
    python3 -m bot.research --days 180 --bot eth-rsi-reversion

Downloads are cached in data/history/. Use --refresh to download again.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path
import random
import time
from typing import Dict, List, Optional, Sequence, Tuple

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


@dataclass(frozen=True)
class MonteCarloSummary:
    trades: int
    iterations: int
    actual_return_pct: float
    actual_max_dd_pct: float
    p_profit_pct: float
    ret_p5: float
    ret_p50: float
    ret_p95: float
    dd_p50: float
    dd_p95: float
    dd_worst: float
    streak_p95: int


FEE_SCENARIOS: Tuple[Tuple[str, D, D, D], ...] = (
    ("Maker (0.10% + 1bp)", D("0.0010"), D("0.0001"), D("2")),
    ("Paper (0.25% + 5bp)", D("0.0025"), D("0.0005"), D("4")),
    ("Taker (0.40% + 8bp)", D("0.0040"), D("0.0008"), D("6")),
    ("Retail (0.60% + 15bp)", D("0.0060"), D("0.0015"), D("10")),
)


def _percentile(sorted_vals: Sequence[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _path_stats(pnls: Sequence[float], start_cap: float) -> Tuple[float, float, int]:
    equity = start_cap
    peak = start_cap
    max_dd = 0.0
    cur_streak = 0
    max_streak = 0
    for pnl in pnls:
        equity += pnl
        if equity > peak:
            peak = equity
        if peak > 0:
            dd = ((peak - equity) / peak) * 100.0
            if dd > max_dd:
                max_dd = dd
        if pnl <= 0:
            cur_streak += 1
            if cur_streak > max_streak:
                max_streak = cur_streak
        else:
            cur_streak = 0
    ret_pct = ((equity - start_cap) / start_cap) * 100.0 if start_cap > 0 else 0.0
    return ret_pct, max_dd, max_streak


def monte_carlo(
    trade_pnls: Sequence[float],
    starting_capital: float,
    iterations: int = 1000,
    seed: int = 42,
) -> Optional[MonteCarloSummary]:
    """Bootstrap-resample closed trade P&Ls to estimate luck vs. edge and drawdown risk."""
    pnls = list(trade_pnls)
    n = len(pnls)
    if n == 0 or starting_capital <= 0 or iterations <= 0:
        return None

    actual_ret, actual_dd, _ = _path_stats(pnls, starting_capital)
    rng = random.Random(seed)
    rets: List[float] = []
    dds: List[float] = []
    streaks: List[int] = []
    profitable = 0

    for _ in range(iterations):
        sample = rng.choices(pnls, k=n)
        ret_pct, max_dd, max_streak = _path_stats(sample, starting_capital)
        rets.append(ret_pct)
        dds.append(max_dd)
        streaks.append(max_streak)
        if ret_pct > 0:
            profitable += 1

    rets.sort()
    dds.sort()
    streaks.sort()
    return MonteCarloSummary(
        trades=n,
        iterations=iterations,
        actual_return_pct=actual_ret,
        actual_max_dd_pct=actual_dd,
        p_profit_pct=(profitable / iterations) * 100.0,
        ret_p5=_percentile(rets, 5.0),
        ret_p50=_percentile(rets, 50.0),
        ret_p95=_percentile(rets, 95.0),
        dd_p50=_percentile(dds, 50.0),
        dd_p95=_percentile(dds, 95.0),
        dd_worst=dds[-1],
        streak_p95=int(round(_percentile([float(s) for s in streaks], 95.0))),
    )


def format_monte_carlo(name: str, summary: Optional[MonteCarloSummary]) -> str:
    if summary is None:
        return f"  {name:<26} not enough closed trades for Monte Carlo"
    note = f" (low sample: {summary.trades})" if summary.trades < 10 else ""
    return (
        f"  {name:<26} trades={summary.trades:<3} "
        f"P(>0)={summary.p_profit_pct:>5.1f}%  "
        f"ret[5/50/95]={summary.ret_p5:>+6.2f}% / {summary.ret_p50:>+6.2f}% / {summary.ret_p95:>+6.2f}%  "
        f"DD[50/95/max]={summary.dd_p50:>5.2f}% / {summary.dd_p95:>5.2f}% / {summary.dd_worst:>5.2f}%  "
        f"lossStreak95={summary.streak_p95}{note}"
    )


def run_fee_stress(
    template: BotState,
    candles: List[Candle],
    btc_candles: Optional[List[Candle]] = None,
    scenarios: Sequence[Tuple[str, D, D, D]] = FEE_SCENARIOS,
) -> List[Tuple[str, BacktestResult]]:
    """Run the exact same bot across realistic maker/taker fee + slippage tiers."""
    print(f"\nFee & Slippage Stress Test — {template.name} ({template.product}, {template.timeframe_sec}s)")
    print(
        f"{'Scenario':<24} {'Return':>9} {'MaxDD':>7} {'Closed':>6} "
        f"{'Fees':>9} {'Slip':>9} {'PF':>6}"
    )
    out: List[Tuple[str, BacktestResult]] = []
    for label, fee_rate, slippage_rate, spread_bps in scenarios:
        cfg = BotState.from_record(template.to_record())
        cfg.fee_rate = fee_rate
        cfg.slippage_rate = slippage_rate
        res = run_backtest(cfg, candles, spread_bps=spread_bps, warmup=HISTORY, btc_candles=btc_candles)
        out.append((label, res))
        pnls = [t.realized_pnl for t in res.trades if t.realized_pnl is not None]
        wins = [p for p in pnls if p > 0]
        losses = [-p for p in pnls if p <= 0]
        pf = f"{sum(wins) / sum(losses):.2f}" if sum(losses) else "n/a"
        print(
            f"{label:<24} {res.bot.net_return_pct:>+8.2f}% {res.bot.max_drawdown_pct:>6.2f}% "
            f"{len(pnls):>6} ${res.bot.total_fees:>8.2f} ${res.bot.total_slippage:>8.2f} {pf:>6}",
            flush=True,
        )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Long-history backtest of the preset bots")
    parser.add_argument("--days", type=int, default=730)
    parser.add_argument("--windows", type=int, default=4)
    parser.add_argument("--fee", type=D, help="Override fee per side, e.g. 0.006")
    parser.add_argument("--bot", type=str, default="", help="Optional single bot ID filter")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--monte-carlo", action="store_true", help="Run bootstrap Monte Carlo luck/drawdown test")
    parser.add_argument("--iterations", type=int, default=1000, help="Monte Carlo iterations (default 1000)")
    parser.add_argument("--seed", type=int, default=42, help="RNG seed for reproducible Monte Carlo runs")
    parser.add_argument("--stress-fees", action="store_true", help="Compare maker/taker fee and slippage tiers")
    args = parser.parse_args()

    feed = CoinbaseFeed()
    loaded: Dict[Tuple[str, int], List[Candle]] = {}

    def get_candles(product: str, gran: int) -> List[Candle]:
        key = (product, gran)
        if key not in loaded:
            loaded[key] = load(feed, product, gran, args.days, args.refresh)
        return loaded[key]

    run_windows = not (args.monte_carlo or args.stress_fees) or args.windows != 4

    mc_lines: List[str] = []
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
        if run_windows:
            evaluate(bot, candles, args.windows, btc_candles=btc_candles)
        full_for_mc: Optional[BacktestResult] = None
        if args.stress_fees:
            stress_out = run_fee_stress(bot, candles, btc_candles=btc_candles)
            for _label, sres in stress_out:
                if (
                    sres.bot.fee_rate == bot.fee_rate
                    and sres.bot.slippage_rate == bot.slippage_rate
                ):
                    full_for_mc = sres
                    break
        if args.monte_carlo and bot.strategy != "buy_hold":
            full = (
                full_for_mc
                if full_for_mc is not None
                else run_backtest(bot, candles, warmup=HISTORY, btc_candles=btc_candles)
            )
            pnls = [float(t.realized_pnl) for t in full.trades if t.realized_pnl is not None]
            summary = monte_carlo(
                pnls,
                starting_capital=float(bot.starting_capital),
                iterations=args.iterations,
                seed=args.seed,
            )
            mc_lines.append(format_monte_carlo(bot.name, summary))

    if mc_lines:
        print(f"\nMonte Carlo Bootstrap ({args.iterations} runs, seed={args.seed}, full {args.days}d closed trades)")
        for line in mc_lines:
            print(line)


if __name__ == "__main__":
    main()
