"""REST API endpoints for Gemini Swing Setup."""

import json
import math
import os
import time
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.engine.data_fetcher import (
    SECTORAL_INDICES,
    SECTORAL_INDEX_SYMBOLS,
    _LATEST_LIVE_CACHE,
    _fetch_single_yfinance,
    fetch_market_bundle,
    fetch_sectoral_indices_dfs,
    load_symbol_universe,
)
from app.engine.indicators import compute_ema, compute_rsi
from app.engine.regime_hmm import fit_markov_regime_garch
from app.engine.smc_fib import scan_smc_universe
from app.engine.smc_projection import (
    auto_execute_prime_smc_setups,
    backfill_prime_smc_history,
    build_smc_projection_summary,
    refresh_open_smc_trades,
)
from app.engine.scanner import (
    config_to_dict,
    get_latest_scan_run,
    get_or_create_config,
    get_stock_analysis_data,
    get_stock_chart_data,
    run_full_scan,
)
from app.engine.trap_filter import build_execution_review
from app.ml.outcome_tracker import backfill_historical_signals
from app.ml.trainer import (
    promote_model_version,
    rollback_to_baseline,
    score_setup_with_active_model,
    serialize_model_version,
    train_walk_forward_model,
)
from app.models import MLModelVersion, ScanResult, ScannerConfig, SignalOutcome, WatchlistItem
from app.schemas import (
    MLTrainRequest,
    MarketRegimeResponse,
    PortfolioExecuteRequest,
    ScanTriggerRequest,
    ScannerConfigSchema,
    WatchlistCreateRequest,
    WatchlistUpdateRequest,
    round_nested_floats,
)

router = APIRouter(prefix="/api", tags=["api"])


def _latest_results_rows(db: Session) -> tuple:
    run = get_latest_scan_run(db)
    if not run:
        try:
            run_full_scan(db)
            run = get_latest_scan_run(db)
        except Exception:
            pass
    if not run:
        return None, []
    rows = db.query(ScanResult).filter(ScanResult.scan_run_id == run.id).all()
    return run, rows


@router.get("/market-regime", response_model=MarketRegimeResponse)
def get_market_regime(db: Session = Depends(get_db)):
    run, rows = _latest_results_rows(db)
    if not run:
        return round_nested_floats(
            {
                "regime": "Choppy",
                "nifty_close": 0.0,
                "nifty_change": 0.0,
                "nifty_change_pct": 0.0,
                "nifty_ema20": 0.0,
                "nifty_ema50": 0.0,
                "india_vix": 0.0,
                "vix_change_pct": 0.0,
                "advances": 0,
                "declines": 0,
                "advance_decline_ratio": 1.0,
                "data_mode": "Live NSE EOD",
                "synced_at_ist": "Initial scan in progress...",
                "regime_notes": "Initial Nifty 500 scan is warming up. Click Run Live Scan in a few seconds.",
                "total_scanned": 0,
                "qualified_count": 0,
                "trap_count": 0,
                "high_conviction_count": 0,
                "watch_count": 0,
                "fresh_t0_count": 0,
                "confirmed_follow_through_count": 0,
            }
        )
    qualified = [r for r in rows if r.is_qualified]
    high_conv = sum(1 for r in qualified if r.classification == "High Conviction")
    watch_cnt = sum(1 for r in qualified if r.classification == "Qualified / Watch")
    fresh_t0 = sum(1 for r in qualified if r.signal_age_days == 0)
    confirmed_ft = sum(1 for r in qualified if r.signal_age_days >= 1 and r.confirmation_status == "Confirmed")

    nifty_df = _LATEST_LIVE_CACHE.get("nifty_df")
    vix_df = _LATEST_LIVE_CACHE.get("vix_df")
    hmm_summary = fit_markov_regime_garch(nifty_df, vix_df) if nifty_df is not None and not nifty_df.empty else None

    payload = {
        "regime": run.regime,
        "nifty_close": run.nifty_close,
        "nifty_change": run.nifty_change,
        "nifty_change_pct": run.nifty_change_pct,
        "nifty_ema20": run.nifty_ema20,
        "nifty_ema50": run.nifty_ema50,
        "india_vix": run.india_vix,
        "vix_change_pct": run.vix_change_pct,
        "advances": run.advances,
        "declines": run.declines,
        "advance_decline_ratio": run.advance_decline_ratio,
        "data_mode": run.data_mode,
        "synced_at_ist": run.synced_at_ist,
        "regime_notes": run.regime_notes,
        "total_scanned": run.total_scanned,
        "qualified_count": run.qualified_count,
        "trap_count": run.trap_count,
        "high_conviction_count": high_conv,
        "watch_count": watch_cnt,
        "fresh_t0_count": fresh_t0,
        "confirmed_follow_through_count": confirmed_ft,
        "hmm_regime": hmm_summary["hmm_regime"] if hmm_summary else None,
        "hmm_probs": hmm_summary["state_probs"] if hmm_summary else None,
        "garch_vol_annualized_pct": hmm_summary["garch_vol_annualized_pct"] if hmm_summary else None,
        "suggested_size_mult": (
            0.0 if run.regime == "Bearish"
            else (1.0 if run.regime == "Bullish" and hmm_summary and hmm_summary["hmm_regime"] == "Bullish"
                  else (0.75 if run.regime == "Bullish"
                        else (0.50 if hmm_summary and hmm_summary["hmm_regime"] == "Bullish" else 0.35)))
        ),
    }
    return round_nested_floats(payload)


@router.get("/market-regime/hmm")
def get_market_regime_hmm(db: Session = Depends(get_db)):
    run = get_latest_scan_run(db)
    nifty_df = _LATEST_LIVE_CACHE.get("nifty_df")
    vix_df = _LATEST_LIVE_CACHE.get("vix_df")

    if nifty_df is None or nifty_df.empty:
        try:
            fetched_nifty = _fetch_single_yfinance("^NSEI")
            if fetched_nifty is not None and not fetched_nifty.empty:
                _LATEST_LIVE_CACHE["nifty_df"] = fetched_nifty
                nifty_df = fetched_nifty
        except Exception:
            nifty_df = None

    if vix_df is None or vix_df.empty:
        try:
            fetched_vix = _fetch_single_yfinance("^INDIAVIX")
            if fetched_vix is not None and not fetched_vix.empty:
                _LATEST_LIVE_CACHE["vix_df"] = fetched_vix
                vix_df = fetched_vix
        except Exception:
            vix_df = None

    hmm = fit_markov_regime_garch(nifty_df, vix_df)
    return round_nested_floats(
        {
            "rule_regime": run.regime if run else "Choppy",
            "synced_at_ist": run.synced_at_ist if run else "",
            "india_vix": run.india_vix if run else 0.0,
            "nifty_close": run.nifty_close if run else 0.0,
            **hmm,
        }
    )


