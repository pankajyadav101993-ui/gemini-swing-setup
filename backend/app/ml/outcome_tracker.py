"""Forward outcome evaluator and zero-lookahead historical signal backfill."""

import json
from typing import Any, Dict, List, Optional
import pandas as pd
from sqlalchemy.orm import Session

from app.engine.data_fetcher import fetch_market_bundle, load_symbol_universe
from app.engine.indicators import compute_ema, enrich_indicators
from app.engine.scanner import config_to_dict, get_or_create_config
from app.engine.strategies import (
    CandidateSignal,
    _detect_ema_pullback,
    _detect_rs_momentum,
    _detect_vcp_breakout,
)
from app.engine.trap_filter import evaluate_anti_trap
from app.ml.features import extract_feature_dict
from app.models import ScanResult, ScanRun, SignalOutcome


def evaluate_forward_outcome(
    df: pd.DataFrame,
    trigger_idx: int,
    entry_ref: float,
    stop_loss: float,
    horizon: int = 20,
) -> Dict[str, Any]:
    """
    Evaluate forward T+1..T+horizon outcome from `entry_ref` using conservative bar ordering:
    stop-loss is checked before Target 1 (+2R) if both fall within the same daily candle.
    """
    n = len(df)
    if entry_ref <= 0 or trigger_idx >= n - 1:
        return {
            "bars_tracked": 0,
            "outcome_status": "OPEN",
            "is_win": None,
            "realized_r": 0.0,
            "return_pct": 0.0,
            "mfe_r": 0.0,
            "mae_r": 0.0,
        }

    risk = max(entry_ref - stop_loss, entry_ref * 0.015)
    t1_level = entry_ref + 2.0 * risk
    be_trigger = entry_ref + 1.0 * risk

    end_idx = min(n - 1, trigger_idx + horizon)
    bars_tracked = end_idx - trigger_idx
    mfe_r = 0.0
    mae_r = 0.0
    active_stop = stop_loss
    breakeven_armed = False

    for j in range(trigger_idx + 1, end_idx + 1):
        bar_h = float(df.loc[j, "high"])
        bar_l = float(df.loc[j, "low"])
        mfe_r = max(mfe_r, (bar_h - entry_ref) / risk)
        mae_r = min(mae_r, (bar_l - entry_ref) / risk)

        if bar_l <= active_stop:
            if breakeven_armed:
                # 50% already booked at +1.0R, remaining 50% exited at breakeven
                ret_pct = 0.5 * (risk / entry_ref) * 100.0
                return {
                    "bars_tracked": j - trigger_idx,
                    "outcome_status": "PARTIAL_1R_BE",
                    "is_win": True,
                    "realized_r": 0.5,
                    "return_pct": round(ret_pct, 2),
                    "mfe_r": round(mfe_r, 2),
                    "mae_r": round(mae_r, 2),
                }
            ret_pct = ((stop_loss - entry_ref) / entry_ref) * 100.0
            return {
                "bars_tracked": j - trigger_idx,
                "outcome_status": "LOSS_SL",
                "is_win": False,
                "realized_r": -1.0,
                "return_pct": round(ret_pct, 2),
                "mfe_r": round(mfe_r, 2),
                "mae_r": round(min(mae_r, -1.0), 2),
            }
        if bar_h >= t1_level:
            eff_r = 1.5 if breakeven_armed else 2.0
            ret_pct = ((t1_level - entry_ref) / entry_ref) * (0.75 if breakeven_armed else 1.0) * 100.0
            return {
                "bars_tracked": j - trigger_idx,
                "outcome_status": "WIN_T1",
                "is_win": True,
                "realized_r": eff_r,
                "return_pct": round(ret_pct, 2),
                "mfe_r": round(max(mfe_r, 2.0), 2),
                "mae_r": round(mae_r, 2),
            }
        # Book 50% at +1.0R and trail remaining 50% SL to breakeven for subsequent bars
        if (not breakeven_armed) and bar_h >= be_trigger:
            breakeven_armed = True
            active_stop = entry_ref

    last_close = float(df.loc[end_idx, "close"])
    raw_r = (last_close - entry_ref) / risk
    realized_r = (0.5 * 1.0 + 0.5 * raw_r) if breakeven_armed else raw_r
    ret_pct = (0.5 * (risk / entry_ref) * 100.0 + 0.5 * ((last_close - entry_ref) / entry_ref) * 100.0) if breakeven_armed else (((last_close - entry_ref) / entry_ref) * 100.0)

    if bars_tracked >= horizon:
        return {
            "bars_tracked": bars_tracked,
            "outcome_status": "TIME_EXIT",
            "is_win": bool(realized_r > 0.0),
            "realized_r": round(realized_r, 2),
            "return_pct": round(ret_pct, 2),
            "mfe_r": round(mfe_r, 2),
            "mae_r": round(mae_r, 2),
        }

    return {
        "bars_tracked": bars_tracked,
        "outcome_status": "OPEN",
        "is_win": None,
        "realized_r": round(realized_r, 2),
        "return_pct": round(ret_pct, 2),
        "mfe_r": round(mfe_r, 2),
        "mae_r": round(mae_r, 2),
    }


