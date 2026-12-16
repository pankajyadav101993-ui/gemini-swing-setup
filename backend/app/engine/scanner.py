"""End-to-end universe scanner orchestrating market regime, setups, and DB persistence."""

import json
from typing import Any, Dict, List, Optional
import pandas as pd
from sqlalchemy.orm import Session

from app.engine.data_fetcher import (
    SECTOR_TO_INDEX,
    TIMEFRAME_CONFIG,
    fetch_market_bundle,
    fetch_symbol_timeframe_df,
    format_ist_timestamp,
    get_sector_rs_map,
    load_symbol_universe,
)
from app.engine.indicators import compute_ema, compute_rsi, enrich_indicators
from app.engine.regime_hmm import fit_markov_regime_garch
from app.engine.strategies import detect_recent_setup
from app.engine.trap_filter import build_execution_review, evaluate_anti_trap
from app.models import ScanResult, ScanRun, ScannerConfig
from app.schemas import round_nested_floats


def compute_market_regime(
    nifty_df: pd.DataFrame,
    vix_df: pd.DataFrame,
    stock_dfs: Dict[str, pd.DataFrame],
) -> Dict[str, Any]:
    """Compute Nifty 50 EMA trend, India VIX, A/D breadth, and overall regime label."""
    nifty_close_s = nifty_df["close"].astype(float)
    ema20 = float(compute_ema(nifty_close_s, 20).iloc[-1])
    ema50 = float(compute_ema(nifty_close_s, 50).iloc[-1])
    nifty_close = float(nifty_close_s.iloc[-1])
    nifty_prev = float(nifty_close_s.iloc[-2]) if len(nifty_close_s) >= 2 else nifty_close
    nifty_change = nifty_close - nifty_prev
    nifty_change_pct = (nifty_change / nifty_prev * 100.0) if nifty_prev > 0 else 0.0

    if vix_df is not None and not vix_df.empty:
        vix_s = vix_df["close"].astype(float)
        india_vix = float(vix_s.iloc[-1])
        vix_prev = float(vix_s.iloc[-2]) if len(vix_s) >= 2 else india_vix
        vix_change_pct = ((india_vix - vix_prev) / vix_prev * 100.0) if vix_prev > 0 else 0.0
    else:
        india_vix = 13.8
        vix_change_pct = 0.0

    advances = 0
    declines = 0
    for df in stock_dfs.values():
        if len(df) >= 2:
            if float(df["close"].iloc[-1]) >= float(df["close"].iloc[-2]):
                advances += 1
            else:
                declines += 1

    ad_ratio = (advances / max(1, declines)) if (advances + declines) > 0 else 1.0

    if nifty_close > ema20 and ema20 >= ema50 * 0.995 and india_vix <= 17.5 and ad_ratio >= 0.85:
        regime = "Bullish"
        notes = (
            f"Nifty 50 above 20 EMA (₹{ema20:,.0f}) & 50 EMA (₹{ema50:,.0f}), "
            f"VIX calm at {india_vix:.2f}, A/D ratio {ad_ratio:.2f}. Standard 1.5x volume rules active."
        )
    elif nifty_close < ema20 and nifty_close < ema50 and (india_vix >= 19.5 or ad_ratio < 0.70):
        regime = "Bearish"
        notes = (
            f"Nifty 50 below 20/50 EMAs with weak breadth ({ad_ratio:.2f}) and VIX {india_vix:.2f}. "
            "Tightened >= 2.0x volume and > 5% RS leadership gate enforced."
        )
    else:
        regime = "Choppy"
        notes = (
            f"Mixed index structure (Nifty vs 20 EMA ₹{ema20:,.0f}, A/D {ad_ratio:.2f}, VIX {india_vix:.2f}). "
            "Breakout volume threshold tightened to >= 2.0x 20-DMA."
        )

    hmm = fit_markov_regime_garch(nifty_df, vix_df)
    hmm_reg = hmm.get("hmm_regime", "Choppy")
    if regime == "Bearish":
        size_mult = 0.0
    elif regime == "Bullish" and hmm_reg == "Bullish":
        size_mult = 1.0
    elif regime == "Bullish":
        size_mult = 0.75
    elif regime == "Choppy" and hmm_reg == "Bullish":
        size_mult = 0.50
    else:
        size_mult = 0.35

    return {
        "regime": regime,
        "hmm_regime": hmm_reg,
        "suggested_size_mult": size_mult,
        "nifty_close": round(nifty_close, 2),
        "nifty_change": round(nifty_change, 2),
        "nifty_change_pct": round(nifty_change_pct, 2),
        "nifty_ema20": round(ema20, 2),
        "nifty_ema50": round(ema50, 2),
        "india_vix": round(india_vix, 2),
        "vix_change_pct": round(vix_change_pct, 2),
        "advances": advances,
        "declines": declines,
        "advance_decline_ratio": round(ad_ratio, 2),
        "regime_notes": f"{notes} Suggested size: {int(size_mult * 100)}% (HMM: {hmm_reg}).",
    }