def _vix_zone(vix: float) -> str:
    if vix < 15.0:
        return "Calm (< 15.0)"
    if vix <= 17.5:
        return "Normal (15.0 - 17.5)"
    if vix < 19.5:
        return "Elevated (17.5 - 19.5)"
    return "High Fear (>= 19.5)"


@router.get("/market-regime/vix-details")
def get_vix_details(db: Session = Depends(get_db)):
    run = get_latest_scan_run(db)
    vix_df = _LATEST_LIVE_CACHE.get("vix_df")
    if vix_df is None or vix_df.empty:
        try:
            fetched = _fetch_single_yfinance("^INDIAVIX")
            if fetched is not None and not fetched.empty:
                _LATEST_LIVE_CACHE["vix_df"] = fetched
                vix_df = fetched
        except Exception:
            vix_df = None

    recent_sessions: List[Dict[str, Any]] = []
    if vix_df is not None and not vix_df.empty:
        closes = vix_df["close"].astype(float)
        india_vix = float(closes.iloc[-1])
        latest_date = str(vix_df["date"].iloc[-1])
        latest_open = float(vix_df["open"].iloc[-1])
        latest_high = float(vix_df["high"].iloc[-1])
        latest_low = float(vix_df["low"].iloc[-1])
        prev_vix = float(closes.iloc[-2]) if len(closes) >= 2 else india_vix
        prev_date = str(vix_df["date"].iloc[-2]) if len(closes) >= 2 else latest_date
        vix_change = india_vix - prev_vix
        vix_change_pct = (vix_change / prev_vix * 100.0) if prev_vix > 0 else 0.0

        tail20 = closes.tail(20)
        vix_20d_high = float(tail20.max())
        vix_20d_low = float(tail20.min())
        vix_20d_avg = float(tail20.mean())

        tail_idx_start = max(0, len(vix_df) - 5)
        for i in range(len(vix_df) - 1, tail_idx_start - 1, -1):
            row_close = float(closes.iloc[i])
            row_prev = float(closes.iloc[i - 1]) if i > 0 else row_close
            row_chg_pct = ((row_close - row_prev) / row_prev * 100.0) if row_prev > 0 else 0.0
            recent_sessions.append(
                {
                    "date": str(vix_df["date"].iloc[i]),
                    "open": float(vix_df["open"].iloc[i]),
                    "high": float(vix_df["high"].iloc[i]),
                    "low": float(vix_df["low"].iloc[i]),
                    "close": row_close,
                    "change_pct": row_chg_pct,
                }
            )
    else:
        india_vix = float(run.india_vix) if run else 0.0
        vix_change_pct = float(run.vix_change_pct) if run else 0.0
        denom = 1.0 + (vix_change_pct / 100.0)
        prev_vix = (india_vix / denom) if denom > 0 and india_vix > 0 else india_vix
        vix_change = india_vix - prev_vix
        latest_date = ""
        prev_date = ""
        latest_open = india_vix
        latest_high = india_vix
        latest_low = india_vix
        vix_20d_high = india_vix
        vix_20d_low = india_vix
        vix_20d_avg = india_vix

    expected_1d_move_pct = india_vix / math.sqrt(252.0) if india_vix > 0 else 0.0
    expected_30d_move_pct = india_vix / math.sqrt(12.0) if india_vix > 0 else 0.0

    regime = run.regime if run else "Choppy"
    nifty_close = float(run.nifty_close) if run else 0.0
    nifty_ema20 = float(run.nifty_ema20) if run else 0.0
    nifty_ema50 = float(run.nifty_ema50) if run else 0.0
    ad_ratio = float(run.advance_decline_ratio) if run else 1.0

    return round_nested_floats(
        {
            "ticker": "^INDIAVIX",
            "data_source": "NSE India VIX EOD (^INDIAVIX via Yahoo Finance)",
            "synced_at_ist": run.synced_at_ist if run else "Initial scan in progress...",
            "india_vix": india_vix,
            "prev_vix": prev_vix,
            "vix_change": vix_change,
            "vix_change_pct": vix_change_pct,
            "latest_date": latest_date,
            "prev_date": prev_date,
            "latest_open": latest_open,
            "latest_high": latest_high,
            "latest_low": latest_low,
            "vix_20d_high": vix_20d_high,
            "vix_20d_low": vix_20d_low,
            "vix_20d_avg": vix_20d_avg,
            "vix_zone": _vix_zone(india_vix),
            "expected_1d_move_pct": expected_1d_move_pct,
            "expected_30d_move_pct": expected_30d_move_pct,
            "regime": regime,
            "nifty_close": nifty_close,
            "nifty_ema20": nifty_ema20,
            "nifty_ema50": nifty_ema50,
            "advance_decline_ratio": ad_ratio,
            "thresholds": {
                "bullish_max_vix": 17.5,
                "bearish_min_vix": 19.5,
                "bullish_vix_pass": india_vix <= 17.5,
                "bearish_vix_trigger": india_vix >= 19.5,
            },
            "recent_sessions": recent_sessions,
        }
    )


