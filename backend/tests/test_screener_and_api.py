"""Unit and integration tests for Gemini Swing Setup screener, anti-trap gates, and FastAPI routes."""

from datetime import date, timedelta
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import database as db_mod
from app import main as main_mod
from app.database import Base
from app.engine import scanner as scanner_mod
from app.engine.indicators import enrich_indicators
from app.engine.strategies import detect_recent_setup
from app.engine.trap_filter import evaluate_anti_trap
from app.main import app
from app.ml import outcome_tracker as tracker_mod
from app.ml import trainer as trainer_mod


def _make_dates(n: int = 220):
    d = date(2026, 12, 4)
    out = []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    out.reverse()
    return out


def _make_base_stock(n: int = 220, start: float = 400.0, vol: float = 2_000_000.0):
    dates = _make_dates(n)
    rows = []
    p = start
    for i, dt in enumerate(dates):
        cycle = i % 14
        p = p * (1.001 + (0.004 if cycle < 8 else -0.0042))
        o = p * (0.996 if cycle < 8 else 1.004)
        h = max(o, p) * 1.009
        l = min(o, p) * 0.991
        rows.append(
            {
                "date": dt,
                "open": round(o, 2),
                "high": round(h, 2),
                "low": round(l, 2),
                "close": round(p, 2),
                "volume": round(vol * (1.05 if cycle < 8 else 0.8), 0),
                "delivery_pct": 46.0,
            }
        )
    return pd.DataFrame(rows)


def _make_nifty(n: int = 220):
    dates = _make_dates(n)
    rows = []
    p = 23000.0
    for i, dt in enumerate(dates):
        p = p * (1.0005 + (0.002 if i % 10 < 6 else -0.0015))
        rows.append(
            {
                "date": dt,
                "open": round(p * 0.998, 2),
                "high": round(p * 1.004, 2),
                "low": round(p * 0.996, 2),
                "close": round(p, 2),
                "volume": 250_000_000.0,
                "delivery_pct": 50.0,
            }
        )
    return pd.DataFrame(rows)


def _inject_vcp_box(
    df: pd.DataFrame,
    age: int = 0,
    box_len: int = 20,
    vol_mult: float = 2.3,
    delivery_pct: float = 52.0,
    upper_wick_trap: bool = False,
    failed_hold: bool = False,
    overextended: bool = False,
):
    df = df.copy().reset_index(drop=True)
    n = len(df)
    t_idx = n - 1 - age
    box_start = t_idx - box_len
    anchor = float(df.loc[box_start - 1, "close"])
    base_vol = float(df.loc[: box_start - 1, "volume"].tail(20).mean())
    box_high = anchor * 1.016
    box_low = anchor * 0.980

    for j, i in enumerate(range(box_start, t_idx)):
        amp = 0.012 - 0.006 * (j / box_len)
        c = anchor * (0.995 + 0.005 * np.sin(j))
        o = c * (0.997 if j % 2 == 0 else 1.003)
        df.loc[i, "open"] = round(o, 2)
        df.loc[i, "high"] = round(min(box_high, max(o, c) * (1.0 + amp * 0.5)), 2)
        df.loc[i, "low"] = round(max(box_low, min(o, c) * (1.0 - amp * 0.5)), 2)
        df.loc[i, "close"] = round(c, 2)
        df.loc[i, "volume"] = round(base_vol * (0.85 - 0.2 * (j / box_len)), 0)
        df.loc[i, "delivery_pct"] = 44.0

    pivot = float(df.loc[box_start : t_idx - 1, "high"].max())
    avg_vol = float(df.loc[t_idx - 20 : t_idx - 1, "volume"].mean())

    if upper_wick_trap:
        o, h, c, l = pivot * 0.995, pivot * 1.045, pivot * 1.001, pivot * 0.988
    elif overextended:
        o, c, h, l = pivot * 1.002, pivot * 1.080, pivot * 1.085, pivot * 0.998
    else:
        o, c, h, l = pivot * 0.995, pivot * 1.015, pivot * 1.018, pivot * 0.990

    df.loc[t_idx, "open"] = round(o, 2)
    df.loc[t_idx, "high"] = round(h, 2)
    df.loc[t_idx, "low"] = round(l, 2)
    df.loc[t_idx, "close"] = round(c, 2)
    df.loc[t_idx, "volume"] = round(avg_vol * vol_mult, 0)
    df.loc[t_idx, "delivery_pct"] = delivery_pct

    for k in range(t_idx + 1, n):
        if failed_hold and k == n - 1:
            df.loc[k, "open"] = round(pivot * 1.002, 2)
            df.loc[k, "high"] = round(pivot * 1.004, 2)
            df.loc[k, "low"] = round(pivot * 0.975, 2)
            df.loc[k, "close"] = round(pivot * 0.980, 2)
        else:
            prev_c = float(df.loc[k - 1, "close"])
            df.loc[k, "open"] = round(prev_c * 0.999, 2)
            df.loc[k, "close"] = round(prev_c * 1.002, 2)
            df.loc[k, "high"] = round(prev_c * 1.005, 2)
            df.loc[k, "low"] = round(prev_c * 0.996, 2)
        df.loc[k, "volume"] = round(avg_vol * 1.2, 0)

    return df