def config_to_dict(cfg: ScannerConfig) -> Dict[str, Any]:
    return {
        "universe": cfg.universe,
        "custom_tickers": cfg.custom_tickers,
        "min_avg_turnover_cr": cfg.min_avg_turnover_cr,
        "min_price": cfg.min_price,
        "max_signal_age": cfg.max_signal_age,
        "min_volume_mult": cfg.min_volume_mult,
        "min_delivery_pct": cfg.min_delivery_pct,
        "max_upper_wick_pct": cfg.max_upper_wick_pct,
        "rsi_min": cfg.rsi_min,
        "rsi_max": cfg.rsi_max,
        "max_extension_atr": cfg.max_extension_atr,
        "max_extension_pct": cfg.max_extension_pct,
    }


def get_or_create_config(db: Session) -> ScannerConfig:
    cfg = db.query(ScannerConfig).first()
    if not cfg:
        cfg = ScannerConfig()
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def run_full_scan(db: Session) -> Dict[str, Any]:
    """Execute full live NSE universe screening + 7-gate audit and persist to SQLite."""
    cfg_row = get_or_create_config(db)
    cfg = config_to_dict(cfg_row)

    data_mode, stock_dfs, nifty_df, vix_df, events_map = fetch_market_bundle(
        universe=cfg["universe"],
        custom_tickers=cfg["custom_tickers"],
    )

    regime_info = compute_market_regime(nifty_df, vix_df, stock_dfs)
    synced_at_ist = format_ist_timestamp()
    universe_meta = {
        m["symbol"]: m for m in load_symbol_universe(cfg["universe"], cfg["custom_tickers"])
    }
    sector_rs_map = get_sector_rs_map()

    evaluated: List[Dict[str, Any]] = []
    for sym, raw_df in stock_dfs.items():
        if raw_df is None or len(raw_df) < 65:
            continue
        meta = universe_meta.get(
            sym,
            {"symbol": sym, "name": sym, "sector": "Broad Market", "universe_tier": "Nifty 500", "surveillance": "CLEAN"},
        )
        enriched = enrich_indicators(raw_df, nifty_df)
        candidate = detect_recent_setup(sym, enriched, max_signal_age=int(cfg["max_signal_age"]))
        if not candidate:
            continue

        sec_idx = SECTOR_TO_INDEX.get(meta.get("sector", ""))
        result = evaluate_anti_trap(
            candidate=candidate,
            df=enriched,
            meta=meta,
            market_regime=regime_info["regime"],
            config=cfg,
            event_risk=events_map.get(sym),
            sector_rs_info=sector_rs_map.get(sec_idx) if sec_idx else None,
        )
        evaluated.append(round_nested_floats(result))

    qualified_list = [r for r in evaluated if r["is_qualified"]]
    trap_list = [r for r in evaluated if not r["is_qualified"]]

    scan_run = ScanRun(
        data_mode=data_mode,
        synced_at_ist=synced_at_ist,
        universe=cfg["universe"],
        regime=regime_info["regime"],
        nifty_close=regime_info["nifty_close"],
        nifty_change=regime_info["nifty_change"],
        nifty_change_pct=regime_info["nifty_change_pct"],
        nifty_ema20=regime_info["nifty_ema20"],
        nifty_ema50=regime_info["nifty_ema50"],
        india_vix=regime_info["india_vix"],
        vix_change_pct=regime_info["vix_change_pct"],
        advances=regime_info["advances"],
        declines=regime_info["declines"],
        advance_decline_ratio=regime_info["advance_decline_ratio"],
        regime_notes=regime_info["regime_notes"],
        total_scanned=len(stock_dfs),
        qualified_count=len(qualified_list),
        trap_count=len(trap_list),
    )
    db.add(scan_run)
    db.commit()
    db.refresh(scan_run)

    for item in evaluated:
        row = ScanResult(
            scan_run_id=scan_run.id,
            symbol=item["symbol"],
            name=item["name"],
            sector=item["sector"],
            universe_tier=item["universe_tier"],
            strategy_code=item["strategy_code"],
            strategy_label=item["strategy_label"],
            signal_age_days=item["signal_age_days"],
            age_badge=item["age_badge"],
            age_status=item["age_status"],
            confirmation_status=item["confirmation_status"],
            classification=item["classification"],
            quality_score=item["quality_score"],
            is_qualified=item["is_qualified"],
            close=item["close"],
            change_pct=item["change_pct"],
            volume_ratio=item["volume_ratio"],
            delivery_pct=item["delivery_pct"],
            rsi_14=item["rsi_14"],
            rs_vs_nifty_20d=item["rs_vs_nifty_20d"],
            pivot=item["pivot"],
            stop_loss=item["stop_loss"],
            target_1=item["target_1"],
            target_2=item["target_2"],
            primary_trap_type=item.get("primary_trap_type"),
            payload_json=json.dumps(round_nested_floats(item)),
        )
        db.add(row)
    db.commit()

    try:
        from app.ml.outcome_tracker import record_live_scan_outcomes

        record_live_scan_outcomes(db, scan_run.id)
    except Exception:
        pass

    return {
        "scan_run_id": scan_run.id,
        "data_mode": data_mode,
        "synced_at_ist": synced_at_ist,
        "total_scanned": len(stock_dfs),
        "qualified_count": len(qualified_list),
        "trap_count": len(trap_list),
        "regime": regime_info["regime"],
    }


