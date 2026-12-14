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


def _detect_bullish_fvg(df_win: pd.DataFrame) -> Optional[Dict[str, float]]:
    """Detect most recent unmitigated or active Bullish Fair Value Gap (bar[i+1].low > bar[i-1].high)."""
    n = len(df_win)
    if n < 5:
        return None
    cur_close = float(df_win.iloc[-1]["close"])
    for i in range(n - 2, 1, -1):
        prev_high = float(df_win.iloc[i - 1]["high"])
        next_low = float(df_win.iloc[i + 1]["low"])
        if next_low > prev_high * 1.002 and cur_close >= prev_high * 0.99:
            return {"fvg_low": round(prev_high, 2), "fvg_high": round(next_low, 2)}
    return None


def _detect_liquidity_sweep(df_win: pd.DataFrame) -> Optional[float]:
    """Detect recent 3-bar stop-hunt sweep below prior 10-bar low followed by strong close reclaim."""
    n = len(df_win)
    if n < 15:
        return None
    for idx in range(n - 3, n):
        prior_low = float(df_win.iloc[max(0, idx - 10) : idx]["low"].min())
        bar_low = float(df_win.iloc[idx]["low"])
        bar_close = float(df_win.iloc[idx]["close"])
        bar_high = float(df_win.iloc[idx]["high"])
        rng = max(bar_high - bar_low, bar_close * 0.002)
        close_pos = (bar_close - bar_low) / rng
        if bar_low < prior_low * 0.998 and bar_close > prior_low and close_pos >= 0.55:
            return round(bar_low, 2)
    return None