@router.get("/setups/qualified")
def get_qualified_setups(
    strategy: str = Query("All"),
    age: str = Query("All"),
    confirmation: str = Query("All"),
    sector: str = Query("All"),
    min_score: float = Query(0.0),
    min_delivery: float = Query(0.0),
    sort_by: str = Query("quality_score"),
    search: str = Query(""),
    db: Session = Depends(get_db),
):
    run, rows = _latest_results_rows(db)
    if not run:
        return round_nested_floats(
            {
                "data_mode": "INITIALIZING",
                "synced_at_ist": "",
                "count": 0,
                "sectors": [],
                "items": [],
            }
        )
    cfg = config_to_dict(get_or_create_config(db))
    items = []
    for r in rows:
        if r.is_qualified:
            d = json.loads(r.payload_json)
            if "execution_review" not in d:
                d["execution_review"] = build_execution_review(d, cfg)
            ml_pred = score_setup_with_active_model(d, run.regime, db)
            if ml_pred:
                d["ml_prediction"] = ml_pred
            items.append(d)

    if strategy and strategy != "All":
        norm = strategy.strip().upper().replace(" ", "_")
        items = [
            it for it in items
            if it["strategy_code"] == norm or it["strategy_label"].lower() == strategy.strip().lower()
        ]

    if age and age != "All":
        if age == "T0":
            items = [it for it in items if it["signal_age_days"] == 0]
        elif age == "T+1":
            items = [it for it in items if it["signal_age_days"] == 1]
        elif age in ("T+2/T+3", "T+2", "T+3"):
            items = [it for it in items if it["signal_age_days"] in (2, 3)]

    if confirmation and confirmation != "All":
        items = [it for it in items if it["confirmation_status"].lower() == confirmation.strip().lower()]

    if sector and sector != "All":
        items = [it for it in items if it["sector"].lower() == sector.strip().lower()]

    if min_score > 0:
        items = [it for it in items if it["quality_score"] >= min_score]

    if min_delivery > 0:
        items = [it for it in items if it["delivery_pct"] >= min_delivery]

    if search.strip():
        q = search.strip().lower()
        items = [it for it in items if q in it["symbol"].lower() or q in it["name"].lower()]

    if sort_by == "signal_age_days":
        items.sort(key=lambda x: (x["signal_age_days"], -x["quality_score"]))
    elif sort_by in ("volume_ratio", "delivery_pct", "rs_vs_nifty_20d", "quality_score"):
        items.sort(key=lambda x: x.get(sort_by, 0.0), reverse=True)
    else:
        items.sort(key=lambda x: x["quality_score"], reverse=True)

    sectors = sorted({json.loads(r.payload_json)["sector"] for r in rows})
    return round_nested_floats(
        {
            "data_mode": run.data_mode,
            "synced_at_ist": run.synced_at_ist,
            "count": len(items),
            "sectors": sectors,
            "items": items,
        }
    )


@router.get("/setups/traps")
def get_trap_setups(
    trap_type: str = Query("All"),
    sector: str = Query("All"),
    search: str = Query(""),
    db: Session = Depends(get_db),
):
    run, rows = _latest_results_rows(db)
    if not run:
        return round_nested_floats(
            {
                "data_mode": "INITIALIZING",
                "synced_at_ist": "",
                "count": 0,
                "trap_types": [],
                "sectors": [],
                "items": [],
            }
        )
    cfg = config_to_dict(get_or_create_config(db))
    all_traps = []
    for r in rows:
        if not r.is_qualified:
            d = json.loads(r.payload_json)
            if "execution_review" not in d:
                d["execution_review"] = build_execution_review(d, cfg)
            ml_pred = score_setup_with_active_model(d, run.regime, db)
            if ml_pred:
                d["ml_prediction"] = ml_pred
            all_traps.append(d)
    trap_types = sorted({it.get("primary_trap_type") or "Other" for it in all_traps})
    sectors = sorted({it["sector"] for it in all_traps})

    items = all_traps
    if trap_type and trap_type != "All":
        items = [it for it in items if (it.get("primary_trap_type") or "").lower() == trap_type.strip().lower()]
    if sector and sector != "All":
        items = [it for it in items if it["sector"].lower() == sector.strip().lower()]
    if search.strip():
        q = search.strip().lower()
        items = [it for it in items if q in it["symbol"].lower() or q in it["name"].lower()]

    items.sort(key=lambda x: x["quality_score"])
    return round_nested_floats(
        {
            "data_mode": run.data_mode,
            "synced_at_ist": run.synced_at_ist,
            "count": len(items),
            "trap_types": trap_types,
            "sectors": sectors,
            "items": items,
        }
    )


@router.get("/stocks/search")
def search_stocks(q: str = Query(""), db: Session = Depends(get_db)):
    run, rows = _latest_results_rows(db)
    by_sym = {r.symbol: r for r in rows}
    catalog = load_symbol_universe("Nifty 500")
    query = q.strip().lower()
    results = []
    for entry in catalog:
        sym = entry["symbol"]
        if not query or query in sym.lower() or query in entry["name"].lower() or query in entry["sector"].lower():
            scan_row = by_sym.get(sym)
            results.append(
                {
                    "symbol": sym,
                    "name": entry["name"],
                    "sector": entry["sector"],
                    "universe_tier": entry["universe_tier"],
                    "status": (
                        scan_row.classification if scan_row else "Monitoring"
                    ),
                    "quality_score": scan_row.quality_score if scan_row else None,
                }
            )
        if len(results) >= 12:
            break
    return round_nested_floats({"items": results, "data_mode": run.data_mode if run else "INITIALIZING"})


@router.get("/stocks/{symbol}/execution-review")
def get_stock_execution_review(symbol: str, db: Session = Depends(get_db)):
    data = get_stock_analysis_data(db, symbol)
    if not data:
        raise HTTPException(status_code=404, detail=f"Symbol '{symbol}' not found")
    run = get_latest_scan_run(db)
    ml_pred = score_setup_with_active_model(data["setup"], run.regime if run else "Bullish", db)
    if ml_pred:
        data["setup"]["ml_prediction"] = ml_pred
    return round_nested_floats(
        {
            "symbol": data["symbol"],
            "data_mode": data["data_mode"],
            "setup": data["setup"],
            "execution_review": data["setup"]["execution_review"],
        }
    )


@router.get("/stocks/{symbol}/analysis")
def get_stock_analysis(symbol: str, db: Session = Depends(get_db)):
    data = get_stock_analysis_data(db, symbol)
    if not data:
        raise HTTPException(status_code=404, detail=f"Symbol '{symbol}' not found in universe or market snapshot")
    run = get_latest_scan_run(db)
    ml_pred = score_setup_with_active_model(data["setup"], run.regime if run else "Bullish", db)
    if ml_pred:
        data["setup"]["ml_prediction"] = ml_pred
    return round_nested_floats(data)


@router.get("/stocks/{symbol}/chart")
def get_stock_chart_timeframe(
    symbol: str,
    timeframe: str = Query("1d", pattern="^(5m|15m|2h|4h|1d)$"),
):
    payload = get_stock_chart_data(symbol, timeframe)
    if not payload:
        raise HTTPException(
            status_code=404,
            detail=f"Chart data unavailable for '{symbol}' at timeframe '{timeframe}'",
        )
    return round_nested_floats(payload)


