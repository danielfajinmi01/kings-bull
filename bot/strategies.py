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
        "label": "EMA 12/26 Trend",
        "summary": "Buys confirmed EMA 12/26 uptrends above the 50-EMA macro filter with anti-churn deadband; exits on decisive trend breakdown.",
        "min_candles": 26,
    },
    "rsi_reversion": {
        "label": "RSI(14) Mean Reversion",
        "summary": "Buys confirmed oversold bounces (RSI < 32 turning up on a green bar) and takes profit on stretched overbought rallies.",
        "min_candles": 20,
    },
    "donchian_breakout": {
        "label": "Donchian 20/10 Breakout",
        "summary": "Buys confirmed closed-candle breakouts above the 20-bar high in an uptrend and exits on a 10-bar low breakdown.",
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


def compute_atr(candles: List[Candle], period: int = 14) -> List[D]:
    if len(candles) <= period:
        return []
    trs: List[D] = []
    for i in range(1, len(candles)):
        prev_close = candles[i - 1].close
        c = candles[i]
        tr = max(
            c.high - c.low,
            abs(c.high - prev_close),
            abs(c.low - prev_close),
        )
        trs.append(tr)
    avg_tr = sum(trs[:period], D(0)) / D(period)
    out = [avg_tr]
    p_minus_1 = D(period - 1)
    p = D(period)
    for tr in trs[period:]:
        avg_tr = (avg_tr * p_minus_1 + tr) / p
        out.append(avg_tr)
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
    latest = candles[-1]
    macro_ema = compute_ema(closes, 50) if len(closes) >= 55 else []

    if strategy == "ema_crossover":
        fast = compute_ema(closes, 12)
        slow = compute_ema(closes, 26)
        if len(fast) < 2 or len(slow) < 2:
            return Signal("HOLD", "Warming up EMA 12/26")
        f_now, f_prev = fast[-1], fast[-2]
        s_now = slow[-1]
        spread_pct = ((f_now - s_now) / s_now) * D("100") if s_now > 0 else D(0)
        rising = f_now > f_prev
        above_macro = (
            True
            if not macro_ema
            else (latest.close > macro_ema[-1] and macro_ema[-1] >= macro_ema[-3])
        )

        if not has_position:
            # Require a meaningful +0.25% EMA spread, rising momentum, close above fast EMA,
            # and macro uptrend alignment to avoid paying fees on sideways micro-crosses.
            if (
                spread_pct >= D("0.25")
                and rising
                and latest.close >= f_now
                and above_macro
            ):
                return Signal(
                    "BUY",
                    f"Confirmed uptrend: EMA12 {_fmt(f_now)} > EMA26 {_fmt(s_now)} (+{_fmt(spread_pct)}% & rising)",
                )
            if not above_macro and macro_ema:
                return Signal(
                    "HOLD",
                    f"Macro filter flat: close {_fmt(latest.close)} vs EMA50 {_fmt(macro_ema[-1])} (EMA spread {_fmt(spread_pct)}%)",
                )
            return Signal(
                "HOLD",
                f"Waiting for strong uptrend (>=+0.25%): EMA12 {_fmt(f_now)} vs EMA26 {_fmt(s_now)} ({_fmt(spread_pct)}%)",
            )
        else:
            # Avoid exiting on micro-noise: require decisive bearish spread (-0.30%)
            # with price closed below the slow EMA.
            if spread_pct <= D("-0.30") and f_now < f_prev and latest.close < s_now:
                return Signal(
                    "SELL",
                    f"Bearish reversal: EMA12 {_fmt(f_now)} < EMA26 {_fmt(s_now)} ({_fmt(spread_pct)}%)",
                )
            return Signal(
                "HOLD",
                f"Riding trend: EMA12 {_fmt(f_now)} vs EMA26 {_fmt(s_now)} ({_fmt(spread_pct)}%)",
            )

    if strategy == "rsi_reversion":
        rsis = compute_rsi(closes, 14)
        if len(rsis) < 2:
            return Signal("HOLD", "Warming up RSI(14)")
        rsi_now, rsi_prev = rsis[-1], rsis[-2]
        turning_up = rsi_now > rsi_prev
        bullish_bar = latest.close >= latest.open
        deep_crash = (
            bool(macro_ema)
            and latest.close < macro_ema[-1] * D("0.92")
            and (rsi_now - rsi_prev) < D("2.5")
        )

        if not has_position:
            # Require oversold condition AND actual upward turn on a non-red candle
            # (never blindly catch a falling knife while RSI is still dropping).
            oversold_zone = rsi_prev < D("32") or rsi_now < D("32")
            if oversold_zone and turning_up and bullish_bar and not deep_crash:
                return Signal(
                    "BUY",
                    f"Confirmed oversold bounce: RSI(14)={_fmt(rsi_now)} up from {_fmt(rsi_prev)}",
                )
            if deep_crash:
                return Signal(
                    "HOLD",
                    f"Skipping falling knife: RSI(14)={_fmt(rsi_now)} deep below EMA50",
                )
            return Signal(
                "HOLD",
                f"Waiting for oversold bounce (<32 turning up): RSI(14)={_fmt(rsi_now)} (prev {_fmt(rsi_prev)})",
            )
        else:
            if rsi_now >= D("68") or (rsi_now >= D("64") and rsi_now < rsi_prev):
                return Signal(
                    "SELL",
                    f"Overbought profit exit: RSI(14)={_fmt(rsi_now)} (prev {_fmt(rsi_prev)})",
                )
            return Signal(
                "HOLD",
                f"Holding reversion: RSI(14)={_fmt(rsi_now)} (exit >= 68)",
            )

    if strategy == "donchian_breakout":
        # Exclude the very last closed bar when forming the prior 20-bar / 10-bar channels
        prior_20 = candles[-21:-1]
        prior_10 = candles[-11:-1]
        high_20 = max(c.high for c in prior_20)
        low_10 = min(c.low for c in prior_10)
        above_macro = True if not macro_ema else (latest.close > macro_ema[-1])

        if not has_position:
            # Require a closed bullish breakout at least 0.15% above the 20-bar high
            # (eliminates intrabar wick fakeouts).
            breakout_level = high_20 * D("1.0015")
            if latest.close > breakout_level and latest.close >= latest.open and above_macro:
                return Signal(
                    "BUY",
                    f"Confirmed close breakout above 20-bar high {_fmt(high_20)} (close {_fmt(latest.close)})",
                )
            dist = ((high_20 - live_price) / high_20) * D("100") if high_20 > 0 else D(0)
            if not above_macro and macro_ema:
                return Signal(
                    "HOLD",
                    f"Downtrend filter active: close {_fmt(latest.close)} < EMA50 {_fmt(macro_ema[-1])}",
                )
            return Signal(
                "HOLD",
                f"Watching 20-bar high {_fmt(high_20)} ({_fmt(dist)}% away)",
            )
        else:
            if latest.close < low_10 * D("0.999"):
                return Signal(
                    "SELL",
                    f"Breakdown below 10-bar low {_fmt(low_10)} (close {_fmt(latest.close)})",
                )
            return Signal(
                "HOLD",
                f"Holding breakout above 10-bar floor {_fmt(low_10)}",
            )

    return Signal("HOLD", "No action")