def scan_smc_universe(
    stock_dfs: Dict[str, pd.DataFrame],
    nifty_df: pd.DataFrame,
    universe_meta: Dict[str, Dict[str, Any]],
    min_hpz: float = 55.0,
) -> List[Dict[str, Any]]:
    """Scan all NSE stocks for dedicated Smart Money Concepts trade setups (OB + Fib HPZ, Liquidity Sweep, FVG)."""
    from app.engine.indicators import enrich_indicators

    setups: List[Dict[str, Any]] = []
    for sym, raw_df in stock_dfs.items():
        if raw_df is None or len(raw_df) < 65:
            continue
        meta = universe_meta.get(
            sym,
            {"symbol": sym, "name": sym, "sector": "NSE Equity", "universe_tier": "Nifty 500", "surveillance": "CLEAN"},
        )
        if meta.get("surveillance", "CLEAN") != "CLEAN":
            continue

        df = enrich_indicators(raw_df, nifty_df)
        idx = len(df) - 1
        cur = df.iloc[idx]
        prev = df.iloc[idx - 1]

        close = float(cur["close"])
        prev_close = float(prev["close"])
        open_p = float(cur["open"])
        ema50 = float(cur["ema_50"])
        ema200 = float(cur["ema_200"])
        atr_14 = max(float(cur["atr_14"]), close * 0.008)
        vol_ratio = float(cur["vol_ratio"])
        deliv_pct = float(cur["delivery_pct"])
        avg_turn_cr = float(cur["avg_turnover_20d_cr"])
        rsi_14 = float(cur["rsi_14"])
        close_pos = float(cur["close_pos"])

        # Basic liquidity & Stage-2 / structural health guard
        if close < 50.0 or avg_turn_cr < 10.0 or close < ema50 * 0.97 or ema50 < ema200 * 0.95:
            continue

        hpz = compute_smc_fib_hpz(df, idx, ref_price=close)
        win = df.iloc[max(0, idx - 30) : idx + 1].reset_index(drop=True)
        fvg = _detect_bullish_fvg(win)
        sweep_low = _detect_liquidity_sweep(win)

        has_ob = hpz.get("ob_low") is not None and hpz.get("ob_high") is not None
        hpz_score = float(hpz.get("hpz_score", 0.0))

        # Require meaningful SMC confluence
        if not (hpz_score >= min_hpz or (sweep_low is not None and close > open_p and vol_ratio >= 1.2)):
            continue

        if sweep_low is not None and (close > open_p or close_pos >= 0.55):
            pattern = "Liquidity Sweep + Reclaim"
        elif fvg is not None and has_ob:
            pattern = "FVG + Order Block"
        else:
            pattern = "OB + Fib HPZ"

        # Trade Execution Levels anchored to SMC structure with >= 5% / 1.5x ATR noise cushion
        struct_anchor = sweep_low or hpz.get("ob_low") or (close - 1.5 * atr_14)
        stop_loss = min(float(struct_anchor) * 0.995, close - 1.5 * atr_14, close * 0.95)
        stop_loss = max(1.0, round(stop_loss, 2))
        risk = max(close - stop_loss, close * 0.01)
        risk_pct = (risk / close) * 100.0
        target_1 = round(close + 2.0 * risk, 2)
        target_2 = round(close + 3.0 * risk, 2)
        t1_pct = ((target_1 - close) / close) * 100.0
        t2_pct = ((target_2 - close) / close) * 100.0

        # Composite SMC Conviction Score (0-100)
        smc_score = min(
            100.0,
            round(
                hpz_score * 0.65
                + (12.0 if hpz.get("mss_detected") else 0.0)
                + (10.0 if sweep_low is not None else 0.0)
                + (8.0 if fvg is not None else 0.0)
                + min(10.0, max(0.0, (vol_ratio - 1.0) * 6.0)),
                2,
            ),
        )
        grade = "Prime SMC" if (hpz_score >= 68.0 and vol_ratio >= 1.4 and close >= ema50) else "Developing SMC"

        reasons: List[str] = [hpz["summary"]]
        if hpz.get("mss_detected") and has_ob:
            reasons.append(f"Market Structure Shift (MSS) confirmed above Bullish Order Block ₹{hpz['ob_low']:,.2f}–₹{hpz['ob_high']:,.2f}.")
        if sweep_low is not None:
            reasons.append(f"Liquidity Sweep & Reclaim: Stop-hunt wick to ₹{sweep_low:,.2f} reclaimed on strong close.")
        if fvg is not None:
            reasons.append(f"Bullish Fair Value Gap (FVG) zone active at ₹{fvg['fvg_low']:,.2f}–₹{fvg['fvg_high']:,.2f}.")
        reasons.append(f"Volume {vol_ratio:.2f}x 20-DMA | NSE Delivery {deliv_pct:.1f}% | RSI(14) {rsi_14:.1f}.")

        change_pct = ((close - prev_close) / prev_close * 100.0) if prev_close > 0 else 0.0
        zone_low = hpz.get("ob_low") or (fvg["fvg_low"] if fvg else sweep_low or round(close - atr_14, 2))
        zone_high = hpz.get("ob_high") or (fvg["fvg_high"] if fvg else round(close, 2))

        setups.append(
            {
                "symbol": sym,
                "name": meta["name"],
                "sector": meta["sector"],
                "universe_tier": meta["universe_tier"],
                "strategy_code": "SMC_FIB_HPZ",
                "strategy_label": pattern,
                "smc_pattern": pattern,
                "smc_grade": grade,
                "smc_score": smc_score,
                "quality_score": smc_score,
                "hpz_score": round(hpz_score, 2),
                "hpz": hpz,
                "fvg": fvg,
                "sweep_low": sweep_low,
                "zone_low": round(float(zone_low), 2),
                "zone_high": round(float(zone_high), 2),
                "close": round(close, 2),
                "change_pct": round(change_pct, 2),
                "pivot": round(close, 2),
                "entry_zone_low": round(float(zone_low), 2),
                "entry_zone_high": round(close * 1.015, 2),
                "stop_loss": stop_loss,
                "risk_pct": round(risk_pct, 2),
                "target_1": target_1,
                "target_1_pct": round(t1_pct, 2),
                "target_2": target_2,
                "target_2_pct": round(t2_pct, 2),
                "volume_ratio": round(vol_ratio, 2),
                "delivery_pct": round(deliv_pct, 2),
                "rsi_14": round(rsi_14, 2),
                "rs_vs_nifty_20d": round(float(cur["rs_vs_nifty_20d"]), 2),
                "is_qualified": grade == "Prime SMC",
                "notes_summary": reasons[0],
                "execution_review": {
                    "strategy_name": f"Smart Money Concepts — {pattern}",
                    "strategy_logic": (
                        "Institutional Order Block / Liquidity Pool + Fair Value Gap + Fibonacci Gaussian HPZ "
                        "(0.382 / 0.500 / 0.618 / 1.272) confluence."
                    ),
                    "reasons": reasons,
                    "is_still_valid": True,
                    "validity_status": "VALID_READY" if grade == "Prime SMC" else "VALID_WAIT_PULLBACK",
                    "validity_label": f"{grade} — Ready for Review" if grade == "Prime SMC" else "Developing SMC Zone",
                    "validity_summary": f"CMP ₹{close:,.2f} reacting at {pattern} zone (HPZ {hpz_score:.0f}/100, SL ₹{stop_loss:,.2f}).",
                    "validity_checks": [],
                },
            }
        )

    setups.sort(key=lambda x: (x["smc_grade"] == "Prime SMC", x["smc_score"], x["hpz_score"]), reverse=True)
    return setups
