"""
Smart Money Projection Success Rate Engine:
- Auto-executes every live Prime SMC suggestion into `smc_paper_trades` (deduped by symbol + trigger_date).
- Evaluates open Prime SMC trades forward against live OHLCV bars (including > +1% peak tracking).
- Backfills historical Prime SMC triggers across cached Nifty 500 OHLCV history so success rates
  can be measured immediately.
"""

from typing import Any, Dict, List, Optional, Tuple
import pandas as pd
from sqlalchemy.orm import Session

from app.engine.indicators import enrich_indicators
from app.engine.smc_fib import _detect_bullish_fvg, _detect_liquidity_sweep, compute_smc_fib_hpz
from app.ml.outcome_tracker import evaluate_forward_outcome
from app.models import SMCPaperTrade


def _calc_order_qty(entry: float, sl: float, min_order: float = 25000.0, max_order: float = 30000.0) -> int:
    """Size trade quantity keeping order value within Rs 25,000 - Rs 30,000."""
    if entry <= 0:
        return 1
    if entry > max_order:
        return 1
    risk = max(entry - sl, entry * 0.01)
    qty = max(1, int(5000.0 / risk))
    max_qty = max(1, int(max_order // entry))
    min_qty = int((min_order + entry - 0.01) // entry)
    if qty * entry > max_order:
        qty = max_qty
    elif qty * entry < min_order:
        qty = min_qty if min_qty <= max_qty else max_qty
    return max(1, qty)


def _calc_peak_and_latest(df: pd.DataFrame, trigger_idx: int, entry_price: float) -> Tuple[float, float, int]:
    """Return (peak_pct, latest_close, bars_after) strictly after trigger_idx."""
    if df is None or trigger_idx >= len(df) - 1 or entry_price <= 0:
        return 0.0, entry_price, 0
    after = df.iloc[trigger_idx + 1 :]
    max_h = float(after["high"].astype(float).max())
    latest_c = float(after["close"].astype(float).iloc[-1])
    peak_pct = ((max_h - entry_price) / entry_price) * 100.0
    return round(peak_pct, 2), round(latest_c, 2), int(len(after))


def auto_execute_prime_smc_setups(
    db: Session,
    smc_setups: List[Dict[str, Any]],
    stock_dfs: Dict[str, pd.DataFrame],
    source: str = "live_auto",
) -> int:
    """Automatically paper-execute every Prime SMC suggestion (deduped by symbol + trigger_date)."""
    existing = {
        (r.symbol, r.trigger_date)
        for r in db.query(SMCPaperTrade.symbol, SMCPaperTrade.trigger_date).all()
    }
    added = 0
    for it in smc_setups:
        if it.get("smc_grade") != "Prime SMC":
            continue
        sym = str(it["symbol"])
        raw_df = stock_dfs.get(sym)
        if raw_df is not None and not raw_df.empty and "date" in raw_df.columns:
            trig_date = str(raw_df["date"].iloc[-1])
        else:
            trig_date = str(it.get("trigger_date") or "")
        if not trig_date or (sym, trig_date) in existing:
            continue

        entry = float(it["close"])
        sl = float(it["stop_loss"])
        risk = max(entry - sl, entry * 0.01)
        qty = _calc_order_qty(entry, sl)

        row = SMCPaperTrade(
            symbol=sym,
            name=str(it.get("name", sym)),
            sector=str(it.get("sector", "NSE Equity")),
            trigger_date=trig_date,
            smc_pattern=str(it.get("smc_pattern", "OB + Fib HPZ")),
            smc_grade="Prime SMC",
            smc_score=round(float(it.get("smc_score", 0.0)), 2),
            hpz_score=round(float(it.get("hpz_score", 0.0)), 2),
            entry_price=round(entry, 2),
            stop_loss=round(sl, 2),
            target_1=round(float(it.get("target_1", entry + 2 * risk)), 2),
            target_2=round(float(it.get("target_2", entry + 3 * risk)), 2),
            quantity=qty,
            source=source,
            outcome_status="OPEN",
            is_win=None,
            realized_r=0.0,
            return_pct=0.0,
            peak_pct=0.0,
            moved_1pct=False,
            bars_tracked=0,
            latest_close=round(entry, 2),
            notes=str(it.get("notes_summary", "")),
        )
        db.add(row)
        existing.add((sym, trig_date))
        added += 1

    if added > 0:
        db.commit()
    return added


def refresh_open_smc_trades(db: Session, stock_dfs: Dict[str, pd.DataFrame]) -> int:
    """Update OPEN Prime SMC paper trades with latest forward OHLCV bars."""
    open_rows = db.query(SMCPaperTrade).filter(SMCPaperTrade.outcome_status == "OPEN").all()
    updated = 0
    for row in open_rows:
        df = stock_dfs.get(row.symbol)
        if df is None or df.empty or "date" not in df.columns:
            continue
        df = df.reset_index(drop=True)
        matches = df.index[df["date"].astype(str) == str(row.trigger_date)].tolist()
        if not matches:
            continue
        t_idx = int(matches[0])
        if t_idx >= len(df) - 1:
            continue

        out = evaluate_forward_outcome(df, t_idx, float(row.entry_price), float(row.stop_loss), horizon=20)
        peak_pct, latest_c, _ = _calc_peak_and_latest(df, t_idx, float(row.entry_price))

        row.bars_tracked = int(out["bars_tracked"])
        row.outcome_status = str(out["outcome_status"])
        row.is_win = out["is_win"]
        row.realized_r = round(float(out["realized_r"]), 2)
        row.return_pct = round(float(out["return_pct"]), 2)
        row.peak_pct = round(peak_pct, 2)
        row.moved_1pct = bool(peak_pct > 1.0)
        row.latest_close = round(latest_c, 2)
        updated += 1

    if updated > 0:
        db.commit()
    return updated


def backfill_prime_smc_history(
    db: Session,
    stock_dfs: Dict[str, pd.DataFrame],
    nifty_df: pd.DataFrame,
    universe_meta: Dict[str, Dict[str, Any]],
) -> int:
    """
    Walk back through trailing cached OHLCV bars across Nifty 500 to evaluate
    historical Prime SMC suggestions (10-bar cooldown per symbol, zero lookahead).
    """
    existing = {
        (r.symbol, r.trigger_date)
        for r in db.query(SMCPaperTrade.symbol, SMCPaperTrade.trigger_date).all()
    }

    added = 0
    for sym, raw_df in stock_dfs.items():
        if raw_df is None or len(raw_df) < 80:
            continue
        meta = universe_meta.get(
            sym,
            {"symbol": sym, "name": sym, "sector": "NSE Equity", "surveillance": "CLEAN"},
        )
        if meta.get("surveillance", "CLEAN") != "CLEAN":
            continue

        df = enrich_indicators(raw_df, nifty_df).reset_index(drop=True)
        n = len(df)
        last_taken_idx = -999

        # Scan historical bars up to n - 2 (leaving at least 1 bar forward)
        for idx in range(65, n - 1, 2):
            if idx - last_taken_idx < 10:
                continue

            cur = df.iloc[idx]
            close = float(cur["close"])
            open_p = float(cur["open"])
            ema50 = float(cur["ema_50"])
            ema200 = float(cur["ema_200"])
            vol_ratio = float(cur["vol_ratio"])
            avg_turn_cr = float(cur["avg_turnover_20d_cr"])

            # Exact Prime SMC eligibility criteria
            if close < 50.0 or avg_turn_cr < 10.0 or close < ema50 or ema50 < ema200 * 0.95:
                continue
            if vol_ratio < 1.4:
                continue

            hpz = compute_smc_fib_hpz(df, idx, ref_price=close)
            hpz_score = float(hpz.get("hpz_score", 0.0))
            if hpz_score < 68.0:
                continue

            win = df.iloc[max(0, idx - 30) : idx + 1].reset_index(drop=True)
            fvg = _detect_bullish_fvg(win)
            sweep_low = _detect_liquidity_sweep(win)
            has_ob = hpz.get("ob_low") is not None and hpz.get("ob_high") is not None
            close_pos = float(cur["close_pos"])

            if sweep_low is not None and (close > open_p or close_pos >= 0.55):
                pattern = "Liquidity Sweep + Reclaim"
            elif fvg is not None and has_ob:
                pattern = "FVG + Order Block"
            else:
                pattern = "OB + Fib HPZ"

            trig_date = str(cur["date"])
            if (sym, trig_date) in existing:
                last_taken_idx = idx
                continue

            atr_14 = max(float(cur["atr_14"]), close * 0.008)
            struct_anchor = sweep_low or hpz.get("ob_low") or (close - 1.5 * atr_14)
            stop_loss = max(1.0, round(min(float(struct_anchor) * 0.995, close - 1.5 * atr_14, close * 0.95), 2))
            risk = max(close - stop_loss, close * 0.01)
            target_1 = round(close + 2.0 * risk, 2)
            target_2 = round(close + 3.0 * risk, 2)
            qty = _calc_order_qty(close, stop_loss)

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

            out = evaluate_forward_outcome(df, idx, close, stop_loss, horizon=20)
            peak_pct, latest_c, _ = _calc_peak_and_latest(df, idx, close)

            row = SMCPaperTrade(
                symbol=sym,
                name=str(meta.get("name", sym)),
                sector=str(meta.get("sector", "NSE Equity")),
                trigger_date=trig_date,
                smc_pattern=pattern,
                smc_grade="Prime SMC",
                smc_score=smc_score,
                hpz_score=round(hpz_score, 2),
                entry_price=round(close, 2),
                stop_loss=stop_loss,
                target_1=target_1,
                target_2=target_2,
                quantity=qty,
                source="historical_backfill",
                outcome_status=str(out["outcome_status"]),
                is_win=out["is_win"],
                realized_r=round(float(out["realized_r"]), 2),
                return_pct=round(float(out["return_pct"]), 2),
                peak_pct=round(peak_pct, 2),
                moved_1pct=bool(peak_pct > 1.0),
                bars_tracked=int(out["bars_tracked"]),
                latest_close=round(latest_c, 2),
                notes=str(hpz.get("summary", "")),
            )
            db.add(row)
            existing.add((sym, trig_date))
            last_taken_idx = idx
            added += 1

    if added > 0:
        db.commit()
    return added


def build_smc_projection_summary(db: Session) -> Dict[str, Any]:
    """Aggregate win rate, > +1% move ratio, R expectancy, and pattern breakdown for SMCPaperTrade."""
    rows = (
        db.query(SMCPaperTrade)
        .order_by(SMCPaperTrade.trigger_date.desc(), SMCPaperTrade.smc_score.desc())
        .all()
    )

    total = len(rows)
    live_rows = [r for r in rows if r.source == "live_auto"]
    backfill_rows = [r for r in rows if r.source != "live_auto"]
    open_rows = [r for r in rows if r.outcome_status == "OPEN"]
    closed_rows = [r for r in rows if r.outcome_status != "OPEN"]

    wins = [r for r in closed_rows if r.is_win]
    win_rate_pct = (len(wins) / len(closed_rows) * 100.0) if closed_rows else 0.0

    tracked_post = [r for r in rows if r.bars_tracked > 0]
    moved_1pct_cnt = sum(1 for r in tracked_post if r.moved_1pct)
    moved_1pct_rate = (moved_1pct_cnt / len(tracked_post) * 100.0) if tracked_post else 0.0

    t1_cnt = sum(1 for r in closed_rows if r.outcome_status == "WIN_T1")
    partial_cnt = sum(1 for r in closed_rows if r.outcome_status == "PARTIAL_1R_BE")
    sl_cnt = sum(1 for r in closed_rows if r.outcome_status == "LOSS_SL")
    time_cnt = sum(1 for r in closed_rows if r.outcome_status == "TIME_EXIT")

    avg_r = (sum(float(r.realized_r) for r in closed_rows) / len(closed_rows)) if closed_rows else 0.0
    pos_r = sum(float(r.realized_r) for r in closed_rows if r.realized_r > 0)
    neg_r = abs(sum(float(r.realized_r) for r in closed_rows if r.realized_r < 0))
    profit_factor = (pos_r / neg_r) if neg_r > 0 else (pos_r if pos_r > 0 else 0.0)
    avg_peak = (sum(float(r.peak_pct) for r in tracked_post) / len(tracked_post)) if tracked_post else 0.0

    # Pattern breakdown
    by_pattern_map: Dict[str, List[SMCPaperTrade]] = {}
    for r in rows:
        by_pattern_map.setdefault(r.smc_pattern, []).append(r)

    by_pattern = []
    for pat, grp in sorted(by_pattern_map.items(), key=lambda kv: len(kv[1]), reverse=True):
        g_closed = [x for x in grp if x.outcome_status != "OPEN"]
        g_wins = [x for x in g_closed if x.is_win]
        g_post = [x for x in grp if x.bars_tracked > 0]
        g_1p = sum(1 for x in g_post if x.moved_1pct)
        by_pattern.append(
            {
                "pattern": pat,
                "total": len(grp),
                "closed": len(g_closed),
                "wins": len(g_wins),
                "win_rate_pct": round((len(g_wins) / len(g_closed) * 100.0) if g_closed else 0.0, 2),
                "moved_1pct_rate_pct": round((g_1p / len(g_post) * 100.0) if g_post else 0.0, 2),
                "avg_r": round((sum(x.realized_r for x in g_closed) / len(g_closed)) if g_closed else 0.0, 2),
                "t1_hits": sum(1 for x in g_closed if x.outcome_status == "WIN_T1"),
                "sl_hits": sum(1 for x in g_closed if x.outcome_status == "LOSS_SL"),
            }
        )

    trades_out = [
        {
            "id": r.id,
            "symbol": r.symbol,
            "name": r.name,
            "sector": r.sector,
            "trigger_date": r.trigger_date,
            "smc_pattern": r.smc_pattern,
            "smc_score": round(float(r.smc_score), 2),
            "hpz_score": round(float(r.hpz_score), 2),
            "entry_price": round(float(r.entry_price), 2),
            "stop_loss": round(float(r.stop_loss), 2),
            "target_1": round(float(r.target_1), 2),
            "target_2": round(float(r.target_2), 2),
            "quantity": int(r.quantity),
            "source": r.source,
            "outcome_status": r.outcome_status,
            "is_win": r.is_win,
            "realized_r": round(float(r.realized_r), 2),
            "return_pct": round(float(r.return_pct), 2),
            "peak_pct": round(float(r.peak_pct), 2),
            "moved_1pct": bool(r.moved_1pct),
            "bars_tracked": int(r.bars_tracked),
            "latest_close": round(float(r.latest_close), 2),
            "notes": r.notes,
        }
        for r in rows
    ]

    return {
        "total_trades": total,
        "live_auto_count": len(live_rows),
        "backfill_count": len(backfill_rows),
        "open_count": len(open_rows),
        "closed_count": len(closed_rows),
        "win_count": len(wins),
        "win_rate_pct": round(win_rate_pct, 2),
        "tracked_post_count": len(tracked_post),
        "moved_1pct_count": moved_1pct_cnt,
        "moved_1pct_rate_pct": round(moved_1pct_rate, 2),
        "t1_win_count": t1_cnt,
        "partial_be_count": partial_cnt,
        "sl_loss_count": sl_cnt,
        "time_exit_count": time_cnt,
        "avg_realized_r": round(avg_r, 2),
        "profit_factor": round(profit_factor, 2),
        "avg_peak_pct": round(avg_peak, 2),
        "by_pattern": by_pattern,
        "trades": trades_out,
    }
