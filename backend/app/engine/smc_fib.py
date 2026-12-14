"""
Mathematical Integration of Smart Money Concepts (SMC) & Fibonacci Gaussian Zones
for High-Probability Trade Zone (HPZ) Prediction.

Implements:
- Fibonacci retracement (0.382, 0.500, 0.618) and extension (1.272, 1.618) levels
  modeled as volatility-scaled Gaussian probability zones P(F_i).
- Smart Money Concepts (SMC) institutional liquidity mapping P(L) via Bullish
  Order Blocks, Market Structure Shifts (BOS/MSS), and price-volume clusters.
- HPZ intersection score: max_i sqrt(P(F_i at price) * P(L at F_i)).
"""

import math
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd

FIB_RATIOS: Tuple[float, ...] = (0.382, 0.500, 0.618, 1.272, 1.618)


def _find_bullish_order_blocks(df_win: pd.DataFrame) -> List[Dict[str, Any]]:
    """Detect institutional Bullish Order Blocks with displacement & structure break."""
    obs: List[Dict[str, Any]] = []
    n = len(df_win)
    if n < 8:
        return obs

    for i in range(2, n - 2):
        o = float(df_win.iloc[i]["open"])
        c = float(df_win.iloc[i]["close"])
        h = float(df_win.iloc[i]["high"])
        l = float(df_win.iloc[i]["low"])
        rng = max(h - l, c * 0.002)

        # Base / bearish institutional accumulation candle
        is_base_candle = (c <= o) or (abs(c - o) / rng <= 0.45)
        if not is_base_candle:
            continue

        prior_swing_high = float(df_win.iloc[max(0, i - 5) : i]["high"].max())

        # Check next 1..2 bars for strong bullish displacement + MSS/BOS
        for k in (i + 1, i + 2):
            if k >= n:
                break
            ko = float(df_win.iloc[k]["open"])
            kc = float(df_win.iloc[k]["close"])
            kh = float(df_win.iloc[k]["high"])
            kl = float(df_win.iloc[k]["low"])
            krng = max(kh - kl, kc * 0.002)
            k_vol_ratio = float(df_win.iloc[k].get("vol_ratio", 1.0))
            k_deliv = float(df_win.iloc[k].get("delivery_pct", 40.0))

            strong_bull = (kc > ko) and ((kc - ko) / krng >= 0.55)
            mss_break = kc > prior_swing_high
            if strong_bull and mss_break and k_vol_ratio >= 1.30:
                strength = min(1.0, 0.50 + 0.20 * min(2.0, k_vol_ratio - 1.0) + 0.15 * min(1.0, k_deliv / 60.0))
                obs.append(
                    {
                        "ob_low": round(l, 2),
                        "ob_high": round(h, 2),
                        "strength": strength,
                        "vol_ratio": k_vol_ratio,
                    }
                )
                break

    return obs[-3:]


def _liquidity_cluster_density(df_win: pd.DataFrame, price: float, low_bound: float, high_bound: float) -> float:
    """Compute normalized price-volume cluster probability P(L_cluster) in [0, 1]."""
    span = high_bound - low_bound
    if span <= 0 or df_win.empty:
        return 0.0

    num_bins = 20
    step = span / num_bins
    bins = [0.0] * num_bins

    for _, row in df_win.iterrows():
        vol = float(row.get("volume", 0.0))
        if vol <= 0:
            continue
        rl = float(row["low"])
        rh = float(row["high"])
        b0 = max(0, min(num_bins - 1, int((rl - low_bound) / step)))
        b1 = max(b0, min(num_bins - 1, int((rh - low_bound) / step)))
        share = vol / (b1 - b0 + 1)
        for b in range(b0, b1 + 1):
            bins[b] += share

    max_bin = max(bins) if bins else 0.0
    if max_bin <= 0:
        return 0.0

    target_b = max(0, min(num_bins - 1, int((price - low_bound) / step)))
    # Smooth across adjacent bin to capture cluster neighborhood
    neigh = [bins[j] for j in range(max(0, target_b - 1), min(num_bins, target_b + 2))]
    return min(1.0, max(neigh) / max_bin)


