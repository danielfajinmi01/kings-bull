"""Deterministic numerical Historical Analog ('Quant RAG') confidence filter.

Instead of feeding raw price text into an LLM at execution time, this module builds
scale-invariant feature vectors for each closed candle (RSI, EMA spread, macro EMA
distance, ATR volatility %, volume ratio, and 5-bar momentum), retrieves the top-K
nearest historical market states whose forward outcomes are strictly known (zero
lookahead), and scores whether similar past setups beat round-trip trading costs.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal as D
import math
from statistics import median
from typing import List, Optional, Tuple

from .market import Candle


@dataclass(frozen=True)
class AnalogAssessment:
    active: bool
    allow_entry: bool
    matches: int
    win_rate_pct: D
    median_return_pct: D
    net_edge_pct: D
    summary: str


def _ema_floats(values: List[float], period: int) -> List[Optional[float]]:
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if n < period:
        return out
    k = 2.0 / (period + 1.0)
    one_minus_k = 1.0 - k
    ema = sum(values[:period]) / period
    out[period - 1] = ema
    for i in range(period, n):
        ema = values[i] * k + ema * one_minus_k
        out[i] = ema
    return out


def _rsi_floats(closes: List[float], period: int = 14) -> List[Optional[float]]:
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if n <= period:
        return out
    gains = [0.0] * n
    losses = [0.0] * n
    for i in range(1, n):
        delta = closes[i] - closes[i - 1]
        if delta > 0:
            gains[i] = delta
        else:
            losses[i] = -delta
    avg_g = sum(gains[1 : period + 1]) / period
    avg_l = sum(losses[1 : period + 1]) / period

    def to_rsi(ag: float, al: float) -> float:
        if al <= 1e-12:
            return 100.0 if ag > 1e-12 else 50.0
        rs = ag / al
        return 100.0 - (100.0 / (1.0 + rs))

    out[period] = to_rsi(avg_g, avg_l)
    for i in range(period + 1, n):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
        out[i] = to_rsi(avg_g, avg_l)
    return out


def _atr_floats(candles: List[Candle], period: int = 14) -> List[Optional[float]]:
    n = len(candles)
    out: List[Optional[float]] = [None] * n
    if n <= period:
        return out
    trs = [0.0] * n
    for i in range(1, n):
        hi = float(candles[i].high)
        lo = float(candles[i].low)
        pc = float(candles[i - 1].close)
        trs[i] = max(hi - lo, abs(hi - pc), abs(lo - pc))
    atr = sum(trs[1 : period + 1]) / period
    out[period] = atr
    for i in range(period + 1, n):
        atr = (atr * (period - 1) + trs[i]) / period
        out[i] = atr
    return out


def _build_feature_vectors(candles: List[Candle]) -> List[Optional[Tuple[float, ...]]]:
    n = len(candles)
    closes = [float(c.close) for c in candles]
    vols = [float(c.volume) for c in candles]
    ema12 = _ema_floats(closes, 12)
    ema26 = _ema_floats(closes, 26)
    ema50 = _ema_floats(closes, 50)
    rsi14 = _rsi_floats(closes, 14)
    atr14 = _atr_floats(candles, 14)

    vectors: List[Optional[Tuple[float, ...]]] = [None] * n
    for i in range(26, n):
        c = closes[i]
        e12 = ema12[i]
        e26 = ema26[i]
        r = rsi14[i]
        a = atr14[i]
        if c <= 0 or e12 is None or e26 is None or e26 <= 0 or r is None or a is None:
            continue

        rsi_norm = (r - 50.0) / 25.0
        ema_spread_pct = ((e12 - e26) / e26) * 100.0
        e50 = ema50[i]
        macro_dist_pct = ((c - e50) / e50) * 100.0 if (e50 is not None and e50 > 0) else ema_spread_pct
        atr_pct = (a / c) * 100.0

        v_window = vols[max(0, i - 20) : i]
        avg_v = sum(v_window) / len(v_window) if v_window else 0.0
        vol_ratio = (min(vols[i] / avg_v, 3.0) - 1.0) if avg_v > 1e-12 else 0.0

        prev5 = closes[i - 5] if i >= 5 and closes[i - 5] > 0 else c
        ret5_pct = ((c - prev5) / prev5) * 100.0

        vectors[i] = (
            rsi_norm,
            ema_spread_pct,
            macro_dist_pct,
            atr_pct,
            vol_ratio,
            ret5_pct,
        )
    return vectors


def evaluate_historical_analogs(
    candles: List[Candle],
    fee_rate: D = D("0.0025"),
    slippage_rate: D = D("0.0005"),
    horizon: int = 6,
    min_history: int = 80,
) -> AnalogAssessment:
    """Find top-K historical market analogs and score forward outcome vs. trading costs.

    Strictly causal: only considers historical bars j where j + horizon <= len(candles) - 1
    so the entire forward outcome occurred before the latest closed bar.
    """
    n = len(candles)
    if n < min_history:
        return AnalogAssessment(
            active=False,
            allow_entry=True,
            matches=0,
            win_rate_pct=D("0"),
            median_return_pct=D("0"),
            net_edge_pct=D("0"),
            summary="",
        )

    vectors = _build_feature_vectors(candles)
    latest_idx = n - 1
    query = vectors[latest_idx]
    if query is None:
        return AnalogAssessment(
            active=False,
            allow_entry=True,
            matches=0,
            win_rate_pct=D("0"),
            median_return_pct=D("0"),
            net_edge_pct=D("0"),
            summary="",
        )

    # Strict causality: bar j's forward horizon ends on or before latest_idx
    max_cand = latest_idx - horizon
    candidates: List[Tuple[int, Tuple[float, ...]]] = []
    for j in range(26, max_cand + 1):
        vec = vectors[j]
        if vec is not None and candles[j].close > 0:
            candidates.append((j, vec))

    if len(candidates) < 20:
        return AnalogAssessment(
            active=False,
            allow_entry=True,
            matches=0,
            win_rate_pct=D("0"),
            median_return_pct=D("0"),
            net_edge_pct=D("0"),
            summary="",
        )

    # Standardize each feature dimension across candidate history
    dims = len(query)
    means = [0.0] * dims
    stds = [0.0] * dims
    m = float(len(candidates))
    for _, vec in candidates:
        for d in range(dims):
            means[d] += vec[d]
    for d in range(dims):
        means[d] /= m
    for _, vec in candidates:
        for d in range(dims):
            diff = vec[d] - means[d]
            stds[d] += diff * diff
    for d in range(dims):
        stds[d] = math.sqrt(stds[d] / m)

    def normalize(vec: Tuple[float, ...]) -> Tuple[float, ...]:
        res = []
        for d in range(dims):
            if stds[d] < 1e-9:
                res.append(0.0)
            else:
                z = (vec[d] - means[d]) / stds[d]
                res.append(max(-4.0, min(4.0, z)))
        return tuple(res)

    q_norm = normalize(query)
    scored: List[Tuple[float, int]] = []
    for j, vec in candidates:
        v_norm = normalize(vec)
        dist_sq = sum((q_norm[d] - v_norm[d]) ** 2 for d in range(dims))
        scored.append((dist_sq, j))

    scored.sort(key=lambda item: item[0])
    k = min(20, max(10, len(candidates) // 5))
    top_matches = scored[:k]

    fwd_returns_pct: List[float] = []
    for _, j in top_matches:
        c0 = float(candles[j].close)
        c1 = float(candles[j + horizon].close)
        if c0 > 0:
            fwd_returns_pct.append(((c1 - c0) / c0) * 100.0)

    if not fwd_returns_pct:
        return AnalogAssessment(
            active=False,
            allow_entry=True,
            matches=0,
            win_rate_pct=D("0"),
            median_return_pct=D("0"),
            net_edge_pct=D("0"),
            summary="",
        )

    matches = len(fwd_returns_pct)
    wins = sum(1 for r in fwd_returns_pct if r > 0.0)
    win_rate = (wins / matches) * 100.0
    med_ret = median(fwd_returns_pct)
    round_trip_pct = float((fee_rate + slippage_rate) * D(2) * D("100"))
    net_edge = med_ret - round_trip_pct

    # Conservative gate: only block entries when historical analogs clearly show negative edge
    allow_entry = not (
        med_ret < -0.15
        or (win_rate < 40.0 and med_ret < round_trip_pct)
    )

    wr_d = D(f"{win_rate:.1f}")
    med_d = D(f"{med_ret:.2f}")
    edge_d = D(f"{net_edge:.2f}")
    sign = "+" if med_d >= 0 else ""
    summary = f"Analog {wr_d}% win, med {sign}{med_d}% (n={matches})"

    return AnalogAssessment(
        active=True,
        allow_entry=allow_entry,
        matches=matches,
        win_rate_pct=wr_d,
        median_return_pct=med_d,
        net_edge_pct=edge_d,
        summary=summary,
    )