def get_latest_scan_run(db: Session) -> Optional[ScanRun]:
    return db.query(ScanRun).order_by(ScanRun.id.desc()).first()


def _build_chart_payload(
    df: pd.DataFrame,
    timeframe: str,
    label: str,
    max_bars: int,
    is_intraday: bool,
) -> Dict[str, Any]:
    """Compute EMAs/RSI on full bar history and slice to chart payload."""
    work = df.copy()
    if "ema_20" not in work.columns:
        work["ema_20"] = compute_ema(work["close"].astype(float), 20)
    if "ema_50" not in work.columns:
        work["ema_50"] = compute_ema(work["close"].astype(float), 50)
    if "ema_200" not in work.columns:
        work["ema_200"] = compute_ema(work["close"].astype(float), 200)
    if "rsi_14" not in work.columns:
        work["rsi_14"] = compute_rsi(work["close"].astype(float), 14)

    sliced = work.tail(max_bars).reset_index(drop=True)
    candles = []
    ema20 = []
    ema50 = []
    ema200 = []
    rsi_series = []
    volume_series = []

    for _, row in sliced.iterrows():
        t: Any = int(row["time"]) if is_intraday else str(row["date"])
        o = round(float(row["open"]), 2)
        h = round(float(row["high"]), 2)
        l = round(float(row["low"]), 2)
        c = round(float(row["close"]), 2)
        v = round(float(row["volume"]), 2)
        candles.append({"time": t, "open": o, "high": h, "low": l, "close": c})
        ema20.append({"time": t, "value": round(float(row["ema_20"]), 2)})
        ema50.append({"time": t, "value": round(float(row["ema_50"]), 2)})
        ema200.append({"time": t, "value": round(float(row["ema_200"]), 2)})
        rsi_series.append({"time": t, "value": round(float(row["rsi_14"]), 2)})
        volume_series.append(
            {
                "time": t,
                "value": v,
                "color": "#059669" if c >= o else "#DC2626",
            }
        )

    return {
        "timeframe": timeframe,
        "label": label,
        "is_intraday": is_intraday,
        "bar_count": len(candles),
        "candles": candles,
        "ema20": ema20,
        "ema50": ema50,
        "ema200": ema200,
        "rsi": rsi_series,
        "volume": volume_series,
    }


