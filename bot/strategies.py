"""Transparent, deterministic paper-trading strategies."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal as D
from typing import List, Optional

from .market import Candle


@dataclass(frozen=True)
class Signal:
    action: str  # "BUY" | "SELL" | "HOLD"
    reason: str


STRATEGY_META = {
    "ema_crossover": {
        "label": "EMA 9/21 Trend",
        "summary": "Buys when fast 9-EMA rises above slow 21-EMA with positive momentum; exits on bearish cross.",
        "min_candles": 26,
    },
    "rsi_reversion": {
        "label": "RSI(14) Mean Reversion",
        "summary": "Buys oversold dips (RSI < 32 turning up) and takes profits when stretched (RSI > 68).",
        "min_candles": 20,
    },
    "donchian_breakout": {
        "label": "Donchian 20/10 Breakout",
        "summary": "Buys on a new 20-candle high breakout and exits on a 10-candle low breakdown.",
        "min_candles": 22,
    },
    "buy_hold": {
        "label": "Buy & Hold Benchmark",
        "summary": "Buys once on startup with the same allocation and fee model so you can measure true strategy edge.",
        "min_candles": 1,
    },
}


def compute_ema(values: List[D], period: int) -> List[D]:
    if len(values) < period:
        return []
    k = D(2) / D(period + 1)
    one_minus_k = D(1) - k
    seed = sum(values[:period], D(0)) / D(period)
    out = [seed]
    for v in values[period:]:
        out.append(v * k + out[-1] * one_minus_k)
    return out


def compute_rsi(closes: List[D], period: int = 14) -> List[D]:
    if len(closes) <= period:
        return []
    gains: List[D] = []
    losses: List[D] = []
    for i in range(1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gains.append(delta if delta > 0 else D(0))
        losses.append(-delta if delta < 0 else D(0))

    avg_gain = sum(gains[:period], D(0)) / D(period)
    avg_loss = sum(losses[:period], D(0)) / D(period)

    def to_rsi(ag: D, al: D) -> D:
        if al == 0:
            return D("100") if ag > 0 else D("50")
        rs = ag / al
        return D("100") - (D("100") / (D(1) + rs))

    out = [to_rsi(avg_gain, avg_loss)]
    p_minus_1 = D(period - 1)
    p = D(period)
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * p_minus_1 + gains[i]) / p
        avg_loss = (avg_loss * p_minus_1 + losses[i]) / p
        out.append(to_rsi(avg_gain, avg_loss))
    return out


def _fmt(val: D, places: str = "0.01") -> str:
    return str(val.quantize(D(places)))


def evaluate_strategy(
    strategy: str,
    candles: List[Candle],
    has_position: bool,
    live_price: D,
) -> Signal:
    if strategy == "buy_hold":
        if not has_position:
            return Signal("BUY", f"Initial benchmark entry at live price {_fmt(live_price)}")
        return Signal("HOLD", f"Holding benchmark position (live {_fmt(live_price)})")

    meta = STRATEGY_META.get(strategy)
    if not meta:
        return Signal("HOLD", f"Unknown strategy: {strategy}")

    if len(candles) < meta["min_candles"]:
        return Signal(
            "HOLD",
            f"Warming up candles ({len(candles)}/{meta['min_candles']})",
        )

    closes = [c.close for c in candles]

    if strategy == "ema_crossover":
        fast = compute_ema(closes, 9)
        slow = compute_ema(closes, 21)
        # Align last 2 values
        f_now, f_prev = fast[-1], fast[-2]
        s_now, s_prev = slow[-1], slow[-2]
        spread_pct = ((f_now - s_now) / s_now) * D("100") if s_now > 0 else D(0)
        rising = f_now > f_prev
        if not has_position:
            # Require fast > slow by at least 0.05% and rising to avoid micro-whipsaw
            if spread_pct >= D("0.05") and rising:
                return Signal(
                    "BUY",
                    f"EMA9 {_fmt(f_now)} > EMA21 {_fmt(s_now)} (+{_fmt(spread_pct)}% & rising)",
                )
            return Signal(
                "HOLD",
                f"Waiting for uptrend: EMA9 {_fmt(f_now)} vs EMA21 {_fmt(s_now)} ({_fmt(spread_pct)}%)",
            )
        else:
            if spread_pct <= D("-0.05") and f_now <= f_prev:
                return Signal(
                    "SELL",
                    f"Bearish cross: EMA9 {_fmt(f_now)} < EMA21 {_fmt(s_now)} ({_fmt(spread_pct)}%)",
                )
            return Signal(
                "HOLD",
                f"Riding trend: EMA9 {_fmt(f_now)} vs EMA21 {_fmt(s_now)} ({_fmt(spread_pct)}%)",
            )

    if strategy == "rsi_reversion":
        rsis = compute_rsi(closes, 14)
        if len(rsis) < 2:
            return Signal("HOLD", "Warming up RSI(14)")
        rsi_now, rsi_prev = rsis[-1], rsis[-2]
        if not has_position:
            if rsi_now < D("32") and rsi_now >= rsi_prev:
                return Signal(
                    "BUY",
                    f"Oversold bounce: RSI(14)={_fmt(rsi_now)} (prev {_fmt(rsi_prev)})",
                )
            if rsi_now < D("25"):
                return Signal(
                    "BUY",
                    f"Deep oversold: RSI(14)={_fmt(rsi_now)} < 25",
                )
            return Signal(
                "HOLD",
                f"Neutral RSI(14)={_fmt(rsi_now)} (entry < 32)",
            )
        else:
            if rsi_now > D("68"):
                return Signal(
                    "SELL",
                    f"Overbought exit: RSI(14)={_fmt(rsi_now)} > 68",
                )
            return Signal(
                "HOLD",
                f"Holding reversion: RSI(14)={_fmt(rsi_now)} (exit > 68)",
            )

    if strategy == "donchian_breakout":
        # Exclude the very last closed bar when forming the prior 20-bar channel
        prior_20 = candles[-21:-1]
        prior_10 = candles[-11:-1]
        latest = candles[-1]
        high_20 = max(c.high for c in prior_20)
        low_10 = min(c.low for c in prior_10)
        if not has_position:
            if latest.close > high_20 or live_price > high_20 * D("1.0005"):
                return Signal(
                    "BUY",
                    f"Breakout above 20-bar high {_fmt(high_20)} (live {_fmt(live_price)})",
                )
            dist = ((high_20 - live_price) / high_20) * D("100") if high_20 > 0 else D(0)
            return Signal(
                "HOLD",
                f"Watching 20-bar high {_fmt(high_20)} ({_fmt(dist)}% away)",
            )
        else:
            if latest.close < low_10:
                return Signal(
                    "SELL",
                    f"Breakdown below 10-bar low {_fmt(low_10)} (close {_fmt(latest.close)})",
                )
            return Signal(
                "HOLD",
                f"Holding breakout above 10-bar floor {_fmt(low_10)}",
            )

    return Signal("HOLD", "No action")
