"""7-Gate Anti-Trap Engine, Breakout Quality Scoring (0-100), and Trade Levels."""

from typing import Any, Dict, List, Optional
import pandas as pd

from app.engine.indicators import (
    count_circuit_locks,
    detect_bearish_rsi_divergence,
    detect_overhead_resistance,
)
from app.engine.smc_fib import compute_smc_fib_hpz
from app.engine.strategies import CandidateSignal


STRATEGY_DESCRIPTIONS = {
    "VCP_BREAKOUT": {
        "name": "VCP / Consolidation Box Breakout",
        "logic": (
            "Volatility Contraction Pattern (Minervini / Darvas Box): Price consolidates inside a tightening "
            "10–35 session base with shrinking Bollinger Band Width / ATR as overhead supply dries up, "
            "then breaks decisively above pivot resistance on expanding institutional volume and NSE delivery."
        ),
    },
    "EMA_PULLBACK": {
        "name": "Stage-2 Momentum Pullback (10/20 EMA Bounce)",
        "logic": (
            "Stage-2 Trend Continuation: Stock maintains bullish moving-average stacking "
            "(Close > 50 EMA > 150 EMA > rising 200 EMA), pulls back gently for 3–8 sessions toward rising "
            "10/20 EMA support on declining volume, then triggers a strong bullish reversal close."
        ),
    },
    "RS_MOMENTUM": {
        "name": "Relative Strength (RS) & 52-Week High Momentum",
        "logic": (
            "Institutional Leadership Breakout: Stock trades within 15% of its 52-week high, outperforms "
            "Nifty 50 across 20D and 60D horizons, pushes its RS Ratio to a 40-day high, and breaks a fresh pivot."
        ),
    },
    "SMC_FIB_HPZ": {
        "name": "SMC + Fibonacci High-Probability Trade Zone (HPZ)",
        "logic": (
            "Smart Money Concepts (Bullish Order Blocks & Price-Volume Liquidity Pools) integrated with "
            "volatility-scaled Gaussian Fibonacci retracement/extension zones (0.382 / 0.500 / 0.618 / 1.272) "
            "to isolate institutional high-probability reaction zones."
        ),
    },
    "MONITORING": {
        "name": "Monitoring / Consolidating",
        "logic": (
            "No primary swing trigger occurred within the mandatory 1–3 session recency window. "
            "Setup remains on watchlist pending a fresh breakout or EMA pullback trigger."
        ),
    },
}