DEFAULT_CFG = {
    "min_avg_turnover_cr": 10.0,
    "min_price": 50.0,
    "max_signal_age": 3,
    "min_volume_mult": 1.5,
    "min_delivery_pct": 35.0,
    "max_upper_wick_pct": 35.0,
    "rsi_min": 55.0,
    "rsi_max": 72.0,
    "max_extension_atr": 1.5,
    "max_extension_pct": 5.0,
}

CLEAN_META = {"name": "Test Stock Ltd", "sector": "Capital Goods", "universe_tier": "Nifty 500", "surveillance": "CLEAN"}


def test_recency_gate_excludes_signals_older_than_3_days():
    nifty = _make_nifty()
    stale_df = _inject_vcp_box(_make_base_stock(), age=6)
    enriched = enrich_indicators(stale_df, nifty)
    cand = detect_recent_setup("TESTSTALE", enriched, max_signal_age=3)
    assert cand is None


def test_upper_wick_trap_rejected_by_gate1():
    nifty = _make_nifty()
    trap_df = _inject_vcp_box(_make_base_stock(), age=0, upper_wick_trap=True)
    enriched = enrich_indicators(trap_df, nifty)
    cand = detect_recent_setup("WICKTRAP", enriched, max_signal_age=3)
    assert cand is not None
    res = evaluate_anti_trap(cand, enriched, CLEAN_META, "Bullish", DEFAULT_CFG)
    assert res["is_qualified"] is False
    assert "Upper-Wick Rejection / Intraday Fade" in res["rejection_reasons"]
    assert res["gates"][0]["status"] == "FAIL"


def test_low_volume_and_low_delivery_rejected_by_gate2():
    nifty = _make_nifty()
    low_vol_df = _inject_vcp_box(_make_base_stock(), age=0, vol_mult=0.9, delivery_pct=50.0)
    enriched_lv = enrich_indicators(low_vol_df, nifty)
    cand_lv = detect_recent_setup("LOWVOL", enriched_lv, max_signal_age=3)
    assert cand_lv is not None
    res_lv = evaluate_anti_trap(cand_lv, enriched_lv, CLEAN_META, "Bullish", DEFAULT_CFG)
    assert res_lv["is_qualified"] is False
    assert "Low Volume Breakout" in res_lv["rejection_reasons"]

    low_deliv_df = _inject_vcp_box(_make_base_stock(), age=0, vol_mult=2.2, delivery_pct=19.0)
    enriched_ld = enrich_indicators(low_deliv_df, nifty)
    cand_ld = detect_recent_setup("LOWDELIV", enriched_ld, max_signal_age=3)
    assert cand_ld is not None
    res_ld = evaluate_anti_trap(cand_ld, enriched_ld, CLEAN_META, "Bullish", DEFAULT_CFG)
    assert res_ld["is_qualified"] is False
    assert "Low Delivery Churn" in res_ld["rejection_reasons"]


