"""Swing and momentum strategy detectors with strict 1-3 day recency gating."""

from dataclasses import dataclass
from typing import Any, Dict, Optional
import pandas as pd

from app.engine.smc_fib import compute_smc_fib_hpz


@dataclass
class CandidateSignal:
    """Raw strategy match prior to 7-gate anti-trap filtering."""

    symbol: str
    strategy_code: str
    strategy_label: str
    trigger_idx: int
    signal_age_days: int
    pivot: float
    swing_low: float
    tightness_score: float
    rs_40d_high: bool
    trigger_date: str
    latest_date: str
    notes: str


def _detect_vcp_breakout(df: pd.DataFrame, idx: int) -> Optional[Dict[str, Any]]:
    """
    Strategy 1: VCP / Consolidation Box Breakout.
    Tight range for 10-35 sessions with contracting volatility (BBW in lower 40%
    of 6-month range or declining ATR), followed by decisive breakout on `idx`.
    """
    if idx < 40:
        return None

    for box_len in (15, 20, 28):
        start = idx - box_len
        if start < 5:
            continue
        box = df.iloc[start:idx]
        box_high = float(box["high"].max())
        box_low = float(box["low"].min())
        if box_low <= 0 or box_high <= 0:
            continue

        box_range_pct = (box_high - box_low) / box_low * 100.0
        if box_range_pct > 24.0 or box_range_pct < 1.2:
            continue

        # Ensure the box itself didn't already contain a high-volume breakout in its final bars
        if float(box.tail(3)["vol_ratio"].max()) >= 1.85:
            continue

        bb_pct = float(df.loc[idx - 1, "bb_width_pct_6m"])
        atr_early = float(df.iloc[start : start + box_len // 2]["atr_14"].mean())
        atr_late = float(df.iloc[idx - box_len // 2 : idx]["atr_14"].mean())
        volatility_contracting = (bb_pct <= 40.0) or (bb_pct <= 52.0 and atr_late <= atr_early * 0.90)
        if not volatility_contracting:
            continue

        prev_close = float(df.loc[idx - 1, "close"])
        if prev_close > box_high * 1.001:
            continue

        cur_close = float(df.loc[idx, "close"])
        cur_high = float(df.loc[idx, "high"])
        cur_vol_ratio = float(df.loc[idx, "vol_ratio"])

        # Require constructive primary trend (above 50 EMA and 200 EMA) so Stage-4 bounces are excluded
        if cur_close <= float(df.loc[idx, "ema_50"]) or cur_close <= float(df.loc[idx, "ema_200"]):
            continue

        # Decisive close breakout OR high-volume intraday breakout poke (catches upper-wick traps)
        broke_close = cur_close > box_high * 1.005
        intraday_poke = (cur_high > box_high * 1.010) and (cur_vol_ratio >= 1.25) and (cur_close >= box_low)

        if broke_close or intraday_poke:
            tightness = 14.0 if bb_pct <= 25.0 else (12.5 if bb_pct <= 40.0 else 10.5)
            swing_low = float(df.iloc[max(start, idx - 8) : idx + 1]["low"].min())
            return {
                "strategy_code": "VCP_BREAKOUT",
                "strategy_label": "VCP Breakout",
                "pivot": float(box_high),
                "swing_low": swing_low,
                "tightness_score": tightness,
                "notes": f"{box_len}-day VCP box contraction (BBW {bb_pct:.0f}th pct) breaking ₹{box_high:.2f}",
            }

    return None


def _detect_ema_pullback(df: pd.DataFrame, idx: int) -> Optional[Dict[str, Any]]:
    """
    Strategy 2: Stage-2 Momentum Pullback (10/20 EMA Bounce).
    Established uptrend: Close > 50 EMA > 150 EMA > 200 EMA and rising 200 EMA,
    controlled 3-8 day pullback to 10/20 EMA on lighter volume, then bullish reversal.
    """
    if idx < 45:
        return None

    row = df.loc[idx]
    prev = df.loc[idx - 1]
    close = float(row["close"])
    open_p = float(row["open"])
    ema10 = float(row["ema_10"])
    ema20 = float(row["ema_20"])
    ema50 = float(row["ema_50"])
    ema150 = float(row["ema_150"])
    ema200 = float(row["ema_200"])
    ema200_20d_ago = float(df.loc[idx - 20, "ema_200"])

    stage2 = (close > ema50 > ema150 > ema200) and (ema200 > ema200_20d_ago * 1.0005)
    if not stage2:
        return None

    # Controlled 3-8 day pullback toward rising 10/20 EMA
    pullback_win = df.iloc[idx - 7 : idx]
    pullback_low = float(pullback_win["low"].min())
    near_ema = pullback_low <= max(ema10, ema20) * 1.012 and pullback_low >= ema50 * 0.96
    if not near_ema:
        return None

    # Ensure prior 3 bars actually dipped (at least 2 red/lower closes or below 10 EMA)
    recent_3 = df.iloc[idx - 3 : idx]
    if float(recent_3["close"].min()) > float(recent_3["ema_10"].max()) * 1.008:
        return None

    pullback_vol_avg = float(pullback_win.tail(4)["volume"].mean())
    vol_20dma = float(row["vol_20dma"])
    if pullback_vol_avg > vol_20dma * 1.05:
        return None

    # Bullish reversal candle reclaiming above 10/20 EMA and prior day's high
    pivot = float(prev["high"])
    bullish_reversal = (
        close > open_p * 1.004
        and close > ema20
        and float(row["vol_ratio"]) >= 1.15
        and (close > pivot * 1.002 or (float(row["high"]) > pivot * 1.01 and float(row["vol_ratio"]) >= 1.3))
    )
    if not bullish_reversal:
        return None

    # Guard that previous bar wasn't already the reversal breakout
    if float(prev["close"]) > float(df.loc[idx - 2, "high"]) * 1.01 and float(prev["vol_ratio"]) >= 1.5:
        return None

    tightness = 13.5 if pullback_low >= ema20 * 0.98 else 11.5
    swing_low = min(pullback_low, float(row["low"]))
    return {
        "strategy_code": "EMA_PULLBACK",
        "strategy_label": "EMA Pullback",
        "pivot": pivot,
        "swing_low": swing_low,
        "tightness_score": tightness,
        "notes": f"Stage-2 pullback to 20 EMA (₹{ema20:.2f}) with bullish reversal over ₹{pivot:.2f}",
    }


def _detect_rs_momentum(df: pd.DataFrame, idx: int) -> Optional[Dict[str, Any]]:
    """
    Strategy 3: Relative Strength (RS) & 52-Week High Momentum.
    Within 15% of 52W high, outperforming Nifty 50 over 20d & 60d,
    RS ratio at or breaking 40-day high, breaking short-term pivot.
    """
    if idx < 65:
        return None

    row = df.loc[idx]
    pct_52w = float(row["pct_from_52w_high"])
    rs_20 = float(row["rs_vs_nifty_20d"])
    rs_60 = float(row["rs_vs_nifty_60d"])
    rs_ratio = float(row["rs_ratio"])
    rs_40d_high = float(row["rs_ratio_40d_high"])

    if pct_52w > 15.0 or rs_20 <= 0.0 or rs_60 <= 0.0:
        return None
    if rs_ratio < rs_40d_high * 0.992:
        return None

    box = df.iloc[idx - 10 : idx]
    pivot = float(box["high"].max())
    prev_close = float(df.loc[idx - 1, "close"])
    cur_close = float(row["close"])
    cur_high = float(row["high"])
    cur_vol_ratio = float(row["vol_ratio"])

    if prev_close > pivot * 1.001:
        return None

    broke_close = cur_close > pivot * 1.005
    intraday_poke = (cur_high > pivot * 1.010) and (cur_vol_ratio >= 1.25)
    if not (broke_close or intraday_poke):
        return None

    swing_low = float(df.iloc[idx - 6 : idx + 1]["low"].min())
    tightness = 13.5 if pct_52w <= 5.0 else 11.5
    return {
        "strategy_code": "RS_MOMENTUM",
        "strategy_label": "RS Momentum",
        "pivot": pivot,
        "swing_low": swing_low,
        "tightness_score": tightness,
        "notes": f"Within {pct_52w:.1f}% of 52W high; RS 40D high breaking ₹{pivot:.2f}",
    }


def _detect_smc_fib_hpz(df: pd.DataFrame, idx: int) -> Optional[Dict[str, Any]]:
    """
    Strategy 4: SMC + Fibonacci High-Probability Trade Zone (HPZ) Reaction.
    Detects setups reacting cleanly from an Order Block / Liquidity Pool overlapping
    with a Gaussian Fibonacci retracement/extension zone (0.382 / 0.500 / 0.618 / 1.272).
    """
    row = df.loc[idx]
    close = float(row["close"])
    open_p = float(row["open"])
    ema50 = float(row["ema_50"])
    ema200 = float(row["ema_200"])
    close_pos = float(row["close_pos"])
    vol_ratio = float(row["vol_ratio"])

    if not (close > ema50 and ema50 >= ema200 * 0.98):
        return None
    if not (close > open_p and close_pos >= 0.60 and vol_ratio >= 1.5):
        return None

    hpz = compute_smc_fib_hpz(df, idx, ref_price=close)
    if not hpz.get("hpz_active") or float(hpz.get("hpz_score", 0.0)) < 60.0:
        return None

    pivot = float(df.iloc[max(0, idx - 5) : idx]["high"].max())
    swing_low = float(hpz.get("ob_low") or df.iloc[max(0, idx - 6) : idx + 1]["low"].min())
    return {
        "strategy_code": "SMC_FIB_HPZ",
        "strategy_label": "SMC + Fib HPZ",
        "pivot": min(pivot, close),
        "swing_low": swing_low,
        "tightness_score": 13.5 if hpz["hpz_score"] >= 72.0 else 11.5,
        "notes": hpz["summary"],
    }


def detect_recent_setup(
    symbol: str,
    df: pd.DataFrame,
    max_signal_age: int = 3,
) -> Optional[CandidateSignal]:
    """
    Evaluate a stock's enriched DataFrame for a qualifying swing setup triggered
    within the last `max_signal_age` sessions (T0..T+3).
    """
    if len(df) < 65:
        return None

    df = df.reset_index(drop=True)
    latest_idx = len(df) - 1
    latest_date = str(df.loc[latest_idx, "date"])

    # Scan from freshest (T0) up to max_signal_age (T+3)
    for age in range(0, max_signal_age + 1):
        idx = latest_idx - age
        if idx < 40:
            continue

        match = (
            _detect_vcp_breakout(df, idx)
            or _detect_ema_pullback(df, idx)
            or _detect_rs_momentum(df, idx)
            or _detect_smc_fib_hpz(df, idx)
        )
        if match:
            row = df.loc[idx]
            rs_40d_high = bool(float(row["rs_ratio"]) >= float(row["rs_ratio_40d_high"]) * 0.995)
            return CandidateSignal(
                symbol=symbol,
                strategy_code=match["strategy_code"],
                strategy_label=match["strategy_label"],
                trigger_idx=idx,
                signal_age_days=age,
                pivot=float(match["pivot"]),
                swing_low=float(match["swing_low"]),
                tightness_score=float(match["tightness_score"]),
                rs_40d_high=rs_40d_high,
                trigger_date=str(row["date"]),
                latest_date=latest_date,
                notes=match["notes"],
            )

    return None
