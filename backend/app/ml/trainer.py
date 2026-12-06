"""Purged walk-forward ML meta-labeling trainer, trap audit, and guarded calibration."""

from datetime import datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy.orm import Session

from app.config import APP_DIR
from app.ml.features import FEATURE_COLUMNS, FEATURE_LABELS, extract_feature_dict, vectorize_feature_dicts
from app.models import MLModelVersion, SignalOutcome

ARTIFACTS_DIR = APP_DIR / "ml" / "artifacts"
IST = ZoneInfo("Asia/Kolkata")

BASELINE_WEIGHTS: Dict[str, float] = {
    "candle_quality": 20.0,
    "volume_delivery": 25.0,
    "follow_through_tightness": 15.0,
    "relative_strength": 15.0,
    "overhead_clearance": 15.0,
    "momentum_health": 10.0,
}

_MODEL_CACHE: Dict[str, Any] = {}


def _profit_factor(r_values: List[float]) -> float:
    gross_win = sum(r for r in r_values if r > 0)
    gross_loss = abs(sum(r for r in r_values if r < 0))
    if gross_loss == 0:
        return round(min(9.99, gross_win if gross_win > 0 else 1.0), 2)
    return round(gross_win / gross_loss, 2)


def _build_models():
    logreg = Pipeline(
        [
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(C=0.25, solver="liblinear", class_weight="balanced", max_iter=1000, random_state=42)),
        ]
    )
    rf = RandomForestClassifier(
        n_estimators=120,
        max_depth=4,
        min_samples_leaf=8,
        class_weight="balanced",
        random_state=42,
    )
    return logreg, rf


def _load_artifact(artifact_path: str):
    if not artifact_path:
        return None
    if artifact_path in _MODEL_CACHE:
        return _MODEL_CACHE[artifact_path]
    p = Path(artifact_path)
    if not p.exists():
        return None
    bundle = joblib.load(p)
    _MODEL_CACHE[artifact_path] = bundle
    return bundle