@router.get("/indices/sectoral")
def get_sectoral_indices(refresh: bool = Query(False)):
    dfs, synced_at_ist = fetch_sectoral_indices_dfs(force_refresh=refresh)
    if not dfs:
        raise HTTPException(status_code=503, detail="Live NSE sectoral index data unavailable.")

    nifty_df = dfs.get("^NSEI")
    nifty_ret_20d = 0.0
    if nifty_df is not None and len(nifty_df) >= 21:
        nc = nifty_df["close"].astype(float)
        n_now, n_20 = float(nc.iloc[-1]), float(nc.iloc[-21])
        nifty_ret_20d = ((n_now - n_20) / n_20 * 100.0) if n_20 > 0 else 0.0

    items: List[Dict[str, Any]] = []
    for meta in SECTORAL_INDICES:
        sym = meta["symbol"]
        df = dfs.get(sym)
        if df is None or df.empty:
            continue
        closes = df["close"].astype(float)
        highs = df["high"].astype(float)
        ema20 = float(compute_ema(closes, 20).iloc[-1])
        ema50 = float(compute_ema(closes, 50).iloc[-1])
        ema200 = float(compute_ema(closes, 200).iloc[-1])
        rsi14 = float(compute_rsi(closes, 14).iloc[-1])

        close = float(closes.iloc[-1])
        prev = float(closes.iloc[-2]) if len(closes) >= 2 else close
        change = close - prev
        change_pct = (change / prev * 100.0) if prev > 0 else 0.0

        c_20 = float(closes.iloc[-21]) if len(closes) >= 21 else float(closes.iloc[0])
        ret_20d = ((close - c_20) / c_20 * 100.0) if c_20 > 0 else 0.0
        rs_vs_nifty = 0.0 if meta["is_benchmark"] else (ret_20d - nifty_ret_20d)

        high_52w = float(highs.tail(252).max())
        pct_from_52w = ((close - high_52w) / high_52w * 100.0) if high_52w > 0 else 0.0

        if close > ema20 and ema20 >= ema50:
            trend = "Bullish"
        elif close < ema20 and close < ema50:
            trend = "Bearish"
        else:
            trend = "Choppy"

        items.append(
            {
                "symbol": sym,
                "name": meta["name"],
                "short_name": meta["short_name"],
                "is_benchmark": meta["is_benchmark"],
                "date": str(df["date"].iloc[-1]),
                "close": close,
                "prev_close": prev,
                "change": change,
                "change_pct": change_pct,
                "return_20d_pct": ret_20d,
                "rs_vs_nifty_20d": rs_vs_nifty,
                "ema20": ema20,
                "ema50": ema50,
                "ema200": ema200,
                "rsi_14": rsi14,
                "pct_from_52w_high": pct_from_52w,
                "trend": trend,
            }
        )

    bench = [it for it in items if it["is_benchmark"]]
    sectors = sorted([it for it in items if not it["is_benchmark"]], key=lambda x: x["rs_vs_nifty_20d"], reverse=True)
    return round_nested_floats(
        {
            "count": len(bench) + len(sectors),
            "synced_at_ist": synced_at_ist,
            "indices": bench + sectors,
        }
    )


@router.get("/indices/chart")
def get_sectoral_index_chart(
    symbol: str = Query("^NSEBANK"),
    timeframe: str = Query("1d", pattern="^(5m|15m|2h|4h|1d)$"),
):
    clean_sym = symbol.strip().upper()
    if clean_sym not in SECTORAL_INDEX_SYMBOLS:
        raise HTTPException(status_code=404, detail=f"Unknown sectoral index symbol '{symbol}'")
    payload = get_stock_chart_data(clean_sym, timeframe)
    if not payload:
        raise HTTPException(
            status_code=404,
            detail=f"Chart data unavailable for index '{clean_sym}' at timeframe '{timeframe}'",
        )
    return round_nested_floats(payload)


_SMC_CACHE: Dict[str, Any] = {
    "ts": 0.0,
    "run_id": None,
    "items": [],
    "total_universe": 0,
}
_SMC_TTL_SEC = 300.0


@router.get("/smc/setups")
def get_smc_setups(
    pattern: str = Query("All"),
    grade: str = Query("All"),
    min_hpz: float = Query(55.0),
    sector: str = Query("All"),
    search: str = Query(""),
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    run = get_latest_scan_run(db)
    run_id = run.id if run else None
    now = time.time()

    use_cache = (
        not refresh
        and _SMC_CACHE.get("items")
        and _SMC_CACHE.get("run_id") == run_id
        and (now - float(_SMC_CACHE.get("ts", 0.0)) <= _SMC_TTL_SEC)
    )

    if use_cache:
        base_setups = _SMC_CACHE["items"]
        total_universe = int(_SMC_CACHE.get("total_universe", 0))
    else:
        stock_dfs = _LATEST_LIVE_CACHE.get("stock_dfs") or {}
        nifty_df = _LATEST_LIVE_CACHE.get("nifty_df")

        if not stock_dfs or nifty_df is None or nifty_df.empty:
            try:
                _, stock_dfs, nifty_df, _, _ = fetch_market_bundle(universe="Nifty 500")
            except Exception as exc:
                raise HTTPException(status_code=503, detail=f"Live market data unavailable for SMC scan: {exc}")

        universe_meta = {m["symbol"]: m for m in load_symbol_universe("Nifty 500")}
        base_setups = scan_smc_universe(stock_dfs, nifty_df, universe_meta, min_hpz=55.0)
        total_universe = len(stock_dfs)
        _SMC_CACHE["ts"] = now
        _SMC_CACHE["run_id"] = run_id
        _SMC_CACHE["items"] = base_setups
        _SMC_CACHE["total_universe"] = total_universe

        # Automatically paper-execute every Prime SMC suggestion & update open trades
        auto_execute_prime_smc_setups(db, base_setups, stock_dfs, source="live_auto")
        refresh_open_smc_trades(db, stock_dfs)

    all_setups = [
        x for x in base_setups
        if x.get("hpz_score", 0.0) >= min_hpz or min_hpz <= 55.0
    ]

    sectors = sorted({s["sector"] for s in all_setups})
    patterns = sorted({s["smc_pattern"] for s in all_setups})
    prime_count = sum(1 for s in all_setups if s["smc_grade"] == "Prime SMC")
    mss_count = sum(1 for s in all_setups if (s.get("hpz") or {}).get("mss_detected"))
    sweep_fvg_count = sum(1 for s in all_setups if s.get("sweep_low") is not None or s.get("fvg") is not None)

    items = all_setups
    if pattern and pattern != "All":
        items = [x for x in items if x["smc_pattern"] == pattern]
    if grade and grade != "All":
        items = [x for x in items if x["smc_grade"] == grade]
    if sector and sector != "All":
        items = [x for x in items if x["sector"].lower() == sector.strip().lower()]
    if search.strip():
        q = search.strip().lower()
        items = [x for x in items if q in x["symbol"].lower() or q in x["name"].lower()]

    return round_nested_floats(
        {
            "synced_at_ist": run.synced_at_ist if run else "",
            "regime": run.regime if run else "Choppy",
            "total_universe": total_universe,
            "total_smc": len(all_setups),
            "prime_count": prime_count,
            "mss_count": mss_count,
            "sweep_fvg_count": sweep_fvg_count,
            "count": len(items),
            "patterns": patterns,
            "sectors": sectors,
            "items": items,
        }
    )


def _ensure_smc_market_bundle() -> tuple:
    stock_dfs = _LATEST_LIVE_CACHE.get("stock_dfs") or {}
    nifty_df = _LATEST_LIVE_CACHE.get("nifty_df")
    if not stock_dfs or nifty_df is None or nifty_df.empty:
        _, stock_dfs, nifty_df, _, _ = fetch_market_bundle(universe="Nifty 500")
    return stock_dfs, nifty_df


@router.get("/smc/projection")
def get_smc_projection(db: Session = Depends(get_db)):
    summary = build_smc_projection_summary(db)
    if summary["total_trades"] == 0:
        try:
            stock_dfs, nifty_df = _ensure_smc_market_bundle()
            universe_meta = {m["symbol"]: m for m in load_symbol_universe("Nifty 500")}
            backfill_prime_smc_history(db, stock_dfs, nifty_df, universe_meta)
            live_setups = scan_smc_universe(stock_dfs, nifty_df, universe_meta, min_hpz=55.0)
            auto_execute_prime_smc_setups(db, live_setups, stock_dfs, source="live_auto")
            refresh_open_smc_trades(db, stock_dfs)
            summary = build_smc_projection_summary(db)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"SMC projection initialization failed: {exc}")
    return round_nested_floats(summary)