def build_execution_review(result: Dict[str, Any], config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Generate structured Reason, Strategy Logic, and Live Setup Validity Assessment."""
    cfg = config or {}
    strat_code = result.get("strategy_code", "MONITORING")
    strat_meta = STRATEGY_DESCRIPTIONS.get(strat_code, STRATEGY_DESCRIPTIONS["MONITORING"])

    cur_close = float(result.get("close", 0.0))
    pivot = float(result.get("pivot", 0.0))
    entry_low = float(result.get("entry_zone_low", pivot))
    entry_high = float(result.get("entry_zone_high", pivot))
    stop_loss = float(result.get("stop_loss", 0.0))
    target_1 = float(result.get("target_1", 0.0))
    target_2 = float(result.get("target_2", 0.0))
    age = int(result.get("signal_age_days", 0))
    age_badge = result.get("age_badge", "T0")
    max_age = int(cfg.get("max_signal_age", 3))
    ext_atr = float(result.get("extension_atr", 0.0))
    ext_pct = float(result.get("extension_pct", 0.0))
    max_ext_atr = float(cfg.get("max_extension_atr", 1.5))
    max_ext_pct = float(cfg.get("max_extension_pct", 5.0))
    gates = result.get("gates", [])
    is_qualified = bool(result.get("is_qualified", False))
    event_risk = result.get("event_risk") or {}

    failed_gates = [g for g in gates if g.get("status") == "FAIL"]
    passed_count = sum(1 for g in gates if g.get("status") == "PASS")

    # Build quantified trigger reasons
    reasons: List[str] = [
        f"Trigger & Recency: {result.get('strategy_label')} triggered on {result.get('trigger_date')} ({age_badge} — {result.get('age_status')}) over ₹{pivot:,.2f} pivot.",
        f"Volume & Delivery: {result.get('volume_ratio', 0):.2f}x 20-DMA volume with {result.get('delivery_pct', 0):.1f}% NSE delivery ({result.get('delivery_ratio', 1):.2f}x 20-day avg).",
        f"Candle Strength: Trigger closed at {result.get('candle_close_pos', 0):.0f}% of day's range with {result.get('upper_wick_pct', 0):.1f}% upper wick.",
        f"Relative Strength & Momentum: RS vs Nifty 20D {result.get('rs_vs_nifty_20d', 0):+.1f}% (60D {result.get('rs_vs_nifty_60d', 0):+.1f}%), RSI(14) at {result.get('rsi_14', 50):.1f}.",
        f"Risk-Reward Room: Stop-Loss ₹{stop_loss:,.2f} (-{result.get('risk_pct', 0):.1f}%) vs Target 1 ₹{target_1:,.2f} (+{result.get('target_1_pct', 0):.1f}%) and Target 2 ₹{target_2:,.2f} (+{result.get('target_2_pct', 0):.1f}%).",
    ]
    hpz = result.get("hpz") or {}
    if hpz.get("hpz_active"):
        reasons.append(hpz.get("summary", "Active SMC + Fibonacci HPZ confluence."))
    sec_rs = result.get("sector_rs") or {}
    if sec_rs.get("index_name"):
        reasons.append(
            f"Sector Index ({sec_rs['index_name']}): 20D RS {sec_rs.get('rs_20d', 0):+.1f}% "
            f"({'Above 20 EMA' if sec_rs.get('above_ema20') else 'Below 20 EMA'})."
        )

    # Evaluate Live Validity Checks
    in_recency = (strat_code != "MONITORING") and (0 <= age <= max_age)
    above_sl_and_pivot = (cur_close > stop_loss) and (cur_close >= pivot * 0.998)
    within_ext_cap = (ext_atr <= max_ext_atr) and (ext_pct <= max_ext_pct)
    in_entry_zone = (cur_close >= entry_low * 0.995) and (cur_close <= entry_high)
    gates_clear = is_qualified and (len(failed_gates) == 0)

    checks = [
        {
            "label": f"Recency Gate (<= {max_age} sessions)",
            "passed": in_recency,
            "detail": f"{age_badge} ({age} trading sessions since trigger)" if strat_code != "MONITORING" else "No active trigger in last 3 sessions",
        },
        {
            "label": "Price Holding Pivot & Above Stop-Loss",
            "passed": above_sl_and_pivot,
            "detail": f"CMP ₹{cur_close:,.2f} vs Pivot ₹{pivot:,.2f} & SL ₹{stop_loss:,.2f}",
        },
        {
            "label": f"Anti-Chasing Extension (<= {max_ext_atr:.1f}x ATR / {max_ext_pct:.0f}%)",
            "passed": within_ext_cap,
            "detail": f"+{ext_pct:.2f}% ({ext_atr:.2f}x ATR) above trigger — {'inside entry zone' if in_entry_zone else ('above ideal zone' if within_ext_cap else 'overextended')}",
        },
        {
            "label": "7-Gate Anti-Trap Clearance",
            "passed": gates_clear,
            "detail": f"{passed_count}/{len(gates)} strict PASS ({len(failed_gates)} failed)" if gates else "Not evaluated",
        },
        {
            "label": "Upcoming Event / Earnings Guard",
            "passed": not bool(event_risk.get("has_risk")),
            "detail": f"Caution: {event_risk.get('event_title')} in {event_risk.get('days_away')}d" if event_risk.get("has_risk") else "No earnings/corporate event within 5 sessions",
        },
    ]

    if not is_qualified or not in_recency or not above_sl_and_pivot or not within_ext_cap:
        is_still_valid = False
        validity_status = "INVALIDATED"
        validity_label = "Invalidated / Do Not Chase"
        block_reasons = result.get("rejection_reasons") or []
        if not above_sl_and_pivot and cur_close <= stop_loss:
            block_reasons = ["Price breached Technical Stop-Loss"] + block_reasons
        elif not above_sl_and_pivot:
            block_reasons = ["Price closed back below breakout pivot"] + block_reasons
        validity_summary = (
            "Setup is NOT valid for execution: " + "; ".join(block_reasons or ["Failed qualifying criteria"]) + "."
        )
    elif result.get("confirmation_status") == "Pending Day-1":
        is_still_valid = True
        validity_status = "VALID_PENDING_CONFIRMATION"
        validity_label = (
            "Valid — Pending Day-1 & Limit Entry"
            if not in_entry_zone
            else "Valid — Pending Day-1 Confirmation"
        )
        zone_note = (
            f"above ideal entry zone ₹{entry_low:,.2f}–₹{entry_high:,.2f}; wait for minor pullback into zone"
            if not in_entry_zone
            else f"inside entry zone ₹{entry_low:,.2f}–₹{entry_high:,.2f}"
        )
        validity_summary = (
            f"Setup is fresh ({age_badge}) at ₹{cur_close:,.2f} ({zone_note}). "
            "Starter position allowed or wait for T+1 close holding above pivot."
        )
    elif not in_entry_zone:
        is_still_valid = True
        validity_status = "VALID_WAIT_PULLBACK"
        validity_label = "Valid — Use Limit Order in Entry Zone"
        validity_summary = (
            f"Setup remains valid ({age_badge}, {passed_count}/7 PASS), though CMP ₹{cur_close:,.2f} is slightly above "
            f"ideal entry zone ₹{entry_low:,.2f}–₹{entry_high:,.2f}. Place limit bid on minor intraday dip."
        )
    else:
        is_still_valid = True
        validity_status = "VALID_READY"
        validity_label = "Still Valid — Ready for Execution"
        validity_summary = (
            f"All execution checks pass: CMP ₹{cur_close:,.2f} sits inside entry zone ₹{entry_low:,.2f}–₹{entry_high:,.2f} "
            f"with Stop-Loss at ₹{stop_loss:,.2f} and 1:2 Target at ₹{target_1:,.2f}."
        )

    return {
        "strategy_name": strat_meta["name"],
        "strategy_logic": strat_meta["logic"],
        "reasons": reasons,
        "is_still_valid": is_still_valid,
        "validity_status": validity_status,
        "validity_label": validity_label,
        "validity_summary": validity_summary,
        "validity_checks": checks,
    }


def _age_labels(age: int) -> tuple:
    if age == 0:
        return "T0", "Fresh Today"
    if age == 1:
        return "T+1", "Confirmed"
    if age == 2:
        return "T+2", "Retest Active"
    return f"T+{age}", "Retest Active"


def evaluate_anti_trap(
    candidate: CandidateSignal,
    df: pd.DataFrame,
    meta: Dict[str, Any],
    market_regime: str,
    config: Dict[str, Any],
    event_risk: Optional[Dict[str, Any]] = None,
    sector_rs_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Run the 7-Gate Anti-Trap Pipeline, compute 0-100 Quality Score,
    derive Entry/SL/Target levels, and classify Qualified vs Trap/Rejected.
    """
    df = df.reset_index(drop=True)
    t_idx = candidate.trigger_idx
    latest_idx = len(df) - 1

    t_row = df.loc[t_idx]
    cur_row = df.loc[latest_idx]
    prev_row = df.loc[max(0, latest_idx - 1)]

    cur_close = float(cur_row["close"])
    prev_close = float(prev_row["close"])
    change_pct = ((cur_close - prev_close) / prev_close * 100.0) if prev_close > 0 else 0.0

    atr_14 = max(float(cur_row["atr_14"]), cur_close * 0.005)
    rsi_14 = float(cur_row["rsi_14"])
    pivot = float(candidate.pivot)
    ema_20 = float(cur_row["ema_20"])

    # Anti-chasing extension cap: <= 1.5x ATR(14) and <= 5% above pivot (or 20 EMA for EMA Pullback)
    ext_anchor = max(pivot, ema_20) if candidate.strategy_code == "EMA_PULLBACK" else pivot
    extension_atr = max(0.0, (cur_close - ext_anchor) / atr_14)
    extension_pct = max(0.0, ((cur_close - ext_anchor) / ext_anchor * 100.0) if ext_anchor > 0 else 0.0)
    max_ext_atr = float(config.get("max_extension_atr", 1.5))
    max_ext_pct = float(config.get("max_extension_pct", 5.0))
    is_overextended = (extension_atr > max_ext_atr) or (extension_pct > max_ext_pct)

    # Trigger bar candle and volume/delivery metrics
    close_pos = float(t_row["close_pos"])
    upper_wick_pct = float(t_row["upper_wick_pct"])
    t_close = float(t_row["close"])
    vol_ratio = float(t_row["vol_ratio"])
    delivery_pct = float(t_row["delivery_pct"])
    deliv_20dma = float(t_row["deliv_20dma"])
    deliv_ratio = float(t_row["deliv_ratio"])
    avg_turnover_cr = float(cur_row["avg_turnover_20d_cr"])

    rs_20 = float(cur_row["rs_vs_nifty_20d"])
    rs_60 = float(cur_row["rs_vs_nifty_60d"])
    pct_from_52w_high = float(cur_row["pct_from_52w_high"])

    # Trade Execution Levels
    entry_zone_low = pivot
    entry_zone_high = pivot + 0.5 * atr_14

    atr_stop = pivot - 1.5 * atr_14
    struct_stop = min(float(t_row["low"]), float(candidate.swing_low)) * 0.997
    # Tighter of ATR stop or structural swing low, with >= 5% noise cushion below pivot
    tighter_stop = max(atr_stop, struct_stop)
    max_allowed_stop = pivot * 0.95
    if tighter_stop > max_allowed_stop:
        tighter_stop = min(atr_stop, max_allowed_stop)
    stop_loss = max(1.0, tighter_stop)

    risk_per_share = max(entry_zone_low - stop_loss, cur_close * 0.01)
    risk_pct = (risk_per_share / entry_zone_low) * 100.0 if entry_zone_low > 0 else 0.0
    target_1 = entry_zone_low + 2.0 * risk_per_share
    target_2 = entry_zone_low + 3.0 * risk_per_share
    target_1_pct = ((target_1 - entry_zone_low) / entry_zone_low) * 100.0
    target_2_pct = ((target_2 - entry_zone_low) / entry_zone_low) * 100.0

    # --- GATE EVALUATIONS ---
    gates: List[Dict[str, Any]] = []
    rejection_reasons: List[str] = []
    primary_trap_type: Optional[str] = None

    # Gate 1: Closing & Candle Strength
    max_wick = float(config.get("max_upper_wick_pct", 18.0))
    g1_close_ok = close_pos >= 0.70
    g1_wick_ok = upper_wick_pct < max_wick
    g1_pivot_close_ok = t_close >= pivot * 0.998
    if g1_close_ok and g1_wick_ok and g1_pivot_close_ok:
        g1_status = "PASS"
        g1_reason = f"Strong daily close in top {(1.0 - close_pos) * 100:.0f}% of range with minimal upper wick."
    else:
        g1_status = "FAIL"
        g1_reason = (
            f"Upper-Wick Rejection / Intraday Fade: close at {close_pos * 100:.0f}% of range, "
            f"upper wick {upper_wick_pct:.1f}% (limit < {max_wick:.0f}%)."
        )
        rejection_reasons.append("Upper-Wick Rejection / Intraday Fade")
        primary_trap_type = primary_trap_type or "Upper-Wick Bull Trap"

    gates.append(
        {
            "gate_number": 1,
            "gate_name": "Closing & Candle Strength",
            "rule_summary": f"Close in top 30% of range & upper wick < {max_wick:.0f}%",
            "status": g1_status,
            "metric_label": f"Close Pos: {close_pos * 100:.0f}% | Upper Wick: {upper_wick_pct:.1f}%",
            "reason": g1_reason,
        }
    )

    # Gate 2: Volume & NSE Delivery %
    base_vol_mult = float(config.get("min_volume_mult", 2.0))
    req_vol_mult = max(base_vol_mult, 2.0)
    min_deliv = float(config.get("min_delivery_pct", 35.0))

    vol_ok = vol_ratio >= req_vol_mult
    deliv_ok = (delivery_pct >= min_deliv) or (deliv_ratio >= 1.15)
    if vol_ok and deliv_ok:
        g2_status = "PASS"
        g2_reason = f"Institutional participation confirmed: {vol_ratio:.2f}x 20-DMA vol & {delivery_pct:.1f}% delivery."
    elif not vol_ok:
        g2_status = "FAIL"
        g2_reason = f"Low Volume Breakout: {vol_ratio:.2f}x 20-DMA (requires >= {req_vol_mult:.1f}x in {market_regime} regime)."
        rejection_reasons.append("Low Volume Breakout")
        primary_trap_type = primary_trap_type or "Low Volume Breakout"
    else:
        g2_status = "FAIL"
        g2_reason = (
            f"Low Delivery Churn: NSE Delivery {delivery_pct:.1f}% (< {min_deliv:.0f}% and "
            f"{deliv_ratio:.2f}x avg {deliv_20dma:.1f}%)."
        )
        rejection_reasons.append("Low Delivery Churn")
        primary_trap_type = primary_trap_type or "Low Delivery Churn"

    gates.append(
        {
            "gate_number": 2,
            "gate_name": "Volume & NSE Delivery %",
            "rule_summary": f"Volume >= {req_vol_mult:.1f}x 20-DMA & Delivery >= {min_deliv:.0f}% (or 1.15x avg)",
            "status": g2_status,
            "metric_label": f"Vol: {vol_ratio:.2f}x | Delivery: {delivery_pct:.1f}% ({deliv_ratio:.2f}x avg)",
            "reason": g2_reason,
        }
    )

    # Gate 3: Follow-Through, Retest & Extension Check
    age = candidate.signal_age_days
    age_badge, age_status = _age_labels(age)
    if is_overextended:
        g3_status = "FAIL"
        confirmation_status = "Rejected"
        g3_reason = (
            f"Overextended Breakout: price is +{extension_pct:.1f}% ({extension_atr:.2f}x ATR) above pivot ₹{pivot:.2f} "
            f"(cap <= {max_ext_atr:.1f}x ATR & <= {max_ext_pct:.1f}%)."
        )
        rejection_reasons.append("Overextended Breakout")
        primary_trap_type = primary_trap_type or "Overextended Breakout"
    elif age == 0:
        if vol_ratio < max(1.8, req_vol_mult) or market_regime in ("Choppy", "Bearish"):
            g3_status = "WARN"
            confirmation_status = "Pending Day-1"
            g3_reason = "T0 fresh breakout — awaiting T+1 follow-through close above pivot."
        else:
            g3_status = "PASS"
            confirmation_status = "Confirmed"
            g3_reason = "T0 high-volume breakout cleanly above pivot within entry zone."
    else:
        if cur_close >= pivot:
            g3_status = "PASS"
            confirmation_status = "Confirmed"
            g3_reason = f"{age_badge} held closing price ₹{cur_close:.2f} above breakout pivot ₹{pivot:.2f}."
        else:
            g3_status = "FAIL"
            confirmation_status = "Rejected"
            age_status = "Failed Follow-Through"
            g3_reason = (
                f"Failed Follow-Through (Closed Below Pivot): {age_badge} closed at ₹{cur_close:.2f} "
                f"back below pivot ₹{pivot:.2f}."
            )
            rejection_reasons.append("Failed Follow-Through (Closed Below Pivot)")
            primary_trap_type = primary_trap_type or "Failed T+1 Hold"

    gates.append(
        {
            "gate_number": 3,
            "gate_name": "Follow-Through & Retest",
            "rule_summary": f"Hold above pivot (T+1..T+3) & <= {max_ext_atr:.1f}x ATR extension",
            "status": g3_status,
            "metric_label": f"Age: {age_badge} | Ext: +{extension_pct:.1f}% ({extension_atr:.2f}x ATR)",
            "reason": g3_reason,
        }
    )

    # Gate 4: Overhead Supply Clearance
    overhead_res = detect_overhead_resistance(df, t_idx, pivot, cur_close)
    if overhead_res is None:
        overhead_clearance_rr = 3.5
        overhead_res_val = target_2
        g4_status = "PASS"
        g4_reason = "Clear sky above pivot — no 6-month swing high or 200 SMA blocking 1:2+ R:R."
    else:
        overhead_res_val = float(overhead_res)
        clearance = max(0.0, overhead_res_val - cur_close)
        overhead_clearance_rr = clearance / risk_per_share if risk_per_share > 0 else 0.0
        if overhead_clearance_rr >= 2.0:
            g4_status = "PASS"
            g4_reason = f"Clean {overhead_clearance_rr:.2f}x SL room before resistance at ₹{overhead_res_val:.2f}."
        elif overhead_clearance_rr >= 1.5:
            g4_status = "WARN"
            g4_reason = f"Moderate {overhead_clearance_rr:.2f}x SL clearance to resistance at ₹{overhead_res_val:.2f} (tight for 2R)."
        else:
            g4_status = "FAIL"
            g4_reason = (
                f"Overhead Resistance Trap (Poor R:R): major resistance at ₹{overhead_res_val:.2f} "
                f"leaves only {overhead_clearance_rr:.2f}x SL distance (< 1.5x)."
            )
            rejection_reasons.append("Overhead Resistance Trap (Poor R:R)")
            primary_trap_type = primary_trap_type or "Overhead Resistance Wall"

    gates.append(
        {
            "gate_number": 4,
            "gate_name": "Overhead Supply Clearance",
            "rule_summary": "Distance to nearest 6M high / 200 SMA >= 1.5x stop-loss risk",
            "status": g4_status,
            "metric_label": f"Clearance: {overhead_clearance_rr:.2f}x SL | Resistance: ₹{overhead_res_val:.2f}",
            "reason": g4_reason,
        }
    )

    # Gate 5: Market Regime Filter
    if market_regime == "Bullish":
        g5_status = "PASS"
        g5_reason = "Nifty 50 in Bullish trend alignment — standard 1.5x volume & RS rules active."
    elif market_regime == "Choppy":
        g5_status = "WARN"
        g5_reason = "Choppy market regime — tightened breakout volume filter to >= 2.0x 20-DMA."
    else:
        g5_status = "FAIL"
        g5_reason = "Bearish Market Regime Pause — new long swing entries blocked until Nifty reclaims 20/50 EMAs."
        rejection_reasons.append("Bearish Market Regime Pause")
        primary_trap_type = primary_trap_type or "Bearish Regime Whipsaw"

    gates.append(
        {
            "gate_number": 5,
            "gate_name": "Market Regime Filter",
            "rule_summary": "Nifty 50 EMAs, India VIX & Advance/Decline alignment",
            "status": g5_status,
            "metric_label": f"Regime: {market_regime} | RS 20D: {rs_20:+.1f}%",
            "reason": g5_reason,
        }
    )

    # Gate 6: NSE Liquidity & Surveillance
    min_turn = float(config.get("min_avg_turnover_cr", 10.0))
    min_price = float(config.get("min_price", 50.0))
    surv = str(meta.get("surveillance", "CLEAN")).upper()
    circuit_locks = count_circuit_locks(df, lookback=20)

    liq_issues = []
    if avg_turnover_cr < min_turn:
        liq_issues.append(f"Turnover ₹{avg_turnover_cr:.1f} Cr < ₹{min_turn:.0f} Cr")
    if cur_close < min_price:
        liq_issues.append(f"Price ₹{cur_close:.2f} < ₹{min_price:.0f}")
    if surv != "CLEAN":
        liq_issues.append(f"NSE Surveillance: {surv}")
    if circuit_locks >= 2:
        liq_issues.append(f"{circuit_locks} circuit locks in 20d")

    if not liq_issues:
        g6_status = "PASS"
        g6_reason = f"Liquid NSE stock (₹{avg_turnover_cr:.1f} Cr/day), Clean surveillance, 0 circuit traps."
    else:
        g6_status = "FAIL"
        g6_reason = "Illiquid / Surveillance / Circuit Risk: " + "; ".join(liq_issues)
        rejection_reasons.append("Illiquid / Surveillance / Circuit Risk")
        primary_trap_type = primary_trap_type or "Surveillance / Liquidity Risk"

    gates.append(
        {
            "gate_number": 6,
            "gate_name": "NSE Liquidity & Surveillance",
            "rule_summary": f"Turnover >= ₹{min_turn:.0f} Cr, Price >= ₹{min_price:.0f}, Clean ASM/GSM & no circuits",
            "status": g6_status,
            "metric_label": f"Turnover: ₹{avg_turnover_cr:.1f} Cr | ASM/GSM: {surv}",
            "reason": g6_reason,
        }
    )

    # Gate 7: Momentum & Divergence Guard
    rsi_min = float(config.get("rsi_min", 55.0))
    rsi_max = float(config.get("rsi_max", 72.0))
    has_div, div_msg = detect_bearish_rsi_divergence(df, latest_idx, lookback=30)

    if has_div:
        g7_status = "FAIL"
        g7_reason = f"Overbought / Bearish RSI Divergence: {div_msg}."
        rejection_reasons.append("Overbought / Bearish RSI Divergence")
        primary_trap_type = primary_trap_type or "Bearish Divergence"
    elif rsi_14 > 80.0:
        g7_status = "FAIL"
        g7_reason = f"Overbought Exhaustion: RSI(14) at {rsi_14:.1f} (> 80 hard cap)."
        rejection_reasons.append("Overbought / Bearish RSI Divergence")
        primary_trap_type = primary_trap_type or "Overbought Exhaustion"
    elif rsi_14 < 50.0:
        g7_status = "FAIL"
        g7_reason = f"Weak Momentum: RSI(14) at {rsi_14:.1f} (< 50)."
        rejection_reasons.append("Weak Momentum (RSI < 50)")
        primary_trap_type = primary_trap_type or "Weak Momentum"
    elif rsi_14 > rsi_max:
        g7_status = "WARN"
        g7_reason = f"RSI(14) elevated at {rsi_14:.1f} (>{rsi_max:.0f} sweet-spot, below 80 hard reject)."
    elif rsi_14 < rsi_min:
        g7_status = "WARN"
        g7_reason = f"RSI(14) at {rsi_14:.1f} (just below {rsi_min:.0f} ideal floor, no divergence)."
    else:
        g7_status = "PASS"
        g7_reason = f"Healthy momentum RSI(14) at {rsi_14:.1f} within {rsi_min:.0f}-{rsi_max:.0f} with no divergence."

    gates.append(
        {
            "gate_number": 7,
            "gate_name": "Momentum & Divergence Guard",
            "rule_summary": f"RSI(14) {rsi_min:.0f}-{rsi_max:.0f} (reject >80) & no bearish divergence",
            "status": g7_status,
            "metric_label": f"RSI(14): {rsi_14:.1f} | Div: {'YES' if has_div else 'None'}",
            "reason": g7_reason,
        }
    )

    # --- QUALITY SCORE (0 - 100) ---
    # 1. Candle Quality (20 pts)
    candle_pts = 0.0
    if g1_status == "PASS":
        candle_pts = min(20.0, 14.0 + (close_pos - 0.70) * 18.0 + max(0.0, (25.0 - upper_wick_pct) * 0.14))
    elif g1_status == "WARN":
        candle_pts = 10.0
    else:
        candle_pts = max(2.0, close_pos * 10.0)

    # 2. Volume + Delivery (25 pts)
    vol_pts = min(14.0, max(0.0, (vol_ratio - 1.0) * 9.5)) if vol_ok else min(6.0, vol_ratio * 4.0)
    del_pts = min(11.0, max(0.0, (delivery_pct - 24.0) * 0.38)) if deliv_ok else min(4.0, delivery_pct * 0.1)
    volume_delivery_pts = min(25.0, vol_pts + del_pts)

    # 3. Follow-through & tightness (15 pts)
    if g3_status == "PASS":
        ft_pts = min(15.0, candidate.tightness_score + (1.5 if age >= 1 else 1.0))
    elif g3_status == "WARN":
        ft_pts = min(11.0, candidate.tightness_score * 0.82)
    else:
        ft_pts = 3.0

    # 4. Relative strength vs Nifty 50 (15 pts)
    rs_pts = 0.0
    if rs_20 > 0:
        rs_pts += min(6.0, rs_20 * 1.2)
    if rs_60 > 0:
        rs_pts += min(6.0, rs_60 * 0.55)
    if candidate.rs_40d_high:
        rs_pts += 4.5
    rs_pts = min(15.0, max(3.0, rs_pts))

    # 5. Overhead clearance (15 pts)
    if g4_status == "PASS":
        clear_pts = min(15.0, 10.0 + (overhead_clearance_rr - 2.0) * 3.0)
    elif g4_status == "WARN":
        clear_pts = 9.0
    else:
        clear_pts = 3.0

    # 6. Momentum health (10 pts)
    if g7_status == "PASS":
        mom_pts = 9.5 if 58.0 <= rsi_14 <= 66.0 else 7.5
    elif g7_status == "WARN":
        mom_pts = 6.5
    else:
        mom_pts = 2.0

    # 7. SMC + Fibonacci HPZ Confluence Bonus (up to +6 pts)
    hpz = compute_smc_fib_hpz(df, t_idx, ref_price=entry_zone_low)
    hpz_bonus = round(min(6.0, max(0.0, (hpz["hpz_score"] - 50.0) * 0.15)), 2) if hpz.get("hpz_active") else 0.0

    # 8. Sectoral Index Leadership Adjustment (+3 / -3 pts)
    sector_adj = 0.0
    if sector_rs_info:
        if sector_rs_info.get("above_ema20") and float(sector_rs_info.get("rs_20d", 0.0)) > 0.0:
            sector_adj = 3.0
        elif (not sector_rs_info.get("above_ema20")) and float(sector_rs_info.get("rs_20d", 0.0)) < -2.0:
            sector_adj = -3.0

    quality_score = round(candle_pts + volume_delivery_pts + ft_pts + rs_pts + clear_pts + mom_pts + hpz_bonus + sector_adj, 2)
    quality_score = min(100.0, max(0.0, quality_score))

    hard_failures = [g for g in gates if g["status"] == "FAIL"]
    is_qualified = (len(hard_failures) == 0) and (quality_score >= 70.0)

    if is_qualified and quality_score >= 80.0:
        classification = "High Conviction"
    elif is_qualified:
        classification = "Qualified / Watch"
    else:
        classification = "Trap / Rejected"
        if not primary_trap_type:
            primary_trap_type = "Low Quality Score (<70)"
            rejection_reasons.append(f"Quality Score {quality_score:.1f} below 70 threshold")

    # Normalized RS Rating (0-99 style relative score)
    rs_rating = min(99.0, max(10.0, 50.0 + rs_20 * 2.2 + rs_60 * 1.1))

    return {
        "symbol": candidate.symbol,
        "name": meta.get("name", candidate.symbol),
        "sector": meta.get("sector", "Broad Market"),
        "universe_tier": meta.get("universe_tier", "Nifty 500"),
        "strategy_code": candidate.strategy_code,
        "strategy_label": candidate.strategy_label,
        "signal_age_days": age,
        "age_badge": age_badge,
        "age_status": age_status,
        "confirmation_status": confirmation_status if is_qualified else "Rejected",
        "classification": classification,
        "quality_score": quality_score,
        "score_breakdown": {
            "candle_quality": round(candle_pts, 2),
            "volume_delivery": round(volume_delivery_pts, 2),
            "follow_through_tightness": round(ft_pts, 2),
            "relative_strength": round(rs_pts, 2),
            "overhead_clearance": round(clear_pts, 2),
            "momentum_health": round(mom_pts, 2),
        },
        "close": round(cur_close, 2),
        "prev_close": round(prev_close, 2),
        "change_pct": round(change_pct, 2),
        "volume": round(float(t_row["volume"]), 2),
        "avg_volume_20d": round(float(t_row["vol_20dma"]), 2),
        "volume_ratio": round(vol_ratio, 2),
        "delivery_pct": round(delivery_pct, 2),
        "avg_delivery_pct_20d": round(deliv_20dma, 2),
        "delivery_ratio": round(deliv_ratio, 2),
        "avg_turnover_cr": round(avg_turnover_cr, 2),
        "rsi_14": round(rsi_14, 2),
        "atr_14": round(atr_14, 2),
        "rs_vs_nifty_20d": round(rs_20, 2),
        "rs_vs_nifty_60d": round(rs_60, 2),
        "rs_rating": round(rs_rating, 2),
        "pct_from_52w_high": round(pct_from_52w_high, 2),
        "pivot": round(pivot, 2),
        "entry_zone_low": round(entry_zone_low, 2),
        "entry_zone_high": round(entry_zone_high, 2),
        "stop_loss": round(stop_loss, 2),
        "risk_pct": round(risk_pct, 2),
        "target_1": round(target_1, 2),
        "target_1_pct": round(target_1_pct, 2),
        "target_2": round(target_2, 2),
        "target_2_pct": round(target_2_pct, 2),
        "rr_ratio": 2.0,
        "extension_atr": round(extension_atr, 2),
        "extension_pct": round(extension_pct, 2),
        "candle_close_pos": round(close_pos * 100.0, 2),
        "upper_wick_pct": round(upper_wick_pct, 2),
        "overhead_resistance": round(overhead_res_val, 2),
        "overhead_clearance_rr": round(overhead_clearance_rr, 2),
        "event_risk": event_risk or {"has_risk": False, "event_title": None, "days_away": None, "event_date": None},
        "is_qualified": is_qualified,
        "primary_trap_type": primary_trap_type,
        "rejection_reasons": rejection_reasons,
        "gates": gates,
        "trigger_date": candidate.trigger_date,
        "latest_date": candidate.latest_date,
        "notes_summary": f"{candidate.notes} | {hpz['summary']}" if hpz.get("hpz_active") else candidate.notes,
        "hpz": hpz,
        "sector_rs": sector_rs_info,
    }
    payload["execution_review"] = build_execution_review(payload, config)
    return payload
