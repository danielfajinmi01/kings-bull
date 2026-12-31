"""Historical candle backtester for comparing paper-trading strategies (stdlib only).

Usage:
    # Replay live historical Coinbase candles (last 300 bars)
    python3 -m bot.backtest --product BTC-USD --granularity 3600

    # Replay local candles.json offline (zero network required)
    python3 -m bot.backtest --candles-json candles.json --granularity 3600
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal as D
import json
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from .engine import BotState, TradeFill, default_bots, step_bot
from .market import ALLOWED_GRANULARITIES, Candle, CoinbaseFeed, Tick


@dataclass(frozen=True)
class BacktestResult:
    bot: BotState
    trades: List[TradeFill]
    bars_evaluated: int


def load_candles_from_json(path: Path) -> List[Candle]:
    """Load candles from list [[ts, low, high, open, close, vol]], object list, or {ts: [open, close]} map."""
    raw = json.loads(path.read_text())
    candles: List[Candle] = []

    if isinstance(raw, dict) and "candles" not in raw:
        # Legacy paper.py format: {"1797570000": ["44585.33", "44779.57"], ...}
        for ts_str, ohlc in raw.items():
            ts = int(ts_str)
            if isinstance(ohlc, (list, tuple)) and len(ohlc) == 2:
                op, cl = D(str(ohlc[0])), D(str(ohlc[1]))
                candles.append(
                    Candle(
                        ts=ts,
                        low=min(op, cl),
                        high=max(op, cl),
                        open=op,
                        close=cl,
                        volume=D("0"),
                    )
                )
            elif isinstance(ohlc, (list, tuple)) and len(ohlc) >= 4:
                candles.append(
                    Candle(
                        ts=ts,
                        low=D(str(ohlc[0])),
                        high=D(str(ohlc[1])),
                        open=D(str(ohlc[2])),
                        close=D(str(ohlc[3])),
                        volume=D(str(ohlc[4])) if len(ohlc) > 4 else D("0"),
                    )
                )
        candles.sort(key=lambda c: c.ts)
        return candles

    rows = raw.get("candles", raw) if isinstance(raw, dict) else raw
    for row in rows:
        if isinstance(row, dict):
            candles.append(
                Candle(
                    ts=int(row["ts"]),
                    low=D(str(row["low"])),
                    high=D(str(row["high"])),
                    open=D(str(row["open"])),
                    close=D(str(row["close"])),
                    volume=D(str(row.get("volume", "0"))),
                )
            )
        else:
            candles.append(
                Candle(
                    ts=int(row[0]),
                    low=D(str(row[1])),
                    high=D(str(row[2])),
                    open=D(str(row[3])),
                    close=D(str(row[4])),
                    volume=D(str(row[5])) if len(row) > 5 else D("0"),
                )
            )
    candles.sort(key=lambda c: c.ts)
    return candles


def _make_bar_tick(product: str, price: D, spread_bps: D, ts: datetime) -> Tick:
    half = price * (spread_bps / D("20000"))
    return Tick(
        product=product,
        price=price,
        bid=price - half,
        ask=price + half,
        open_24h=price,
        change_24h_pct=D("0"),
        volume_24h=D("0"),
        updated_at=ts.isoformat(),
    )


def run_backtest(
    template: BotState,
    candles: List[Candle],
    spread_bps: D = D("4"),
    warmup: int = 55,
    btc_candles: Optional[List[Candle]] = None,
) -> BacktestResult:
    """Replay exact step_bot() rules across closed historical candles without lookahead.

    For each bar i, strategy signals only see candles[:i] (strictly closed prior bars),
    while intrabar stop-loss / take-profit / trailing stops are conservatively checked
    against bar i's open -> low -> high -> close path.
    """
    bot = BotState.from_record(template.to_record())
    effective_warmup = warmup if len(candles) > warmup else max(1, min(26, len(candles) - 1))
    start_idx = min(effective_warmup, len(candles))
    if candles:
        first_ts = datetime.fromtimestamp(candles[start_idx - 1].ts, tz=timezone.utc)
        bot.reset(now=first_ts)
    trades: List[TradeFill] = []
    bars = 0
    loss_streak = 0

    btc_ptr = 0
    btc_len = len(btc_candles) if btc_candles else 0

    for i in range(start_idx, len(candles)):
        bar = candles[i]
        history = candles[max(0, i - 250) : i]
        bars += 1

        btc_history: Optional[List[Candle]] = None
        if btc_candles and bot.product != "BTC-USD":
            while btc_ptr < btc_len and btc_candles[btc_ptr].ts < bar.ts:
                btc_ptr += 1
            if btc_ptr > 0:
                btc_history = btc_candles[max(0, btc_ptr - 250) : btc_ptr]

        # Always evaluate bar.open first with strictly closed prior history.
        open_ts = datetime.fromtimestamp(bar.ts, tz=timezone.utc)
        open_tick = _make_bar_tick(bot.product, bar.open, spread_bps, open_ts)
        bot, fill = step_bot(
            bot,
            open_tick,
            history,
            now=open_ts,
            btc_candles=btc_history,
            recent_loss_streak=loss_streak,
        )
        if fill is not None:
            trades.append(fill)
            if fill.side == "sell" and fill.realized_pnl is not None:
                loss_streak = loss_streak + 1 if fill.realized_pnl <= 0 else 0

        # If holding a position (either carried in or just opened on bar.open),
        # check intrabar low -> high -> close conservatively so stop-losses fire first.
        if bot.base_qty > 0:
            for step_idx, px in enumerate((bar.low, bar.high, bar.close), start=1):
                tick_ts = datetime.fromtimestamp(bar.ts + step_idx, tz=timezone.utc)
                tick = _make_bar_tick(bot.product, px, spread_bps, tick_ts)
                bot, fill = step_bot(
                    bot,
                    tick,
                    history,
                    now=tick_ts,
                    btc_candles=btc_history,
                    recent_loss_streak=loss_streak,
                )
                if fill is not None:
                    trades.append(fill)
                    if fill.side == "sell" and fill.realized_pnl is not None:
                        loss_streak = loss_streak + 1 if fill.realized_pnl <= 0 else 0
                if bot.base_qty == 0:
                    break

    return BacktestResult(bot=bot, trades=trades, bars_evaluated=bars)


def compare_strategies(
    product: str,
    candles: List[Candle],
    granularity: int,
    spread_bps: D = D("4"),
) -> List[BacktestResult]:
    """Run all default strategy presets on the same candle series for apples-to-apples comparison."""
    results: List[BacktestResult] = []
    for preset in default_bots():
        bot = BotState.from_record(preset.to_record())
        bot.product = product
        if bot.strategy != "buy_hold":
            bot.timeframe_sec = granularity
            bot.cooldown_sec = max(bot.cooldown_sec, granularity)
        results.append(run_backtest(bot, candles, spread_bps=spread_bps))
    return results


def format_report(results: Iterable[BacktestResult], product: str, granularity: int) -> str:
    res_list = list(results)
    bars = res_list[0].bars_evaluated if res_list else 0
    lines = [
        f"Backtest Report — {product} ({granularity}s candles, {bars} bars evaluated)",
        "-" * 92,
        f"{'Strategy':<28} {'Net P&L':>10} {'Return':>8} {'W/L':>8} {'Trades':>7} {'Fees+Slip':>10} {'Max DD':>8}",
        "-" * 92,
    ]
    for r in res_list:
        b = r.bot
        wl = f"{b.wins}W/{b.losses}L"
        costs = b.total_fees + b.total_slippage
        lines.append(
            f"{b.name:<28} {b.net_pnl:>+10.2f} {b.net_return_pct:>+7.2f}% "
            f"{wl:>8} {b.trades_count:>7} ${costs:>9.2f} {-b.max_drawdown_pct:>7.2f}%"
        )
    lines.append("-" * 92)
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Backtest PaperDesk trading strategies")
    parser.add_argument("--product", default="BTC-USD")
    parser.add_argument("--granularity", type=int, default=3600, choices=ALLOWED_GRANULARITIES)
    parser.add_argument("--candles-json", type=str, default="", help="Optional local JSON candle file")
    parser.add_argument("--spread-bps", default="4", help="Simulated bid/ask spread in bps (default 4)")
    args = parser.parse_args()

    if args.candles_json:
        candles = load_candles_from_json(Path(args.candles_json))
    else:
        feed = CoinbaseFeed()
        candles = feed.fetch_closed_candles(args.product, granularity=args.granularity, limit=300)

    if len(candles) < 30:
        raise SystemExit(f"Need at least 30 closed candles to backtest, got {len(candles)}")

    results = compare_strategies(
        product=args.product,
        candles=candles,
        granularity=args.granularity,
        spread_bps=D(str(args.spread_bps)),
    )
    print(format_report(results, args.product, args.granularity))


if __name__ == "__main__":
    main()