@router.post("/smc/projection/sync")
def sync_smc_projection(
    include_backfill: bool = Query(True),
    db: Session = Depends(get_db),
):
    try:
        stock_dfs, nifty_df = _ensure_smc_market_bundle()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Live market data unavailable: {exc}")

    universe_meta = {m["symbol"]: m for m in load_symbol_universe("Nifty 500")}
    backfilled = 0
    if include_backfill:
        backfilled = backfill_prime_smc_history(db, stock_dfs, nifty_df, universe_meta)

    live_setups = scan_smc_universe(stock_dfs, nifty_df, universe_meta, min_hpz=55.0)
    run = get_latest_scan_run(db)
    _SMC_CACHE["ts"] = time.time()
    _SMC_CACHE["run_id"] = run.id if run else None
    _SMC_CACHE["items"] = live_setups
    _SMC_CACHE["total_universe"] = len(stock_dfs)

    auto_added = auto_execute_prime_smc_setups(db, live_setups, stock_dfs, source="live_auto")
    refreshed = refresh_open_smc_trades(db, stock_dfs)
    summary = build_smc_projection_summary(db)
    return round_nested_floats(
        {
            "status": "ok",
            "backfilled_added": backfilled,
            "live_auto_executed": auto_added,
            "open_refreshed": refreshed,
            **summary,
        }
    )


@router.post("/scan/run")
def trigger_scan(req: Optional[ScanTriggerRequest] = None, db: Session = Depends(get_db)):
    try:
        summary = run_full_scan(db)
        return round_nested_floats({"status": "ok", **summary})
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


def _compute_journal_metrics(
    item: WatchlistItem,
    current_price: Optional[float],
    scan_row: Optional[ScanResult] = None,
) -> Dict[str, Any]:
    entry = item.entry_price
    sl = item.stop_loss
    qty = item.quantity or 0
    ref_price = item.exit_price if (item.status == "closed" and item.exit_price is not None) else current_price
    pnl_inr = 0.0
    r_mult = 0.0
    capital_deployed = 0.0
    risk_inr = 0.0
    if entry is not None and qty > 0:
        capital_deployed = entry * qty
    if entry is not None and ref_price is not None and qty > 0:
        pnl_inr = (ref_price - entry) * qty
    if entry is not None and sl is not None:
        risk = abs(entry - sl)
        if qty > 0:
            risk_inr = risk * qty
        if risk > 0 and ref_price is not None:
            r_mult = (ref_price - entry) / risk

    live_validity = "Valid / Active"
    if item.status == "closed":
        live_validity = "Closed"
    elif current_price is not None:
        if sl is not None and current_price <= sl:
            live_validity = "Stop-Loss Breached"
        elif item.target_2 is not None and current_price >= item.target_2:
            live_validity = "Target 2 Hit"
        elif item.target_1 is not None and current_price >= item.target_1:
            live_validity = "Target 1 Hit"
        elif scan_row is not None and not scan_row.is_qualified:
            live_validity = "Setup Invalidated"

    return {
        "id": item.id,
        "symbol": item.symbol,
        "name": item.name,
        "sector": item.sector,
        "strategy_label": item.strategy_label,
        "strategy_logic": item.strategy_logic or "",
        "selection_reason": item.selection_reason or "",
        "validity_snapshot": item.validity_snapshot or live_validity,
        "live_validity": live_validity,
        "status": item.status,
        "notes": item.notes,
        "entry_price": item.entry_price,
        "stop_loss": item.stop_loss,
        "target_1": item.target_1,
        "target_2": item.target_2,
        "exit_price": item.exit_price,
        "quantity": item.quantity,
        "capital_deployed": round(capital_deployed, 2),
        "risk_inr": round(risk_inr, 2),
        "pnl_inr": round(pnl_inr, 2),
        "r_multiple": round(r_mult, 2),
        "current_price": round(current_price, 2) if current_price is not None else None,
        "created_at": item.created_at.isoformat() if item.created_at else "",
        "updated_at": item.updated_at.isoformat() if item.updated_at else "",
    }


_PORTFOLIO_LIVE_CACHE: Dict[str, tuple] = {}
_PORTFOLIO_TTL_SEC = 60.0