def get_stock_chart_data(symbol: str, timeframe: str = "1d") -> Optional[Dict[str, Any]]:
    """Return multi-timeframe OHLCV + EMAs + RSI chart payload for 5m, 15m, 2h, 4h, or 1d."""
    tf = timeframe.strip().lower()
    if tf not in TIMEFRAME_CONFIG:
        tf = "1d"
    clean_sym = symbol.strip().upper().replace(".NS", "")
    df, cfg = fetch_symbol_timeframe_df(clean_sym, tf)
    if df is None or df.empty:
        return None
    chart = _build_chart_payload(
        df=df,
        timeframe=tf,
        label=cfg["label"],
        max_bars=int(cfg["max_bars"]),
        is_intraday=bool(cfg["intraday"]),
    )
    return round_nested_floats({"symbol": clean_sym, "chart": chart})


def get_stock_analysis_data(db: Session, symbol: str) -> Optional[Dict[str, Any]]:
    """Build 180-day chart OHLCV + EMAs + RSI + 7-gate audit for a symbol."""
    clean_sym = symbol.strip().upper().replace(".NS", "")
    latest_run = get_latest_scan_run(db)

    cfg_row = get_or_create_config(db)
    cfg = config_to_dict(cfg_row)
    data_mode, stock_dfs, nifty_df, _, events_map = fetch_market_bundle(
        universe="Custom Ticker List",
        custom_tickers=clean_sym,
    )
    if clean_sym not in stock_dfs:
        return None

    df = enrich_indicators(stock_dfs[clean_sym], nifty_df).tail(180).reset_index(drop=True)

    # Retrieve persisted evaluation from latest scan, or evaluate on the fly
    setup_payload = None
    if latest_run:
        row = (
            db.query(ScanResult)
            .filter(ScanResult.scan_run_id == latest_run.id, ScanResult.symbol == clean_sym)
            .first()
        )
        if row:
            setup_payload = json.loads(row.payload_json)

    if setup_payload is None:
        universe_meta = {m["symbol"]: m for m in load_symbol_universe("Nifty 500", clean_sym)}
        meta = universe_meta.get(
            clean_sym,
            {"symbol": clean_sym, "name": clean_sym, "sector": "NSE Equity", "universe_tier": "Nifty 500", "surveillance": "CLEAN"},
        )
        full_df = enrich_indicators(stock_dfs[clean_sym], nifty_df)
        cand = detect_recent_setup(clean_sym, full_df, max_signal_age=int(cfg["max_signal_age"]))
        regime_name = latest_run.regime if latest_run else "Bullish"
        if cand:
            setup_payload = evaluate_anti_trap(
                cand, full_df, meta, regime_name, cfg, events_map.get(clean_sym)
            )
        else:
            cur = full_df.iloc[-1]
            prev = full_df.iloc[-2]
            c = float(cur["close"])
            p = float(prev["close"])
            atr = max(float(cur["atr_14"]), c * 0.01)
            pivot = round(float(full_df.iloc[-20:-1]["high"].max()), 2)
            sl = round(c - 1.2 * atr, 2)
            risk = max(c - sl, c * 0.01)
            setup_payload = {
                "symbol": clean_sym,
                "name": meta["name"],
                "sector": meta["sector"],
                "universe_tier": meta["universe_tier"],
                "strategy_code": "MONITORING",
                "strategy_label": "No Fresh Trigger (<=3d)",
                "signal_age_days": 0,
                "age_badge": "Watch",
                "age_status": "Consolidating / Stale",
                "confirmation_status": "No Active Trigger",
                "classification": "Monitoring",
                "quality_score": 0.0,
                "score_breakdown": {
                    "candle_quality": 0.0,
                    "volume_delivery": 0.0,
                    "follow_through_tightness": 0.0,
                    "relative_strength": 0.0,
                    "overhead_clearance": 0.0,
                    "momentum_health": 0.0,
                },
                "close": round(c, 2),
                "prev_close": round(p, 2),
                "change_pct": round(((c - p) / p * 100.0) if p > 0 else 0.0, 2),
                "volume": round(float(cur["volume"]), 2),
                "avg_volume_20d": round(float(cur["vol_20dma"]), 2),
                "volume_ratio": round(float(cur["vol_ratio"]), 2),
                "delivery_pct": round(float(cur["delivery_pct"]), 2),
                "avg_delivery_pct_20d": round(float(cur["deliv_20dma"]), 2),
                "delivery_ratio": round(float(cur["deliv_ratio"]), 2),
                "avg_turnover_cr": round(float(cur["avg_turnover_20d_cr"]), 2),
                "rsi_14": round(float(cur["rsi_14"]), 2),
                "atr_14": round(atr, 2),
                "rs_vs_nifty_20d": round(float(cur["rs_vs_nifty_20d"]), 2),
                "rs_vs_nifty_60d": round(float(cur["rs_vs_nifty_60d"]), 2),
                "rs_rating": 50.0,
                "pct_from_52w_high": round(float(cur["pct_from_52w_high"]), 2),
                "pivot": pivot,
                "entry_zone_low": pivot,
                "entry_zone_high": round(pivot + 0.5 * atr, 2),
                "stop_loss": sl,
                "risk_pct": round((risk / c) * 100.0, 2),
                "target_1": round(c + 2.0 * risk, 2),
                "target_1_pct": round((2.0 * risk / c) * 100.0, 2),
                "target_2": round(c + 3.0 * risk, 2),
                "target_2_pct": round((3.0 * risk / c) * 100.0, 2),
                "rr_ratio": 2.0,
                "extension_atr": 0.0,
                "extension_pct": 0.0,
                "candle_close_pos": round(float(cur["close_pos"]) * 100.0, 2),
                "upper_wick_pct": round(float(cur["upper_wick_pct"]), 2),
                "overhead_resistance": pivot,
                "overhead_clearance_rr": 2.0,
                "event_risk": events_map.get(clean_sym, {"has_risk": False, "event_title": None, "days_away": None, "event_date": None}),
                "is_qualified": False,
                "primary_trap_type": None,
                "rejection_reasons": ["No qualifying breakout or pullback within last 3 trading sessions"],
                "gates": [],
                "trigger_date": str(cur["date"]),
                "latest_date": str(cur["date"]),
                "notes_summary": "Excluded by Recency Gate — monitoring until fresh breakout or pullback occurs.",
            }
    if "execution_review" not in setup_payload:
        setup_payload["execution_review"] = build_execution_review(setup_payload, cfg)

    chart_payload = _build_chart_payload(
        df=df,
        timeframe="1d",
        label="Daily NSE OHLCV",
        max_bars=180,
        is_intraday=False,
    )

    return round_nested_floats(
        {
            "symbol": clean_sym,
            "data_mode": data_mode,
            "setup": setup_payload,
            "chart": chart_payload,
        }
    )