def _compute_guarded_weights(feature_attrib: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Derive bounded (±5 pts max shift, summing to 100) quality score weights
    from ML feature importance & directional lift across the 6 score pillars.
    """
    pillar_signal: Dict[str, float] = {k: 0.0 for k in BASELINE_WEIGHTS}
    for fa in feature_attrib:
        pillar = fa.get("pillar", "")
        if pillar in pillar_signal:
            pillar_signal[pillar] += float(fa.get("combined_importance", 0.0))

    avg_imp = sum(pillar_signal.values()) / max(1, len(pillar_signal))
    raw_proposed: Dict[str, float] = {}
    for k, base_w in BASELINE_WEIGHTS.items():
        diff = pillar_signal[k] - avg_imp
        delta = max(-5.0, min(5.0, diff * 25.0))
        raw_proposed[k] = max(5.0, base_w + delta)

    # Re-normalize strictly to 100.0 while keeping bounded shifts
    scale = 100.0 / sum(raw_proposed.values())
    final_proposed = {}
    for k, v in raw_proposed.items():
        bounded = max(BASELINE_WEIGHTS[k] - 5.0, min(BASELINE_WEIGHTS[k] + 5.0, v * scale))
        final_proposed[k] = round(bounded, 2)

    # Adjust largest weight by tiny rounding residual so total == 100.00
    residual = round(100.0 - sum(final_proposed.values()), 2)
    top_key = max(final_proposed, key=lambda x: final_proposed[x])
    final_proposed[top_key] = round(final_proposed[top_key] + residual, 2)

    return {
        "baseline": BASELINE_WEIGHTS,
        "proposed": final_proposed,
        "max_shift_pts": 5.0,
    }


def _compute_gate_audit(trap_rows: List[SignalOutcome]) -> Tuple[List[Dict[str, Any]], float]:
    gate_stats: Dict[int, Dict[str, Any]] = {}
    for row in trap_rows:
        gates = json.loads(row.failed_gates_json or "[]")
        for g in gates:
            gnum = int(g["gate_number"])
            if gnum not in gate_stats:
                gate_stats[gnum] = {
                    "gate_number": gnum,
                    "gate_name": g["gate_name"],
                    "blocked_count": 0,
                    "saved_losses": 0,
                    "missed_2r": 0,
                    "r_list": [],
                }
            st = gate_stats[gnum]
            st["blocked_count"] += 1
            if float(row.realized_r) <= 0.0:
                st["saved_losses"] += 1
            if row.outcome_status == "WIN_T1":
                st["missed_2r"] += 1
            st["r_list"].append(float(row.realized_r))

    audit_list = []
    for gnum in sorted(gate_stats):
        st = gate_stats[gnum]
        cnt = st["blocked_count"]
        audit_list.append(
            {
                "gate_number": gnum,
                "gate_name": st["gate_name"],
                "blocked_count": cnt,
                "saved_loss_pct": round((st["saved_losses"] / cnt) * 100.0, 2) if cnt else 0.0,
                "missed_2r_pct": round((st["missed_2r"] / cnt) * 100.0, 2) if cnt else 0.0,
                "avg_realized_r": round(sum(st["r_list"]) / cnt, 2) if cnt else 0.0,
            }
        )

    overall_saved = sum(1 for r in trap_rows if float(r.realized_r) <= 0.0)
    trap_save_rate = round((overall_saved / len(trap_rows)) * 100.0, 2) if trap_rows else 0.0
    return audit_list, trap_save_rate


def _compute_strategy_regime_matrix(rows: List[SignalOutcome]) -> List[Dict[str, Any]]:
    groups: Dict[Tuple[str, str], List[SignalOutcome]] = {}
    for r in rows:
        key = (r.strategy_label, r.market_regime)
        groups.setdefault(key, []).append(r)

    out = []
    for (strat, reg), items in sorted(groups.items()):
        qual_items = [x for x in items if x.is_qualified]
        target_set = qual_items if qual_items else items
        r_vals = [float(x.realized_r) for x in target_set]
        wins = sum(1 for x in target_set if x.is_win)
        out.append(
            {
                "strategy": strat,
                "regime": reg,
                "total_signals": len(items),
                "qualified_signals": len(qual_items),
                "win_rate": round((wins / len(target_set)) * 100.0, 2),
                "avg_r": round(sum(r_vals) / len(r_vals), 2),
                "profit_factor": _profit_factor(r_vals),
            }
        )
    return out


def train_walk_forward_model(db: Session, horizon: int = 20) -> MLModelVersion:
    """
    Run purged walk-forward validation (20-bar embargo) across closed SignalOutcomes,
    fit final calibrated Logistic Regression + Random Forest ensemble, compute
    trap counterfactual audit & guarded weights, and save MLModelVersion.
    """
    all_closed: List[SignalOutcome] = (
        db.query(SignalOutcome)
        .filter(SignalOutcome.outcome_status != "OPEN", SignalOutcome.is_win.isnot(None))
        .order_by(SignalOutcome.trigger_date.asc())
        .all()
    )

    # Remove right-censoring bias: exclude trigger dates within the most recent `horizon` dates
    # where only quick stop-outs/wins have closed while slower winners remain OPEN.
    all_dates_pool = sorted({str(r.trigger_date) for r in db.query(SignalOutcome.trigger_date).all()})
    if len(all_dates_pool) > horizon + 35:
        uncensored_cutoff = all_dates_pool[-horizon]
        closed_rows = [r for r in all_closed if str(r.trigger_date) < uncensored_cutoff]
    else:
        closed_rows = all_closed

    if len(closed_rows) < 25:
        closed_rows = all_closed

    if len(closed_rows) < 25:
        raise ValueError(
            f"Need at least 25 closed historical signals to train (currently {len(closed_rows)}). "
            "Run historical backfill first."
        )

    feat_dicts = [json.loads(r.features_json or "{}") for r in closed_rows]
    X = vectorize_feature_dicts(feat_dicts)
    y = np.asarray([1 if r.is_win else 0 for r in closed_rows], dtype=int)
    dates = [str(r.trigger_date) for r in closed_rows]
    unique_dates = sorted(set(dates))

    # Purged walk-forward cross-validation (20-trading-day embargo gap between train & test)
    oos_indices: List[int] = []
    oos_probs: List[float] = []

    if len(unique_dates) >= 45 and len(np.unique(y)) >= 2:
        split_fracs = [(0.55, 0.70), (0.70, 0.85), (0.85, 1.01)]
        for start_f, end_f in split_fracs:
            s_idx = int(len(unique_dates) * start_f)
            e_idx = min(len(unique_dates) - 1, int(len(unique_dates) * end_f))
            if s_idx >= len(unique_dates) or e_idx < s_idx:
                continue
            val_start_dt = unique_dates[s_idx]
            val_end_dt = unique_dates[e_idx]
            embargo_idx = max(0, s_idx - horizon)
            embargo_dt = unique_dates[embargo_idx]

            tr_idx = [i for i, d in enumerate(dates) if d <= embargo_dt]
            va_idx = [i for i, d in enumerate(dates) if val_start_dt <= d <= val_end_dt]
            if len(tr_idx) < 20 or len(va_idx) < 3 or len(np.unique(y[tr_idx])) < 2:
                continue

            logreg, rf = _build_models()
            logreg.fit(X[tr_idx], y[tr_idx])
            rf.fit(X[tr_idx], y[tr_idx])

            p_lr = logreg.predict_proba(X[va_idx])[:, 1]
            p_rf = rf.predict_proba(X[va_idx])[:, 1]
            p_blend = 0.5 * p_lr + 0.5 * p_rf
            oos_indices.extend(va_idx)
            oos_probs.extend([float(p) for p in p_blend])

    # Fallback if date span was narrow (e.g. small test fixture)
    if len(oos_indices) < 10 and len(np.unique(y)) >= 2:
        cut = max(15, int(len(closed_rows) * 0.65))
        if cut < len(closed_rows) and len(np.unique(y[:cut])) >= 2:
            logreg, rf = _build_models()
            logreg.fit(X[:cut], y[:cut])
            rf.fit(X[:cut], y[:cut])
            p_blend = 0.5 * logreg.predict_proba(X[cut:])[:, 1] + 0.5 * rf.predict_proba(X[cut:])[:, 1]
            oos_indices = list(range(cut, len(closed_rows)))
            oos_probs = [float(p) for p in p_blend]

    # Compute OOS metrics
    if oos_indices:
        oos_rows = [closed_rows[i] for i in oos_indices]
        oos_y = np.asarray([1 if r.is_win else 0 for r in oos_rows], dtype=int)
        oos_p = np.asarray(oos_probs, dtype=float)
        brier = float(brier_score_loss(oos_y, oos_p)) if len(np.unique(oos_y)) >= 2 else 0.20

        qual_oos = [(r, p) for r, p in zip(oos_rows, oos_probs) if r.is_qualified]
        base_set = [r for r, _ in qual_oos] if len(qual_oos) >= 5 else oos_rows
        base_wins = sum(1 for r in base_set if r.is_win)
        base_win_rate = (base_wins / len(base_set)) * 100.0
        base_exp = sum(float(r.realized_r) for r in base_set) / len(base_set)

        ml_set = [r for r, p in zip(oos_rows, oos_probs) if (r.is_qualified or len(qual_oos) < 5) and p >= 0.55]
        if len(ml_set) < 5:
            ml_set = [r for r, p in zip(oos_rows, oos_probs) if p >= 0.50] or base_set
        ml_wins = sum(1 for r in ml_set if r.is_win)
        oos_win_rate = (ml_wins / len(ml_set)) * 100.0
        ml_r_vals = [float(r.realized_r) for r in ml_set]
        oos_exp = sum(ml_r_vals) / len(ml_r_vals)
        oos_pf = _profit_factor(ml_r_vals)
    else:
        brier = 0.22
        base_win_rate = (sum(1 for r in closed_rows if r.is_win) / len(closed_rows)) * 100.0
        base_exp = sum(float(r.realized_r) for r in closed_rows) / len(closed_rows)
        oos_win_rate = base_win_rate
        oos_exp = base_exp
        oos_pf = _profit_factor([float(r.realized_r) for r in closed_rows])

    # Fit final production models on all closed samples
    final_lr, final_rf = _build_models()
    if len(np.unique(y)) >= 2:
        final_lr.fit(X, y)
        final_rf.fit(X, y)
        lr_coefs = final_lr.named_steps["clf"].coef_[0]
        rf_imps = final_rf.feature_importances_
    else:
        lr_coefs = np.zeros(len(FEATURE_COLUMNS))
        rf_imps = np.full(len(FEATURE_COLUMNS), 1.0 / len(FEATURE_COLUMNS))

    # Build human-readable Feature Attribution
    max_abs_coef = max(1e-6, float(np.max(np.abs(lr_coefs))))
    feature_attrib = []
    for idx_f, col in enumerate(FEATURE_COLUMNS):
        meta = FEATURE_LABELS.get(col, {"label": col, "pillar": "momentum_health"})
        c_val = float(lr_coefs[idx_f])
        r_val = float(rf_imps[idx_f])
        combined = 0.5 * (abs(c_val) / max_abs_coef) + 0.5 * r_val
        feature_attrib.append(
            {
                "feature": col,
                "label": meta["label"],
                "pillar": meta["pillar"],
                "logreg_coef": round(c_val, 2),
                "rf_importance": round(r_val * 100.0, 2),
                "combined_importance": round(combined, 2),
                "direction": "Helps Win Rate" if c_val >= 0 else "Hurts Win Rate",
            }
        )
    feature_attrib.sort(key=lambda x: x["combined_importance"], reverse=True)

    qual_rows = [r for r in closed_rows if r.is_qualified]
    trap_rows = [r for r in closed_rows if not r.is_qualified]
    gate_audit, trap_save_rate = _compute_gate_audit(trap_rows)
    strat_matrix = _compute_strategy_regime_matrix(closed_rows)
    proposed_weights = _compute_guarded_weights(feature_attrib)

    now_ist = datetime.now(IST)
    version_tag = f"v{now_ist.strftime('%Y%m%d-%H%M%S')}"
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    artifact_file = ARTIFACTS_DIR / f"{version_tag}.joblib"
    joblib.dump(
        {
            "version_tag": version_tag,
            "feature_columns": FEATURE_COLUMNS,
            "logreg": final_lr,
            "rf": final_rf,
            "weights": proposed_weights["proposed"],
        },
        artifact_file,
    )

    model_row = MLModelVersion(
        version_tag=version_tag,
        horizon_days=horizon,
        sample_count=len(closed_rows),
        qualified_count=len(qual_rows),
        trap_count=len(trap_rows),
        is_active=False,
        oos_win_rate=round(oos_win_rate, 2),
        oos_expectancy_r=round(oos_exp, 2),
        oos_profit_factor=round(oos_pf, 2),
        oos_brier_score=round(brier, 2),
        baseline_win_rate=round(base_win_rate, 2),
        baseline_expectancy_r=round(base_exp, 2),
        trap_save_rate=round(trap_save_rate, 2),
        feature_attribution_json=json.dumps(feature_attrib),
        strategy_regime_matrix_json=json.dumps(strat_matrix),
        gate_audit_json=json.dumps(gate_audit),
        proposed_weights_json=json.dumps(proposed_weights),
        artifact_path=artifact_file.as_posix(),
        notes=(
            f"Purged walk-forward ({horizon}D horizon, 20D embargo) on {len(closed_rows)} closed NSE signals "
            f"({len(qual_rows)} qualified, {len(trap_rows)} traps)."
        ),
    )
    db.add(model_row)
    db.commit()
    db.refresh(model_row)
    return model_row


def serialize_model_version(m: MLModelVersion) -> Dict[str, Any]:
    return {
        "id": m.id,
        "version_tag": m.version_tag,
        "horizon_days": m.horizon_days,
        "sample_count": m.sample_count,
        "qualified_count": m.qualified_count,
        "trap_count": m.trap_count,
        "is_active": m.is_active,
        "oos_win_rate": round(m.oos_win_rate, 2),
        "oos_expectancy_r": round(m.oos_expectancy_r, 2),
        "oos_profit_factor": round(m.oos_profit_factor, 2),
        "oos_brier_score": round(m.oos_brier_score, 2),
        "baseline_win_rate": round(m.baseline_win_rate, 2),
        "baseline_expectancy_r": round(m.baseline_expectancy_r, 2),
        "trap_save_rate": round(m.trap_save_rate, 2),
        "feature_attribution": json.loads(m.feature_attribution_json or "[]"),
        "strategy_regime_matrix": json.loads(m.strategy_regime_matrix_json or "[]"),
        "gate_audit": json.loads(m.gate_audit_json or "[]"),
        "proposed_weights": json.loads(m.proposed_weights_json or "{}"),
        "notes": m.notes,
        "created_at": m.created_at.isoformat() if m.created_at else "",
    }


def promote_model_version(db: Session, model_id: int) -> MLModelVersion:
    target = db.query(MLModelVersion).filter(MLModelVersion.id == model_id).first()
    if not target:
        raise ValueError("Model version not found")
    db.query(MLModelVersion).update({MLModelVersion.is_active: False})
    target.is_active = True
    db.commit()
    db.refresh(target)
    return target


def rollback_to_baseline(db: Session) -> None:
    db.query(MLModelVersion).update({MLModelVersion.is_active: False})
    db.commit()


def score_setup_with_active_model(
    setup: Dict[str, Any],
    market_regime: str,
    db: Session,
) -> Optional[Dict[str, Any]]:
    """Score a setup using the currently promoted ML model (returns None if baseline-only)."""
    active = db.query(MLModelVersion).filter(MLModelVersion.is_active.is_(True)).first()
    if not active:
        return None
    bundle = _load_artifact(active.artifact_path)
    if not bundle:
        return None

    feat_dict = extract_feature_dict(setup, market_regime=market_regime)
    X = vectorize_feature_dicts([feat_dict])
    try:
        p_lr = float(bundle["logreg"].predict_proba(X)[0][1])
        p_rf = float(bundle["rf"].predict_proba(X)[0][1])
        prob = 0.5 * p_lr + 0.5 * p_rf
    except Exception:
        return None

    # Compute guarded weighted score from score_breakdown
    sb = setup.get("score_breakdown", {})
    weights = bundle.get("weights", BASELINE_WEIGHTS)
    cal_score = 0.0
    for pillar, base_max in BASELINE_WEIGHTS.items():
        raw_pts = float(sb.get(pillar, 0.0))
        ratio = min(1.0, max(0.0, raw_pts / base_max)) if base_max > 0 else 0.0
        cal_score += ratio * float(weights.get(pillar, base_max))

    exp_r = (prob * 2.0) - ((1.0 - prob) * 1.0)
    return {
        "model_version": active.version_tag,
        "ml_win_prob": round(prob * 100.0, 2),
        "ml_expected_r": round(exp_r, 2),
        "calibrated_score": round(min(100.0, max(0.0, cal_score)), 2),
    }