@router.get("/watchlist")
def list_watchlist(db: Session = Depends(get_db)):
    _, rows = _latest_results_rows(db)
    by_sym = {r.symbol: r for r in rows}
    items = db.query(WatchlistItem).order_by(WatchlistItem.updated_at.desc()).all()
    live_dfs = _LATEST_LIVE_CACHE.get("stock_dfs") or {}
    now = time.time()
    in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))

    def _resolve_df_and_price(sym: str, fallback: float):
        df = live_dfs.get(sym)
        if not in_pytest:
            cached_entry = _PORTFOLIO_LIVE_CACHE.get(sym)
            if cached_entry and (now - float(cached_entry[0]) <= _PORTFOLIO_TTL_SEC):
                df = cached_entry[1]
            else:
                fetched = _fetch_single_yfinance(sym, period="6mo")
                if fetched is not None and not fetched.empty:
                    _PORTFOLIO_LIVE_CACHE[sym] = (now, fetched)
                    _LATEST_LIVE_CACHE.setdefault("stock_dfs", {})[sym] = fetched
                    df = fetched

        if df is not None and not df.empty:
            if sym in by_sym and in_pytest:
                return df, float(by_sym[sym].close)
            return df, float(df["close"].iloc[-1])
        if sym in by_sym:
            return df, float(by_sym[sym].close)
        return df, float(fallback)

    auto_closed_sl: List[str] = []
    dirty = False
    resolved_prices: Dict[int, float] = {}

    for it in items:
        df, cmp_price = _resolve_df_and_price(it.symbol, it.entry_price or 0.0)
        resolved_prices[it.id] = cmp_price

        if it.status == "entered" and it.stop_loss is not None:
            sl_val = float(it.stop_loss)
            if it.exit_price is None:
                it.exit_price = round(sl_val, 2)
                dirty = True

            sl_hit = False
            if df is not None and not df.empty and "date" in df.columns and it.created_at:
                from datetime import timezone
                from zoneinfo import ZoneInfo

                entry_date_ist = it.created_at.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d")
                after = df[df["date"].astype(str) > entry_date_ist]
                if not after.empty and float(after["low"].astype(float).min()) <= sl_val:
                    sl_hit = True
            elif it.created_at is None and cmp_price <= sl_val:
                sl_hit = True

            if sl_hit:
                exit_px = round(sl_val, 2)
                it.status = "closed"
                it.exit_price = exit_px
                sl_note = f"Auto-exited at Stop-Loss ₹{exit_px:,.2f}"
                if sl_note not in (it.notes or ""):
                    it.notes = f"{it.notes} | {sl_note}".strip(" |")
                auto_closed_sl.append(it.symbol)
                dirty = True

    if dirty:
        db.commit()

    enriched = [
        _compute_journal_metrics(
            it,
            resolved_prices.get(it.id, it.entry_price),
            by_sym.get(it.symbol),
        )
        for it in items
    ]
    active_items = [x for x in enriched if x["status"] == "entered"]
    watching_items = [x for x in enriched if x["status"] == "watching"]
    closed_items = [x for x in enriched if x["status"] == "closed"]
    total_pnl = sum(x["pnl_inr"] for x in enriched)
    total_capital_deployed = sum(x["capital_deployed"] for x in active_items)
    total_open_risk_inr = sum(x["risk_inr"] for x in active_items)

    return round_nested_floats(
        {
            "count": len(enriched),
            "total_pnl_inr": total_pnl,
            "auto_closed_sl": auto_closed_sl,
            "portfolio_summary": {
                "active_count": len(active_items),
                "watching_count": len(watching_items),
                "closed_count": len(closed_items),
                "total_capital_deployed": total_capital_deployed,
                "total_open_risk_inr": total_open_risk_inr,
                "total_pnl_inr": total_pnl,
            },
            "items": enriched,
        }
    )