def test_failed_t1_hold_flagged_by_gate3():
    nifty = _make_nifty()
    fail_df = _inject_vcp_box(_make_base_stock(), age=1, failed_hold=True)
    enriched = enrich_indicators(fail_df, nifty)
    cand = detect_recent_setup("FAILHOLD", enriched, max_signal_age=3)
    assert cand is not None
    assert cand.signal_age_days == 1
    res = evaluate_anti_trap(cand, enriched, CLEAN_META, "Bullish", DEFAULT_CFG)
    assert res["is_qualified"] is False
    assert "Failed Follow-Through (Closed Below Pivot)" in res["rejection_reasons"]
    assert res["gates"][2]["status"] == "FAIL"


def test_overextended_breakout_rejected():
    nifty = _make_nifty()
    ext_df = _inject_vcp_box(_make_base_stock(), age=0, overextended=True)
    enriched = enrich_indicators(ext_df, nifty)
    cand = detect_recent_setup("OVEREXT", enriched, max_signal_age=3)
    assert cand is not None
    res = evaluate_anti_trap(cand, enriched, CLEAN_META, "Bullish", DEFAULT_CFG)
    assert res["is_qualified"] is False
    assert "Overextended Breakout" in res["rejection_reasons"]


def test_surveillance_stock_blocked_by_gate6():
    nifty = _make_nifty()
    clean_df = _inject_vcp_box(_make_base_stock(), age=0)
    enriched = enrich_indicators(clean_df, nifty)
    cand = detect_recent_setup("ASMSURV", enriched, max_signal_age=3)
    assert cand is not None
    asm_meta = {**CLEAN_META, "surveillance": "ASM-1"}
    res = evaluate_anti_trap(cand, enriched, asm_meta, "Bullish", DEFAULT_CFG)
    assert res["is_qualified"] is False
    assert "Illiquid / Surveillance / Circuit Risk" in res["rejection_reasons"]


def _check_floats_2dp(obj):
    if isinstance(obj, float):
        assert round(obj, 2) == obj, f"Float {obj} has more than 2 decimal places"
    elif isinstance(obj, dict):
        for v in obj.values():
            _check_floats_2dp(v)
    elif isinstance(obj, list):
        for v in obj:
            _check_floats_2dp(v)


def _make_test_bundle(universe: str = "Nifty 500", custom_tickers: str = ""):
    nifty = _make_nifty(230)
    nifty.loc[nifty.index[-1], "close"] = round(float(nifty.loc[nifty.index[-2], "close"]) * 1.006, 2)
    dates = nifty["date"].tolist()
    vix = pd.DataFrame(
        [{"date": d, "open": 13.5, "high": 13.8, "low": 13.2, "close": 13.4, "volume": 1_000_000.0} for d in dates]
    )
    stocks = {
        "BEL": _inject_vcp_box(_make_base_stock(230, 260.0, 8_000_000.0), age=0, vol_mult=2.4, delivery_pct=55.0),
        "COFORGE": _inject_vcp_box(_make_base_stock(230, 5200.0, 1_100_000.0), age=0, vol_mult=2.2, delivery_pct=52.0),
        "BHEL": _inject_vcp_box(_make_base_stock(230, 210.0, 14_000_000.0), age=0, upper_wick_trap=True),
        "SUZLON": _inject_vcp_box(_make_base_stock(230, 65.0, 30_000_000.0), age=0, vol_mult=2.3, delivery_pct=19.0),
        "RVNL": _inject_vcp_box(_make_base_stock(230, 380.0, 9_000_000.0), age=1, failed_hold=True),
        "TCS": _make_base_stock(230, 3800.0, 3_000_000.0),
    }
    if universe == "Custom Ticker List" and custom_tickers.strip():
        sym = custom_tickers.strip().upper()
        stocks = {sym: stocks[sym]} if sym in stocks else {}
    events = {
        "COFORGE": {
            "has_risk": True,
            "event_title": "Q3 Earnings Call",
            "days_away": 3,
            "event_date": "2026-12-09",
        }
    }
    return "Live NSE EOD", stocks, nifty, vix, events


