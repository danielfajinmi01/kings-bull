"""Offline research lab: test candidate edges against cached 2-year 6h data.

Live trading bots and bot/strategies.py are NOT modified by this module.

Usage:
    python3 -m bot.experiments --days 730
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal as D
import math
from typing import Callable, List, Optional, Sequence, Tuple

from .engine import BotState, default_bots
from .market import Candle, CoinbaseFeed
from .research import HISTORY, load, monte_carlo
from .strategies import evaluate_strategy

FEE_RATE = 0.0025
SLIPPAGE_RATE = 0.0005
SPREAD_HALF = 0.0002  # 4 bps full spread / 2
START_CAP = 10000.0
BASE_ALLOC = 0.25


@dataclass(frozen=True)
class FloatBar:
    ts: int
    low: float
    high: float
    open: float
    close: float
    volume: float


@dataclass(frozen=True)
class ExpResult:
    label: str
    return_pct: float
    max_dd_pct: float
    closed: int
    profit_factor: Optional[float]
    mc_p_profit: Optional[float]
    fees: float


def _to_float_bars(candles: Sequence[Candle]) -> List[FloatBar]:
    return [
        FloatBar(
            ts=c.ts,
            low=float(c.low),
            high=float(c.high),
            open=float(c.open),
            close=float(c.close),
            volume=float(c.volume),
        )
        for c in candles
    ]


def _ema(values: Sequence[float], period: int) -> List[float]:
    if not values:
        return []
    k = 2.0 / (period + 1.0)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _atr(bars: Sequence[FloatBar], period: int = 14) -> List[float]:
    if len(bars) < 2:
        return [0.0] * len(bars)
    trs = [bars[0].high - bars[0].low]
    for i in range(1, len(bars)):
        prev_c = bars[i - 1].close
        b = bars[i]
        trs.append(max(b.high - b.low, abs(b.high - prev_c), abs(b.low - prev_c)))
    out = [trs[0]]
    for i in range(1, len(trs)):
        if i < period:
            out.append(sum(trs[: i + 1]) / (i + 1))
        else:
            out.append((out[-1] * (period - 1) + trs[i]) / period)
    return out


def resample_daily_ema_bull(bars: Sequence[FloatBar], period: int = 20) -> List[bool]:
    """For each bar i, return True iff the latest strictly closed UTC daily bar > EMA(period)."""
    daily_closes: List[float] = []
    cur_day: Optional[int] = None
    cur_close = 0.0
    flags: List[bool] = []
    for b in bars:
        day = b.ts // 86400
        if cur_day is None:
            cur_day = day
            cur_close = b.close
        elif day != cur_day:
            daily_closes.append(cur_close)
            cur_day = day
            cur_close = b.close
        else:
            cur_close = b.close

        if len(daily_closes) < period:
            flags.append(False)
        else:
            ema_val = _ema(daily_closes, period)[-1]
            flags.append(daily_closes[-1] > ema_val)
    return flags


def supertrend_direction(
    bars: Sequence[FloatBar], period: int = 10, mult: float = 3.0
) -> List[int]:
    """Return +1 (bull) or -1 (bear) Supertrend state for each closed bar."""
    n = len(bars)
    if n == 0:
        return []
    atrs = _atr(bars, period)
    final_upper = [0.0] * n
    final_lower = [0.0] * n
    direction = [1] * n
    for i in range(n):
        hl2 = (bars[i].high + bars[i].low) / 2.0
        basic_u = hl2 + mult * atrs[i]
        basic_l = hl2 - mult * atrs[i]
        if i == 0:
            final_upper[i] = basic_u
            final_lower[i] = basic_l
            direction[i] = 1
            continue
        final_upper[i] = (
            basic_u
            if (basic_u < final_upper[i - 1] or bars[i - 1].close > final_upper[i - 1])
            else final_upper[i - 1]
        )
        final_lower[i] = (
            basic_l
            if (basic_l > final_lower[i - 1] or bars[i - 1].close < final_lower[i - 1])
            else final_lower[i - 1]
        )
        if direction[i - 1] == -1 and bars[i].close > final_upper[i]:
            direction[i] = 1
        elif direction[i - 1] == 1 and bars[i].close < final_lower[i]:
            direction[i] = -1
        else:
            direction[i] = direction[i - 1]
    return direction


def bollinger_squeeze_signals(
    bars: Sequence[FloatBar],
    bb_period: int = 20,
    num_std: float = 2.0,
    lookback: int = 60,
) -> Tuple[List[bool], List[bool]]:
    """Return (buy_flags, exit_flags) for Bollinger squeeze breakouts above EMA100."""
    n = len(bars)
    closes = [b.close for b in bars]
    ema100 = _ema(closes, 100)
    widths: List[float] = [0.0] * n
    mids: List[float] = [0.0] * n
    uppers: List[float] = [0.0] * n
    for i in range(bb_period - 1, n):
        window = closes[i - bb_period + 1 : i + 1]
        mid = sum(window) / bb_period
        var = sum((x - mid) ** 2 for x in window) / bb_period
        std = math.sqrt(var)
        mids[i] = mid
        uppers[i] = mid + num_std * std
        widths[i] = (2.0 * num_std * std / mid) if mid > 0 else 0.0

    buys = [False] * n
    exits = [False] * n
    for i in range(max(bb_period, lookback, 100), n):
        prev_widths = sorted(widths[i - lookback : i])
        median_w = prev_widths[len(prev_widths) // 2]
        # Require the prior bar to have been compressed below the 60-bar median bandwidth
        squeezed = widths[i - 1] <= median_w and median_w > 0
        buys[i] = squeezed and closes[i] > uppers[i] and closes[i] > ema100[i]
        exits[i] = closes[i] < mids[i]
    return buys, exits


def _simulate(
    label: str,
    bars: Sequence[FloatBar],
    sl_pct: float,
    tp_pct: float,
    cooldown_bars: int,
    signal_fn: Callable[[int, bool], str],
    size_mult_fn: Optional[Callable[[int], float]] = None,
    warmup: int = HISTORY,
    btc_daily_bull: Optional[Sequence[bool]] = None,
) -> ExpResult:
    cash = START_CAP
    qty = 0.0
    entry = 0.0
    peak = START_CAP
    max_dd = 0.0
    fees = 0.0
    cd_until = -1
    pnls: List[float] = []

    def mark(bid: float) -> float:
        net_pos = qty * bid * (1.0 - SLIPPAGE_RATE) * (1.0 - FEE_RATE) if qty > 0 else 0.0
        return cash + net_pos

    for i in range(warmup, len(bars)):
        b = bars[i]
        # Evaluate intrabar stops first on existing position
        if qty > 0:
            for px in (b.open, b.low, b.high, b.close):
                bid = px * (1.0 - SPREAD_HALF)
                eq = mark(bid)
                if eq > peak:
                    peak = eq
                if peak > 0:
                    max_dd = max(max_dd, (peak - eq) / peak * 100.0)
                stop_hit = sl_pct > 0 and bid <= entry * (1.0 - sl_pct)
                tp_hit = tp_pct > 0 and bid >= entry * (1.0 + tp_pct)
                if stop_hit or tp_hit:
                    fill = bid * (1.0 - SLIPPAGE_RATE)
                    gross = qty * fill
                    fee = gross * FEE_RATE
                    net = gross - fee
                    cost = qty * entry * (1.0 + FEE_RATE)
                    pnls.append(net - cost)
                    cash += net
                    fees += fee
                    qty = 0.0
                    entry = 0.0
                    cd_until = i + cooldown_bars if stop_hit else i + 1
                    break

        action = signal_fn(i - 1, qty > 0)
        ask = b.open * (1.0 + SPREAD_HALF)
        bid = b.open * (1.0 - SPREAD_HALF)

        if action == "BUY" and qty == 0 and i >= cd_until:
            if btc_daily_bull is None or btc_daily_bull[i - 1]:
                mult = size_mult_fn(i - 1) if size_mult_fn else 1.0
                budget = min(START_CAP * BASE_ALLOC * mult, cash)
                if budget >= 10.0:
                    fill = ask * (1.0 + SLIPPAGE_RATE)
                    qty = budget / (fill * (1.0 + FEE_RATE))
                    fee = qty * fill * FEE_RATE
                    cash -= budget
                    fees += fee
                    entry = fill
        elif action == "SELL" and qty > 0:
            fill = bid * (1.0 - SLIPPAGE_RATE)
            gross = qty * fill
            fee = gross * FEE_RATE
            net = gross - fee
            cost = qty * entry * (1.0 + FEE_RATE)
            pnls.append(net - cost)
            cash += net
            fees += fee
            qty = 0.0
            entry = 0.0
            cd_until = i + 1

        eq = mark(b.close * (1.0 - SPREAD_HALF))
        if eq > peak:
            peak = eq
        if peak > 0:
            max_dd = max(max_dd, (peak - eq) / peak * 100.0)

    final_eq = mark(bars[-1].close * (1.0 - SPREAD_HALF)) if bars else START_CAP
    ret_pct = (final_eq - START_CAP) / START_CAP * 100.0
    wins = [p for p in pnls if p > 0]
    losses = [-p for p in pnls if p <= 0]
    pf = (sum(wins) / sum(losses)) if sum(losses) > 0 else None
    mc = monte_carlo(pnls, START_CAP, iterations=1000, seed=42)
    return ExpResult(
        label=label,
        return_pct=ret_pct,
        max_dd_pct=max_dd,
        closed=len(pnls),
        profit_factor=pf,
        mc_p_profit=mc.p_profit_pct if mc else None,
        fees=fees,
    )


def run_experiments_for_bot(
    bot: BotState,
    candles: List[Candle],
    btc_candles: Optional[List[Candle]] = None,
) -> List[ExpResult]:
    """Compare baseline 6h strategy against vol-sizing, 1d+6h filter, Supertrend, and BB squeeze."""
    bars = _to_float_bars(candles)
    atrs = _atr(bars, 14)
    daily_bull = resample_daily_ema_bull(bars, 20)
    btc_daily_bull = (
        resample_daily_ema_bull(_to_float_bars(btc_candles), 20)
        if btc_candles
        else daily_bull
    )
    st_dir = supertrend_direction(bars, period=10, mult=3.0)
    bb_buys, bb_exits = bollinger_squeeze_signals(bars)
    ema100 = _ema([b.close for b in bars], 100)

    # Precompute baseline live strategy signals using the exact production function
    buy_sig: List[bool] = [False] * len(candles)
    sell_sig: List[bool] = [False] * len(candles)
    btc_ptr = 0
    btc_len = len(btc_candles) if btc_candles else 0
    for i in range(HISTORY - 1, len(candles) - 1):
        hist = candles[max(0, i + 1 - 250) : i + 1]
        btc_hist = None
        if btc_candles and bot.product != "BTC-USD":
            while btc_ptr < btc_len and btc_candles[btc_ptr].ts <= candles[i].ts:
                btc_ptr += 1
            if btc_ptr > 0:
                btc_hist = btc_candles[max(0, btc_ptr - 250) : btc_ptr]
        live_px = candles[i + 1].open
        s_flat = evaluate_strategy(bot.strategy, hist, False, live_px, bot.product, btc_hist)
        s_pos = evaluate_strategy(bot.strategy, hist, True, live_px, bot.product, btc_hist)
        buy_sig[i] = s_flat.action == "BUY"
        sell_sig[i] = s_pos.action == "SELL"

    sl = float(bot.stop_loss_pct)
    tp = float(bot.take_profit_pct)
    cd_bars = max(1, bot.cooldown_sec // bot.timeframe_sec)

    def base_sig(idx: int, has_pos: bool) -> str:
        if has_pos and sell_sig[idx]:
            return "SELL"
        if not has_pos and buy_sig[idx]:
            return "BUY"
        return "HOLD"

    def vol_mult(idx: int) -> float:
        px = bars[idx].close
        if px <= 0 or atrs[idx] <= 0:
            return 1.0
        atr_pct = atrs[idx] / px
        target = 0.025  # 2.5% per 6h bar baseline volatility
        return max(0.5, min(1.5, target / atr_pct))

    def st_sig(idx: int, has_pos: bool) -> str:
        if idx < 1:
            return "HOLD"
        if not has_pos and st_dir[idx] == 1 and st_dir[idx - 1] == -1 and bars[idx].close > ema100[idx]:
            return "BUY"
        if has_pos and st_dir[idx] == -1:
            return "SELL"
        return "HOLD"

    def bb_sig(idx: int, has_pos: bool) -> str:
        if not has_pos and bb_buys[idx]:
            return "BUY"
        if has_pos and bb_exits[idx]:
            return "SELL"
        return "HOLD"

    # Combine own daily trend AND BTC daily trend when testing altcoins
    if btc_candles and bot.product != "BTC-USD":
        btc_len_f = len(btc_daily_bull)
        combined_daily = [
            daily_bull[i] and (btc_daily_bull[i] if i < btc_len_f else False)
            for i in range(len(bars))
        ]
    else:
        combined_daily = daily_bull

    return [
        _simulate("Baseline 6h (live)", bars, sl, tp, cd_bars, base_sig),
        _simulate("+ Vol Sizing (ATR)", bars, sl, tp, cd_bars, base_sig, size_mult_fn=vol_mult),
        _simulate("+ 1d EMA20 Filter", bars, sl, tp, cd_bars, base_sig, btc_daily_bull=combined_daily),
        _simulate("Supertrend (10, 3.0)", bars, 0.08, 0.0, cd_bars, st_sig),
        _simulate("BB Squeeze (20, 2.0)", bars, 0.08, 0.0, cd_bars, bb_sig),
    ]


def print_table(bot: BotState, results: Sequence[ExpResult]) -> None:
    print(f"\nExperiments — {bot.name} ({bot.product}, 6h)")
    print(
        f"{'Variant':<24} {'Return':>9} {'MaxDD':>7} {'Ret/DD':>7} "
        f"{'Closed':>6} {'PF':>6} {'MC P>0':>7} {'Fees':>8}"
    )
    for r in results:
        ret_dd = f"{r.return_pct / r.max_dd_pct:.2f}" if r.max_dd_pct > 0 else "n/a"
        pf = f"{r.profit_factor:.2f}" if r.profit_factor is not None else "n/a"
        mc = f"{r.mc_p_profit:.1f}%" if r.mc_p_profit is not None else "n/a"
        print(
            f"{r.label:<24} {r.return_pct:>+8.2f}% {r.max_dd_pct:>6.2f}% {ret_dd:>7} "
            f"{r.closed:>6} {pf:>6} {mc:>7} ${r.fees:>7.2f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline 6h strategy research experiments")
    parser.add_argument("--days", type=int, default=730)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()

    feed = CoinbaseFeed()
    btc_candles = load(feed, "BTC-USD", 21600, args.days, args.refresh)
    for bot in default_bots():
        if bot.strategy == "buy_hold":
            continue
        candles = (
            btc_candles
            if bot.product == "BTC-USD"
            else load(feed, bot.product, 21600, args.days, args.refresh)
        )
        res = run_experiments_for_bot(
            bot, candles, btc_candles=btc_candles if bot.product != "BTC-USD" else None
        )
        print_table(bot, res)


if __name__ == "__main__":
    main()