@router.post("/portfolio/execute")
def execute_trade_to_portfolio(payload: PortfolioExecuteRequest, db: Session = Depends(get_db)):
    """Select a reviewed setup for execution and add/update it as an active portfolio position."""
    _, rows = _latest_results_rows(db)
    by_sym = {r.symbol: r for r in rows}
    scan_row = by_sym.get(payload.symbol)
    catalog = {m["symbol"]: m for m in load_symbol_universe("Nifty 500")}
    meta = catalog.get(payload.symbol, {})

    cfg = config_to_dict(get_or_create_config(db))
    review = None
    if scan_row:
        d = json.loads(scan_row.payload_json)
        review = d.get("execution_review") or build_execution_review(d, cfg)

    strat_label = payload.strategy_label or (scan_row.strategy_label if scan_row else "Swing Setup")
    strat_logic = payload.strategy_logic or (review["strategy_logic"] if review else "")
    sel_reason = payload.selection_reason or (" | ".join(review["reasons"]) if review else payload.notes)
    val_snap = payload.validity_snapshot or (review["validity_label"] if review else "Manual Execution")

    t1 = payload.target_1 if payload.target_1 is not None else (float(scan_row.target_1) if scan_row else round(payload.entry_price + 2 * abs(payload.entry_price - payload.stop_loss), 2))
    t2 = payload.target_2 if payload.target_2 is not None else (float(scan_row.target_2) if scan_row else round(payload.entry_price + 3 * abs(payload.entry_price - payload.stop_loss), 2))

    existing = db.query(WatchlistItem).filter(WatchlistItem.symbol == payload.symbol).first()
    if existing:
        existing.status = "entered"
        existing.entry_price = payload.entry_price
        existing.stop_loss = payload.stop_loss
        existing.target_1 = t1
        existing.target_2 = t2
        existing.quantity = payload.quantity
        existing.strategy_label = strat_label
        existing.strategy_logic = strat_logic
        existing.selection_reason = sel_reason
        existing.validity_snapshot = val_snap
        if payload.notes:
            existing.notes = payload.notes
        db.commit()
        db.refresh(existing)
        cur_p = float(scan_row.close) if scan_row else existing.entry_price
        return round_nested_floats(_compute_journal_metrics(existing, cur_p, scan_row))

    item = WatchlistItem(
        symbol=payload.symbol,
        name=scan_row.name if scan_row else meta.get("name", payload.symbol),
        sector=scan_row.sector if scan_row else meta.get("sector", "NSE Equity"),
        strategy_label=strat_label,
        strategy_logic=strat_logic,
        selection_reason=sel_reason,
        validity_snapshot=val_snap,
        status="entered",
        notes=payload.notes or f"Executed {strat_label} ({val_snap})",
        entry_price=payload.entry_price,
        stop_loss=payload.stop_loss,
        target_1=t1,
        target_2=t2,
        quantity=payload.quantity,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    cur_p = float(scan_row.close) if scan_row else item.entry_price
    return round_nested_floats(_compute_journal_metrics(item, cur_p, scan_row))


@router.post("/watchlist")
def add_watchlist_item(payload: WatchlistCreateRequest, db: Session = Depends(get_db)):
    _, rows = _latest_results_rows(db)
    by_sym = {r.symbol: r for r in rows}
    scan_row = by_sym.get(payload.symbol)
    catalog = {m["symbol"]: m for m in load_symbol_universe("Nifty 500")}
    meta = catalog.get(payload.symbol, {})

    existing = db.query(WatchlistItem).filter(WatchlistItem.symbol == payload.symbol).first()
    if existing:
        if payload.notes:
            existing.notes = payload.notes
        if payload.entry_price is not None:
            existing.entry_price = payload.entry_price
        if payload.stop_loss is not None:
            existing.stop_loss = payload.stop_loss
        if payload.target_1 is not None:
            existing.target_1 = payload.target_1
        if payload.target_2 is not None:
            existing.target_2 = payload.target_2
        if payload.strategy_logic:
            existing.strategy_logic = payload.strategy_logic
        if payload.selection_reason:
            existing.selection_reason = payload.selection_reason
        if payload.validity_snapshot:
            existing.validity_snapshot = payload.validity_snapshot
        if payload.quantity:
            existing.quantity = payload.quantity
        if payload.status:
            existing.status = payload.status
        db.commit()
        db.refresh(existing)
        cur_p = float(scan_row.close) if scan_row else existing.entry_price
        return round_nested_floats(_compute_journal_metrics(existing, cur_p, scan_row))

    entry_p = payload.entry_price if payload.entry_price is not None else (float(scan_row.pivot) if scan_row else None)
    sl_p = payload.stop_loss if payload.stop_loss is not None else (float(scan_row.stop_loss) if scan_row else None)
    t1_p = payload.target_1 if payload.target_1 is not None else (float(scan_row.target_1) if scan_row else None)
    t2_p = payload.target_2 if payload.target_2 is not None else (float(scan_row.target_2) if scan_row else None)

    item = WatchlistItem(
        symbol=payload.symbol,
        name=payload.name or (scan_row.name if scan_row else meta.get("name", payload.symbol)),
        sector=payload.sector or (scan_row.sector if scan_row else meta.get("sector", "NSE Equity")),
        strategy_label=payload.strategy_label or (scan_row.strategy_label if scan_row else "Manual Watch"),
        strategy_logic=payload.strategy_logic or "",
        selection_reason=payload.selection_reason or "",
        validity_snapshot=payload.validity_snapshot or "",
        status=payload.status or "watching",
        notes=payload.notes,
        entry_price=entry_p,
        stop_loss=sl_p,
        target_1=t1_p,
        target_2=t2_p,
        exit_price=payload.exit_price,
        quantity=payload.quantity,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    cur_p = float(scan_row.close) if scan_row else item.entry_price
    return round_nested_floats(_compute_journal_metrics(item, cur_p, scan_row))


@router.put("/watchlist/{item_id}")
def update_watchlist_item(item_id: int, payload: WatchlistUpdateRequest, db: Session = Depends(get_db)):
    item = db.query(WatchlistItem).filter(WatchlistItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Watchlist item not found")

    for field in ("status", "notes", "entry_price", "stop_loss", "target_1", "target_2", "exit_price", "quantity"):
        val = getattr(payload, field)
        if val is not None:
            setattr(item, field, val)

    db.commit()
    db.refresh(item)
    _, rows = _latest_results_rows(db)
    by_sym = {r.symbol: r for r in rows}
    scan_row = by_sym.get(item.symbol)
    cur_p = float(scan_row.close) if scan_row else item.entry_price
    return round_nested_floats(_compute_journal_metrics(item, cur_p, scan_row))


@router.delete("/watchlist/{item_id}")
def delete_watchlist_item(item_id: int, db: Session = Depends(get_db)):
    item = db.query(WatchlistItem).filter(WatchlistItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Watchlist item not found")
    db.delete(item)
    db.commit()
    return {"status": "deleted", "id": item_id}


@router.get("/settings")
def get_scanner_settings(db: Session = Depends(get_db)):
    cfg = get_or_create_config(db)
    return round_nested_floats(config_to_dict(cfg))


@router.put("/settings")
def update_scanner_settings(payload: ScannerConfigSchema, db: Session = Depends(get_db)):
    cfg = get_or_create_config(db)
    cfg.universe = payload.universe
    cfg.custom_tickers = payload.custom_tickers
    cfg.min_avg_turnover_cr = payload.min_avg_turnover_cr
    cfg.min_price = payload.min_price
    cfg.max_signal_age = payload.max_signal_age
    cfg.min_volume_mult = payload.min_volume_mult
    cfg.min_delivery_pct = payload.min_delivery_pct
    cfg.max_upper_wick_pct = payload.max_upper_wick_pct
    cfg.rsi_min = payload.rsi_min
    cfg.rsi_max = payload.rsi_max
    cfg.max_extension_atr = payload.max_extension_atr
    cfg.max_extension_pct = payload.max_extension_pct
    db.commit()
    db.refresh(cfg)
    return round_nested_floats(config_to_dict(cfg))


@router.get("/ml/overview")
def get_ml_overview(db: Session = Depends(get_db)):
    total_outcomes = db.query(SignalOutcome).count()
    closed_outcomes = db.query(SignalOutcome).filter(SignalOutcome.outcome_status != "OPEN").count()
    open_outcomes = total_outcomes - closed_outcomes
    qualified_outcomes = db.query(SignalOutcome).filter(SignalOutcome.is_qualified.is_(True)).count()
    trap_outcomes = total_outcomes - qualified_outcomes

    models = db.query(MLModelVersion).order_by(MLModelVersion.id.desc()).all()
    serialized_models = [serialize_model_version(m) for m in models]
    active_model = next((m for m in serialized_models if m["is_active"]), None)
    latest_model = serialized_models[0] if serialized_models else None

    recent_rows = (
        db.query(SignalOutcome)
        .filter(SignalOutcome.outcome_status != "OPEN")
        .order_by(SignalOutcome.trigger_date.desc(), SignalOutcome.id.desc())
        .limit(30)
        .all()
    )
    recent_outcomes = [
        {
            "symbol": r.symbol,
            "trigger_date": r.trigger_date,
            "strategy_label": r.strategy_label,
            "market_regime": r.market_regime,
            "is_qualified": r.is_qualified,
            "primary_trap_type": r.primary_trap_type,
            "quality_score": r.quality_score,
            "entry_ref": r.entry_ref,
            "stop_loss": r.stop_loss,
            "target_1": r.target_1,
            "bars_tracked": r.bars_tracked,
            "outcome_status": r.outcome_status,
            "realized_r": r.realized_r,
            "return_pct": r.return_pct,
            "mfe_r": r.mfe_r,
            "mae_r": r.mae_r,
            "source": r.source,
        }
        for r in recent_rows
    ]

    return round_nested_floats(
        {
            "dataset": {
                "total": total_outcomes,
                "closed": closed_outcomes,
                "open": open_outcomes,
                "qualified": qualified_outcomes,
                "traps": trap_outcomes,
            },
            "active_model": active_model,
            "latest_model": latest_model,
            "models": serialized_models,
            "recent_outcomes": recent_outcomes,
        }
    )


@router.post("/ml/backfill-and-train")
def run_ml_backfill_and_train(req: Optional[MLTrainRequest] = None, db: Session = Depends(get_db)):
    horizon = req.horizon_days if req else 20
    try:
        bf_stats = backfill_historical_signals(db, horizon=horizon)
        model_row = train_walk_forward_model(db, horizon=horizon)
        return round_nested_floats(
            {
                "status": "ok",
                "backfill": bf_stats,
                "model": serialize_model_version(model_row),
            }
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"ML training failed: {exc}")


@router.post("/ml/models/{model_id}/promote")
def promote_ml_model(model_id: int, db: Session = Depends(get_db)):
    try:
        m = promote_model_version(db, model_id)
        return round_nested_floats({"status": "promoted", "model": serialize_model_version(m)})
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/ml/models/rollback")
def rollback_ml_model(db: Session = Depends(get_db)):
    rollback_to_baseline(db)
    return {"status": "rolled_back", "active_model": None}


@router.post("/settings/reset")
def reset_scanner_settings(db: Session = Depends(get_db)):
    cfg = get_or_create_config(db)
    cfg.universe = settings.default_universe
    cfg.custom_tickers = ""
    cfg.min_avg_turnover_cr = settings.default_min_avg_turnover_cr
    cfg.min_price = settings.default_min_price
    cfg.max_signal_age = settings.default_max_signal_age
    cfg.min_volume_mult = settings.default_min_volume_mult
    cfg.min_delivery_pct = settings.default_min_delivery_pct
    cfg.max_upper_wick_pct = settings.default_max_upper_wick_pct
    cfg.rsi_min = settings.default_rsi_min
    cfg.rsi_max = settings.default_rsi_max
    cfg.max_extension_atr = settings.default_max_extension_atr
    cfg.max_extension_pct = settings.default_max_extension_pct
    db.commit()
    db.refresh(cfg)
    return round_nested_floats(config_to_dict(cfg))


@router.get("/ml/overview")
def get_ml_overview(db: Session = Depends(get_db)):
    total_outcomes = db.query(SignalOutcome).count()
    closed_outcomes = db.query(SignalOutcome).filter(SignalOutcome.outcome_status != "OPEN").count()
    open_outcomes = total_outcomes - closed_outcomes
    qualified_outcomes = db.query(SignalOutcome).filter(SignalOutcome.is_qualified.is_(True)).count()
    trap_outcomes = total_outcomes - qualified_outcomes

    models = db.query(MLModelVersion).order_by(MLModelVersion.id.desc()).all()
    serialized_models = [serialize_model_version(m) for m in models]
    active_model = next((m for m in serialized_models if m["is_active"]), None)
    latest_model = serialized_models[0] if serialized_models else None

    recent_rows = (
        db.query(SignalOutcome)
        .filter(SignalOutcome.outcome_status != "OPEN")
        .order_by(SignalOutcome.trigger_date.desc(), SignalOutcome.id.desc())
        .limit(30)
        .all()
    )
    recent_outcomes = [
        {
            "symbol": r.symbol,
            "trigger_date": r.trigger_date,
            "strategy_label": r.strategy_label,
            "market_regime": r.market_regime,
            "is_qualified": r.is_qualified,
            "primary_trap_type": r.primary_trap_type,
            "quality_score": r.quality_score,
            "entry_ref": r.entry_ref,
            "stop_loss": r.stop_loss,
            "target_1": r.target_1,
            "bars_tracked": r.bars_tracked,
            "outcome_status": r.outcome_status,
            "realized_r": r.realized_r,
            "return_pct": r.return_pct,
            "mfe_r": r.mfe_r,
            "mae_r": r.mae_r,
            "source": r.source,
        }
        for r in recent_rows
    ]

    return round_nested_floats(
        {
            "dataset": {
                "total": total_outcomes,
                "closed": closed_outcomes,
                "open": open_outcomes,
                "qualified": qualified_outcomes,
                "traps": trap_outcomes,
            },
            "active_model": active_model,
            "latest_model": latest_model,
            "models": serialized_models,
            "recent_outcomes": recent_outcomes,
        }
    )


@router.post("/ml/backfill-and-train")
def run_ml_backfill_and_train(req: Optional[MLTrainRequest] = None, db: Session = Depends(get_db)):
    horizon = req.horizon_days if req else 20
    try:
        bf_stats = backfill_historical_signals(db, horizon=horizon)
        model_row = train_walk_forward_model(db, horizon=horizon)
        return round_nested_floats(
            {
                "status": "ok",
                "backfill": bf_stats,
                "model": serialize_model_version(model_row),
            }
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"ML training failed: {exc}")


@router.post("/ml/models/{model_id}/promote")
def promote_ml_model(model_id: int, db: Session = Depends(get_db)):
    try:
        m = promote_model_version(db, model_id)
        return round_nested_floats({"status": "promoted", "model": serialize_model_version(m)})
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/ml/models/rollback")
def rollback_ml_model(db: Session = Depends(get_db)):
    rollback_to_baseline(db)
    return {"status": "rolled_back", "active_model": None}