def _compute_historical_regimes(
    nifty_df: pd.DataFrame,
    stock_dfs: Dict[str, pd.DataFrame],
) -> Dict[str, str]:
    """Compute historical market regime per trading date without future leakage."""
    n_df = nifty_df.copy().reset_index(drop=True)
    n_df["ema20"] = compute_ema(n_df["close"].astype(float), 20)
    n_df["ema50"] = compute_ema(n_df["close"].astype(float), 50)

    # Aggregate daily Advance / Decline across universe dates
    adv_by_date: Dict[str, int] = {}
    dec_by_date: Dict[str, int] = {}
    for df in stock_dfs.values():
        if len(df) < 2:
            continue
        closes = df["close"].astype(float).values
        dates = df["date"].astype(str).values
        for i in range(1, len(closes)):
            d = dates[i]
            if closes[i] >= closes[i - 1]:
                adv_by_date[d] = adv_by_date.get(d, 0) + 1
            else:
                dec_by_date[d] = dec_by_date.get(d, 0) + 1

    regime_map: Dict[str, str] = {}
    for _, row in n_df.iterrows():
        d = str(row["date"])
        c = float(row["close"])
        e20 = float(row["ema20"])
        e50 = float(row["ema50"])
        adv = adv_by_date.get(d, 0)
        dec = dec_by_date.get(d, 0)
        ad_ratio = (adv / max(1, dec)) if (adv + dec) > 0 else 1.0

        if c > e20 and e20 >= e50 * 0.995 and ad_ratio >= 0.85:
            regime_map[d] = "Bullish"
        elif c < e20 and c < e50 and ad_ratio < 0.70:
            regime_map[d] = "Bearish"
        else:
            regime_map[d] = "Choppy"
    return regime_map


def backfill_historical_signals(db: Session, horizon: int = 20) -> Dict[str, Any]:
    """
    Replay strategies and 7-gate anti-trap filter historically over 1-year OHLCV
    across the active NSE universe with strict zero-lookahead slicing, and label
    forward T+horizon outcomes for ML training and counterfactual trap analysis.
    """
    cfg = config_to_dict(get_or_create_config(db))
    _, stock_dfs, nifty_df, _, _ = fetch_market_bundle(
        universe=cfg["universe"],
        custom_tickers=cfg["custom_tickers"],
    )
    universe_meta = {
        m["symbol"]: m for m in load_symbol_universe(cfg["universe"], cfg["custom_tickers"])
    }
    regime_map = _compute_historical_regimes(nifty_df, stock_dfs)

    existing_keys = {
        (row.symbol, row.trigger_date, row.strategy_code): row
        for row in db.query(SignalOutcome).all()
    }

    inserted = 0
    updated = 0

    for sym, raw_df in stock_dfs.items():
        if raw_df is None or len(raw_df) < 90:
            continue
        enriched = enrich_indicators(raw_df, nifty_df).reset_index(drop=True)
        meta = universe_meta.get(
            sym,
            {"symbol": sym, "name": sym, "sector": "Broad Market", "universe_tier": "Nifty 500", "surveillance": "CLEAN"},
        )
        n = len(enriched)

        # Replay historical T0 triggers from bar 70 up to n - 2
        for idx in range(70, n - 1):
            match = (
                _detect_vcp_breakout(enriched, idx)
                or _detect_ema_pullback(enriched, idx)
                or _detect_rs_momentum(enriched, idx)
            )
            if not match:
                continue

            row = enriched.loc[idx]
            trig_date = str(row["date"])
            regime = regime_map.get(trig_date, "Bullish")
            rs_40d_high = bool(float(row["rs_ratio"]) >= float(row["rs_ratio_40d_high"]) * 0.995)

            cand = CandidateSignal(
                symbol=sym,
                strategy_code=match["strategy_code"],
                strategy_label=match["strategy_label"],
                trigger_idx=idx,
                signal_age_days=0,
                pivot=float(match["pivot"]),
                swing_low=float(match["swing_low"]),
                tightness_score=float(match["tightness_score"]),
                rs_40d_high=rs_40d_high,
                trigger_date=trig_date,
                latest_date=trig_date,
                notes=match["notes"],
            )

            # Strict zero-lookahead slice up to `idx`
            sub_df = enriched.iloc[: idx + 1]
            eval_res = evaluate_anti_trap(
                candidate=cand,
                df=sub_df,
                meta=meta,
                market_regime=regime,
                config=cfg,
            )

            entry_ref = float(eval_res["close"])
            sl = float(eval_res["stop_loss"])
            risk = max(entry_ref - sl, entry_ref * 0.015)
            t1 = round(entry_ref + 2.0 * risk, 2)
            t2 = round(entry_ref + 3.0 * risk, 2)

            outcome = evaluate_forward_outcome(
                enriched,
                trigger_idx=idx,
                entry_ref=entry_ref,
                stop_loss=sl,
                horizon=horizon,
            )

            bb_pct = float(row.get("bb_width_pct_6m", 40.0))
            feat_dict = extract_feature_dict(eval_res, market_regime=regime, bb_width_pct_6m=bb_pct)
            failed_gates = [
                {"gate_number": g["gate_number"], "gate_name": g["gate_name"]}
                for g in eval_res.get("gates", [])
                if g.get("status") == "FAIL"
            ]

            key = (sym, trig_date, cand.strategy_code)
            existing = existing_keys.get(key)
            if existing:
                existing.horizon_days = horizon
                existing.bars_tracked = outcome["bars_tracked"]
                existing.outcome_status = outcome["outcome_status"]
                existing.is_win = outcome["is_win"]
                existing.realized_r = outcome["realized_r"]
                existing.return_pct = outcome["return_pct"]
                existing.mfe_r = outcome["mfe_r"]
                existing.mae_r = outcome["mae_r"]
                existing.features_json = json.dumps(feat_dict)
                existing.failed_gates_json = json.dumps(failed_gates)
                updated += 1
            else:
                obj = SignalOutcome(
                    symbol=sym,
                    trigger_date=trig_date,
                    strategy_code=cand.strategy_code,
                    strategy_label=cand.strategy_label,
                    signal_age_days=0,
                    market_regime=regime,
                    is_qualified=bool(eval_res["is_qualified"]),
                    primary_trap_type=eval_res.get("primary_trap_type"),
                    quality_score=float(eval_res["quality_score"]),
                    entry_ref=round(entry_ref, 2),
                    stop_loss=round(sl, 2),
                    target_1=t1,
                    target_2=t2,
                    horizon_days=horizon,
                    bars_tracked=outcome["bars_tracked"],
                    outcome_status=outcome["outcome_status"],
                    is_win=outcome["is_win"],
                    realized_r=outcome["realized_r"],
                    return_pct=outcome["return_pct"],
                    mfe_r=outcome["mfe_r"],
                    mae_r=outcome["mae_r"],
                    features_json=json.dumps(feat_dict),
                    failed_gates_json=json.dumps(failed_gates),
                    source="backfill",
                )
                db.add(obj)
                existing_keys[key] = obj
                inserted += 1

    db.commit()
    total = db.query(SignalOutcome).count()
    closed = db.query(SignalOutcome).filter(SignalOutcome.outcome_status != "OPEN").count()
    return {
        "inserted": inserted,
        "updated": updated,
        "total_outcomes": total,
        "closed_outcomes": closed,
        "horizon_days": horizon,
    }