def compute_smc_fib_hpz(
    df: pd.DataFrame,
    idx: int,
    ref_price: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Evaluate SMC + Fibonacci Gaussian High-Probability Trade Zone (HPZ) at bar `idx`.
    Uses only bars up to `idx` (zero lookahead).
    """
    start_idx = max(0, idx - 60)
    win = df.iloc[start_idx : idx + 1].reset_index(drop=True)
    if len(win) < 15:
        return {
            "hpz_score": 0.0,
            "hpz_active": False,
            "matched_fib_ratio": None,
            "matched_fib_price": None,
            "fib_prob": 0.0,
            "liquidity_prob": 0.0,
            "ob_low": None,
            "ob_high": None,
            "mss_detected": False,
            "fib_levels": {},
            "summary": "Insufficient bars for SMC + Fibonacci HPZ evaluation.",
        }

    cur_row = win.iloc[-1]
    price = float(ref_price if ref_price is not None else cur_row["close"])
    atr_14 = float(cur_row.get("atr_14", price * 0.02))

    # Active swing structure prior to / including current zone
    swing_high = float(win["high"].max())
    swing_low = float(win["low"].min())
    span = swing_high - swing_low
    if span <= price * 0.01:
        return {
            "hpz_score": 0.0,
            "hpz_active": False,
            "matched_fib_ratio": None,
            "matched_fib_price": None,
            "fib_prob": 0.0,
            "liquidity_prob": 0.0,
            "ob_low": None,
            "ob_high": None,
            "mss_detected": False,
            "fib_levels": {},
            "summary": "Range too narrow for Fibonacci HPZ projection.",
        }

    # Fibonacci retracement (0.382, 0.500, 0.618) & extension (1.272, 1.618) levels
    fib_levels: Dict[str, float] = {}
    for r in FIB_RATIOS:
        if r < 1.0:
            lvl = swing_high - r * span
        else:
            lvl = swing_high + (r - 1.0) * span
        fib_levels[f"{r:.3f}"] = round(lvl, 2)

    # Volatility-scaled Gaussian spread sigma
    sigma = max(atr_14, span * 0.035, price * 0.01)

    obs = _find_bullish_order_blocks(win)
    mss_detected = len(obs) > 0

    def _liquidity_prob_at(level_price: float) -> Tuple[float, Optional[Dict[str, Any]]]:
        cluster_p = _liquidity_cluster_density(win, level_price, swing_low, swing_high)
        best_ob: Optional[Dict[str, Any]] = None
        ob_p = 0.0
        for ob in obs:
            if ob["ob_low"] <= level_price <= ob["ob_high"]:
                p_here = ob["strength"]
            else:
                dist = min(abs(level_price - ob["ob_low"]), abs(level_price - ob["ob_high"]))
                p_here = ob["strength"] * math.exp(-0.5 * (dist / sigma) ** 2)
            if p_here > ob_p:
                ob_p = p_here
                best_ob = ob
        combined_liq = min(1.0, max(ob_p, 0.65 * cluster_p + 0.35 * ob_p))
        return combined_liq, best_ob

    best_hpz = 0.0
    best_ratio: Optional[str] = None
    best_fib_price: Optional[float] = None
    best_fib_p = 0.0
    best_liq_p = 0.0
    best_ob_match: Optional[Dict[str, Any]] = None

    for ratio_str, fib_px in fib_levels.items():
        fib_p = math.exp(-0.5 * ((price - fib_px) / sigma) ** 2)
        liq_p, ob_match = _liquidity_prob_at(fib_px)
        hpz_val = math.sqrt(max(0.0, fib_p * liq_p))
        if hpz_val > best_hpz:
            best_hpz = hpz_val
            best_ratio = ratio_str
            best_fib_price = fib_px
            best_fib_p = fib_p
            best_liq_p = liq_p
            best_ob_match = ob_match

    hpz_score = round(min(100.0, max(0.0, best_hpz * 100.0)), 2)
    hpz_active = hpz_score >= 55.0

    ob_low = best_ob_match["ob_low"] if best_ob_match else (obs[-1]["ob_low"] if obs else None)
    ob_high = best_ob_match["ob_high"] if best_ob_match else (obs[-1]["ob_high"] if obs else None)

    if hpz_active and best_ratio and best_fib_price:
        ob_txt = f" + Bullish OB ₹{ob_low:,.2f}–₹{ob_high:,.2f}" if ob_low and ob_high else " + High-Volume Liquidity Pool"
        summary = (
            f"HPZ Confluence ({hpz_score:.0f}/100): Price aligns with Fib {best_ratio} "
            f"(₹{best_fib_price:,.2f}, P={best_fib_p:.2f}){ob_txt} (P(L)={best_liq_p:.2f})."
        )
    else:
        summary = (
            f"No active HPZ overlap (score {hpz_score:.0f}/100; nearest Fib {best_ratio or '-'} "
            f"at ₹{best_fib_price or 0:,.2f})."
        )

    return {
        "hpz_score": hpz_score,
        "hpz_active": hpz_active,
        "matched_fib_ratio": best_ratio,
        "matched_fib_price": best_fib_price,
        "fib_prob": round(best_fib_p, 2),
        "liquidity_prob": round(best_liq_p, 2),
        "ob_low": ob_low,
        "ob_high": ob_high,
        "mss_detected": mss_detected,
        "fib_levels": fib_levels,
        "summary": summary,
    }