def test_fastapi_endpoints_end_to_end(tmp_path, monkeypatch):
    test_db_url = f"sqlite:///{(tmp_path / 'test_gemini.db').as_posix()}"
    test_engine = create_engine(test_db_url, connect_args={"check_same_thread": False})
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    monkeypatch.setattr(db_mod, "engine", test_engine)
    monkeypatch.setattr(db_mod, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(main_mod, "engine", test_engine)
    monkeypatch.setattr(main_mod, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(scanner_mod, "fetch_market_bundle", _make_test_bundle)

    def _override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[db_mod.get_db] = _override_get_db
    Base.metadata.create_all(bind=test_engine)
    try:
        with TestClient(app) as client:
            # 1. Market regime
            r = client.get("/api/market-regime")
            assert r.status_code == 200
            regime = r.json()
            assert regime["data_mode"] == "Live NSE EOD"
            assert regime["regime"] in ("Bullish", "Choppy", "Bearish")
            assert regime["qualified_count"] >= 2
            assert regime["trap_count"] >= 3
            _check_floats_2dp(regime)

            # 2. Qualified setups & filtering
            r = client.get("/api/setups/qualified?strategy=VCP_BREAKOUT&age=T0")
            assert r.status_code == 200
            qual = r.json()
            assert qual["count"] >= 2
            assert all(it["signal_age_days"] == 0 and it["is_qualified"] for it in qual["items"])
            _check_floats_2dp(qual)

            # 3. Trap radar
            r = client.get("/api/setups/traps")
            assert r.status_code == 200
            traps = r.json()
            assert traps["count"] >= 3
            assert any(it["primary_trap_type"] == "Upper-Wick Bull Trap" for it in traps["items"])
            _check_floats_2dp(traps)

            # 4. Stock detail analysis
            r = client.get("/api/stocks/BEL/analysis")
            assert r.status_code == 200
            bel = r.json()
            assert len(bel["chart"]["candles"]) == 180
            assert len(bel["setup"]["gates"]) == 7
            _check_floats_2dp(bel)

            # 5. Watchlist CRUD & P&L math
            create_res = client.post(
                "/api/watchlist",
                json={
                    "symbol": "BEL",
                    "status": "entered",
                    "entry_price": 5000.0,
                    "stop_loss": 4800.0,
                    "exit_price": 5400.0,
                    "quantity": 10,
                    "notes": "Test breakout entry",
                },
            )
            assert create_res.status_code == 200
            item = create_res.json()
            item_id = item["id"]

            upd = client.put(
                f"/api/watchlist/{item_id}",
                json={"status": "closed", "exit_price": 5400.0, "quantity": 10},
            )
            assert upd.status_code == 200
            upd_data = upd.json()
            assert upd_data["pnl_inr"] == 4000.0
            assert upd_data["r_multiple"] == 2.0

            del_res = client.delete(f"/api/watchlist/{item_id}")
            assert del_res.status_code == 200

            # 6. Settings update & reset
            s_upd = client.put(
                "/api/settings",
                json={
                    "universe": "Nifty 200",
                    "custom_tickers": "",
                    "min_avg_turnover_cr": 15.0,
                    "min_price": 100.0,
                    "max_signal_age": 2,
                    "min_volume_mult": 1.8,
                    "min_delivery_pct": 40.0,
                    "max_upper_wick_pct": 30.0,
                    "rsi_min": 55.0,
                    "rsi_max": 70.0,
                    "max_extension_atr": 1.4,
                    "max_extension_pct": 4.5,
                },
            )
            assert s_upd.status_code == 200
            assert s_upd.json()["min_volume_mult"] == 1.8

            s_reset = client.post("/api/settings/reset")
            assert s_reset.status_code == 200
            assert s_reset.json()["min_volume_mult"] == 1.5
            assert s_reset.json()["universe"] == "Nifty 500"

            # 7. Live scan trigger
            scan = client.post("/api/scan/run", json={"mode": "live"})
            assert scan.status_code == 200
            assert scan.json()["status"] == "ok"
            assert scan.json()["data_mode"] == "Live NSE EOD"

            # 8. Frontend SPA routes & static assets
            for page_route in ["/", "/traps", "/watchlist", "/lab", "/settings", "/stock/COFORGE"]:
                page = client.get(page_route)
                assert page.status_code == 200
                assert "Gemini Swing Setup" in page.text
                assert 'name="color-scheme" content="light"' in page.text

            for static_path in [
                "/static/css/light-theme.css",
                "/static/js/app.js",
                "/static/js/chart.js",
                "/static/js/executionModal.js",
                "/static/js/mlLab.js",
                "/static/js/positionCalc.js",
                "/static/js/formatters.js",
                "/static/vendor/lightweight-charts.standalone.production.js",
            ]:
                asset = client.get(static_path)
                assert asset.status_code == 200, f"Missing static asset: {static_path}"

            # 9. Quick symbol search & COFORGE event risk
            search_res = client.get("/api/stocks/search?q=BEL")
            assert search_res.status_code == 200
            assert any(it["symbol"] == "BEL" for it in search_res.json()["items"])

            coforge = client.get("/api/stocks/COFORGE/analysis")
            assert coforge.status_code == 200
            assert coforge.json()["setup"]["event_risk"]["has_risk"] is True

            # 10. Execution Review (valid setup vs invalidated trap) & Execute-to-Portfolio
            bel_rev = client.get("/api/stocks/BEL/execution-review")
            assert bel_rev.status_code == 200
            rev_data = bel_rev.json()["execution_review"]
            assert rev_data["is_still_valid"] is True
            assert rev_data["strategy_logic"]
            assert len(rev_data["reasons"]) >= 4
            assert len(rev_data["validity_checks"]) == 5

            bhel_rev = client.get("/api/stocks/BHEL/execution-review")
            assert bhel_rev.status_code == 200
            assert bhel_rev.json()["execution_review"]["is_still_valid"] is False
            assert bhel_rev.json()["execution_review"]["validity_status"] == "INVALIDATED"

            exec_res = client.post(
                "/api/portfolio/execute",
                json={
                    "symbol": "COFORGE",
                    "entry_price": 8000.0,
                    "stop_loss": 7750.0,
                    "quantity": 10,
                    "notes": "Executed via review modal",
                },
            )
            assert exec_res.status_code == 200
            exec_item = exec_res.json()
            assert exec_item["status"] == "entered"
            assert exec_item["capital_deployed"] == 80000.0
            assert exec_item["risk_inr"] == 2500.0
            assert exec_item["strategy_logic"]
            assert exec_item["selection_reason"]

            wl_summary = client.get("/api/watchlist").json()["portfolio_summary"]
            assert wl_summary["active_count"] >= 1
            assert wl_summary["total_capital_deployed"] >= 80000.0

            # Cleanup COFORGE test execution row
            del_exec = client.delete(f"/api/watchlist/{exec_item['id']}")
            assert del_exec.status_code == 200

            # 11. ML Outcome Evaluation + Walk-Forward Training + Promote / Rollback
            ml_empty = client.get("/api/ml/overview")
            assert ml_empty.status_code == 200

            # Seed 36 realistic closed historical outcomes via helper to verify walk-forward trainer & endpoints
            import json
            from app.ml.features import extract_feature_dict
            from app.models import SignalOutcome

            db = TestSessionLocal()
            try:
                dates_pool = _make_dates(220)
                for idx_s in range(36):
                    is_win = idx_s % 2 == 0
                    is_qual = idx_s % 3 != 0
                    feats = extract_feature_dict(
                        {
                            "strategy_code": "VCP_BREAKOUT" if idx_s % 2 == 0 else "EMA_PULLBACK",
                            "candle_close_pos": 88.0 if is_win else 45.0,
                            "upper_wick_pct": 8.0 if is_win else 42.0,
                            "volume_ratio": 2.4 if is_win else 1.1,
                            "delivery_pct": 54.0 if is_win else 26.0,
                            "delivery_ratio": 1.2 if is_win else 0.8,
                            "rsi_14": 64.0 if is_win else 77.0,
                            "rs_vs_nifty_20d": 6.5 if is_win else -2.0,
                            "rs_vs_nifty_60d": 11.0 if is_win else -3.0,
                            "pct_from_52w_high": 3.0 if is_win else 12.0,
                            "extension_atr": 0.8 if is_win else 1.8,
                            "extension_pct": 2.1 if is_win else 5.5,
                            "overhead_clearance_rr": 3.2 if is_win else 1.0,
                            "risk_pct": 2.8,
                        },
                        market_regime="Bullish",
                    )
                    db.add(
                        SignalOutcome(
                            symbol=f"SYM{idx_s}",
                            trigger_date=dates_pool[80 + idx_s * 3],
                            strategy_code="VCP_BREAKOUT" if idx_s % 2 == 0 else "EMA_PULLBACK",
                            strategy_label="VCP Breakout" if idx_s % 2 == 0 else "EMA Pullback",
                            signal_age_days=0,
                            market_regime="Bullish",
                            is_qualified=is_qual,
                            primary_trap_type=None if is_qual else "Upper-Wick Bull Trap",
                            quality_score=84.0 if is_qual else 51.0,
                            entry_ref=500.0,
                            stop_loss=485.0,
                            target_1=530.0,
                            target_2=545.0,
                            horizon_days=20,
                            bars_tracked=12,
                            outcome_status="WIN_T1" if is_win else "LOSS_SL",
                            is_win=is_win,
                            realized_r=2.0 if is_win else -1.0,
                            return_pct=6.0 if is_win else -3.0,
                            mfe_r=2.4 if is_win else 0.3,
                            mae_r=-0.2 if is_win else -1.0,
                            features_json=json.dumps(feats),
                            failed_gates_json=json.dumps([] if is_qual else [{"gate_number": 1, "gate_name": "Closing & Candle Strength"}]),
                            source="backfill",
                        )
                    )
                db.commit()
            finally:
                db.close()

            monkeypatch.setattr(trainer_mod, "ARTIFACTS_DIR", tmp_path / "artifacts")
            monkeypatch.setattr(tracker_mod, "fetch_market_bundle", _make_test_bundle)

            train_res = client.post("/api/ml/backfill-and-train", json={"horizon_days": 20})
            assert train_res.status_code == 200
            t_data = train_res.json()
            assert t_data["status"] == "ok"
            model_id = t_data["model"]["id"]
            _check_floats_2dp(t_data)

            prom_res = client.post(f"/api/ml/models/{model_id}/promote")
            assert prom_res.status_code == 200
            assert prom_res.json()["model"]["is_active"] is True

            qual_ml = client.get("/api/setups/qualified").json()
            assert any("ml_prediction" in it for it in qual_ml["items"])
            _check_floats_2dp(qual_ml)

            rb_res = client.post("/api/ml/models/rollback")
            assert rb_res.status_code == 200
            assert rb_res.json()["active_model"] is None
    finally:
        app.dependency_overrides.clear()


def test_forward_outcome_conservative_sl_first():
    dates = _make_dates(10)
    base_df = pd.DataFrame(
        [
            {"date": d, "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 1000.0}
            for d in dates
        ]
    )
    # Bar 2 hits both SL (95) and T1 (110) in same volatile bar -> must conservatively return LOSS_SL
    df = base_df.copy()
    df.loc[2, "low"] = 93.0
    df.loc[2, "high"] = 112.0
    out_sl = tracker_mod.evaluate_forward_outcome(df, trigger_idx=0, entry_ref=100.0, stop_loss=95.0, horizon=5)
    assert out_sl["outcome_status"] == "LOSS_SL"
    assert out_sl["realized_r"] == -1.0

    # Clean win reaching T1 (+2R)
    df2 = base_df.copy()
    df2.loc[3, "high"] = 111.0
    out_win = tracker_mod.evaluate_forward_outcome(df2, trigger_idx=0, entry_ref=100.0, stop_loss=95.0, horizon=5)
    assert out_win["outcome_status"] == "WIN_T1"
    assert out_win["realized_r"] == 2.0