def record_live_scan_outcomes(db: Session, scan_run_id: int, horizon: int = 20) -> int:
    """Persist live scan detections as OPEN SignalOutcomes if not already tracked."""
    run = db.query(ScanRun).filter(ScanRun.id == scan_run_id).first()
    if not run:
        return 0
    rows = db.query(ScanResult).filter(ScanResult.scan_run_id == scan_run_id).all()
    added = 0
    for r in rows:
        d = json.loads(r.payload_json)
        trig_date = str(d.get("trigger_date", ""))
        if not trig_date:
            continue
        exists = (
            db.query(SignalOutcome)
            .filter(
                SignalOutcome.symbol == r.symbol,
                SignalOutcome.trigger_date == trig_date,
                SignalOutcome.strategy_code == r.strategy_code,
            )
            .first()
        )
        if exists:
            continue
        entry_ref = float(d["close"])
        sl = float(d["stop_loss"])
        risk = max(entry_ref - sl, entry_ref * 0.015)
        feat_dict = extract_feature_dict(d, market_regime=run.regime)
        failed_gates = [
            {"gate_number": g["gate_number"], "gate_name": g["gate_name"]}
            for g in d.get("gates", [])
            if g.get("status") == "FAIL"
        ]
        db.add(
            SignalOutcome(
                symbol=r.symbol,
                trigger_date=trig_date,
                strategy_code=r.strategy_code,
                strategy_label=r.strategy_label,
                signal_age_days=r.signal_age_days,
                market_regime=run.regime,
                is_qualified=bool(r.is_qualified),
                primary_trap_type=r.primary_trap_type,
                quality_score=float(r.quality_score),
                entry_ref=round(entry_ref, 2),
                stop_loss=round(sl, 2),
                target_1=round(entry_ref + 2.0 * risk, 2),
                target_2=round(entry_ref + 3.0 * risk, 2),
                horizon_days=horizon,
                bars_tracked=0,
                outcome_status="OPEN",
                is_win=None,
                realized_r=0.0,
                return_pct=0.0,
                mfe_r=0.0,
                mae_r=0.0,
                features_json=json.dumps(feat_dict),
                failed_gates_json=json.dumps(failed_gates),
                source="live_scan",
            )
        )
        added += 1
    db.commit()
    return added
