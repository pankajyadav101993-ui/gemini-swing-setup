"""SQLAlchemy ORM models for Gemini Swing Setup."""

from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ScanRun(Base):
    """Stores metadata and market regime snapshot for a completed scan."""

    __tablename__ = "scan_runs"

    id = Column(Integer, primary_key=True, index=True)
    data_mode = Column(String(32), nullable=False, default="Live NSE EOD")
    synced_at_ist = Column(String(64), nullable=False)
    universe = Column(String(64), nullable=False, default="Nifty 500")
    regime = Column(String(24), nullable=False, default="Bullish")
    nifty_close = Column(Float, nullable=False, default=0.0)
    nifty_change = Column(Float, nullable=False, default=0.0)
    nifty_change_pct = Column(Float, nullable=False, default=0.0)
    nifty_ema20 = Column(Float, nullable=False, default=0.0)
    nifty_ema50 = Column(Float, nullable=False, default=0.0)
    india_vix = Column(Float, nullable=False, default=13.5)
    vix_change_pct = Column(Float, nullable=False, default=0.0)
    advances = Column(Integer, nullable=False, default=0)
    declines = Column(Integer, nullable=False, default=0)
    advance_decline_ratio = Column(Float, nullable=False, default=1.0)
    regime_notes = Column(Text, nullable=False, default="")
    total_scanned = Column(Integer, nullable=False, default=0)
    qualified_count = Column(Integer, nullable=False, default=0)
    trap_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=utc_now, nullable=False)


class ScanResult(Base):
    """Stores individual stock evaluation rows from the latest scan run."""

    __tablename__ = "scan_results"

    id = Column(Integer, primary_key=True, index=True)
    scan_run_id = Column(Integer, nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    name = Column(String(128), nullable=False)
    sector = Column(String(64), nullable=False)
    universe_tier = Column(String(32), nullable=False, default="Nifty 500")
    strategy_code = Column(String(32), nullable=False)
    strategy_label = Column(String(64), nullable=False)
    signal_age_days = Column(Integer, nullable=False)
    age_badge = Column(String(16), nullable=False)
    age_status = Column(String(32), nullable=False)
    confirmation_status = Column(String(32), nullable=False)
    classification = Column(String(32), nullable=False)
    quality_score = Column(Float, nullable=False)
    is_qualified = Column(Boolean, nullable=False, default=False, index=True)
    close = Column(Float, nullable=False)
    change_pct = Column(Float, nullable=False)
    volume_ratio = Column(Float, nullable=False)
    delivery_pct = Column(Float, nullable=False)
    rsi_14 = Column(Float, nullable=False)
    rs_vs_nifty_20d = Column(Float, nullable=False)
    pivot = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    target_1 = Column(Float, nullable=False)
    target_2 = Column(Float, nullable=False)
    primary_trap_type = Column(String(64), nullable=True)
    payload_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)


class WatchlistItem(Base):
    """Stores user watchlist picks and swing trade journal positions."""

    __tablename__ = "watchlist_items"

    id = Column(Integer, primary_key=True, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    name = Column(String(128), nullable=False, default="")
    sector = Column(String(64), nullable=False, default="")
    strategy_label = Column(String(64), nullable=False, default="")
    strategy_logic = Column(Text, nullable=False, default="")
    selection_reason = Column(Text, nullable=False, default="")
    validity_snapshot = Column(String(64), nullable=False, default="")
    status = Column(String(24), nullable=False, default="watching")  # watching | entered | closed
    notes = Column(Text, nullable=False, default="")
    entry_price = Column(Float, nullable=True)
    stop_loss = Column(Float, nullable=True)
    target_1 = Column(Float, nullable=True)
    target_2 = Column(Float, nullable=True)
    exit_price = Column(Float, nullable=True)
    quantity = Column(Integer, nullable=False, default=0)
    pnl_inr = Column(Float, nullable=False, default=0.0)
    r_multiple = Column(Float, nullable=False, default=0.0)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)


class ScannerConfig(Base):
    """Persisted configuration for screening and 7-gate anti-trap rules."""

    __tablename__ = "scanner_config"

    id = Column(Integer, primary_key=True, index=True)
    universe = Column(String(64), nullable=False, default="Nifty 500")
    custom_tickers = Column(Text, nullable=False, default="")
    min_avg_turnover_cr = Column(Float, nullable=False, default=10.0)
    min_price = Column(Float, nullable=False, default=50.0)
    max_signal_age = Column(Integer, nullable=False, default=3)
    min_volume_mult = Column(Float, nullable=False, default=2.0)
    min_delivery_pct = Column(Float, nullable=False, default=35.0)
    max_upper_wick_pct = Column(Float, nullable=False, default=18.0)
    rsi_min = Column(Float, nullable=False, default=58.0)
    rsi_max = Column(Float, nullable=False, default=66.0)
    max_extension_atr = Column(Float, nullable=False, default=1.5)
    max_extension_pct = Column(Float, nullable=False, default=5.0)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)


class SignalOutcome(Base):
    """Tracks historical and live scan setups alongside forward T+10/T+20 trade outcomes."""

    __tablename__ = "signal_outcomes"

    id = Column(Integer, primary_key=True, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    trigger_date = Column(String(16), nullable=False, index=True)
    strategy_code = Column(String(32), nullable=False, index=True)
    strategy_label = Column(String(64), nullable=False)
    signal_age_days = Column(Integer, nullable=False, default=0)
    market_regime = Column(String(24), nullable=False, default="Bullish")
    is_qualified = Column(Boolean, nullable=False, default=False, index=True)
    primary_trap_type = Column(String(64), nullable=True)
    quality_score = Column(Float, nullable=False, default=0.0)
    entry_ref = Column(Float, nullable=False, default=0.0)
    stop_loss = Column(Float, nullable=False, default=0.0)
    target_1 = Column(Float, nullable=False, default=0.0)
    target_2 = Column(Float, nullable=False, default=0.0)
    horizon_days = Column(Integer, nullable=False, default=20)
    bars_tracked = Column(Integer, nullable=False, default=0)
    outcome_status = Column(String(24), nullable=False, default="OPEN", index=True)  # OPEN | WIN_T1 | LOSS_SL | TIME_EXIT
    is_win = Column(Boolean, nullable=True)
    realized_r = Column(Float, nullable=False, default=0.0)
    return_pct = Column(Float, nullable=False, default=0.0)
    mfe_r = Column(Float, nullable=False, default=0.0)
    mae_r = Column(Float, nullable=False, default=0.0)
    features_json = Column(Text, nullable=False, default="{}")
    failed_gates_json = Column(Text, nullable=False, default="[]")
    source = Column(String(24), nullable=False, default="backfill")  # backfill | live_scan
    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)


class MLModelVersion(Base):
    """Stores trained walk-forward ML calibration models, OOS metrics, and guarded weights."""

    __tablename__ = "ml_model_versions"

    id = Column(Integer, primary_key=True, index=True)
    version_tag = Column(String(64), nullable=False, unique=True, index=True)
    horizon_days = Column(Integer, nullable=False, default=20)
    sample_count = Column(Integer, nullable=False, default=0)
    qualified_count = Column(Integer, nullable=False, default=0)
    trap_count = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=False, index=True)
    oos_win_rate = Column(Float, nullable=False, default=0.0)
    oos_expectancy_r = Column(Float, nullable=False, default=0.0)
    oos_profit_factor = Column(Float, nullable=False, default=0.0)
    oos_brier_score = Column(Float, nullable=False, default=0.25)
    baseline_win_rate = Column(Float, nullable=False, default=0.0)
    baseline_expectancy_r = Column(Float, nullable=False, default=0.0)
    trap_save_rate = Column(Float, nullable=False, default=0.0)
    feature_attribution_json = Column(Text, nullable=False, default="[]")
    strategy_regime_matrix_json = Column(Text, nullable=False, default="[]")
    gate_audit_json = Column(Text, nullable=False, default="[]")
    proposed_weights_json = Column(Text, nullable=False, default="{}")
    artifact_path = Column(String(256), nullable=False, default="")
    notes = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, default=utc_now, nullable=False)


class SMCPaperTrade(Base):
    """Auto-executed Prime SMC paper trades and backfilled Prime SMC projections."""

    __tablename__ = "smc_paper_trades"

    id = Column(Integer, primary_key=True, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    name = Column(String(128), nullable=False, default="")
    sector = Column(String(64), nullable=False, default="Unknown")
    trigger_date = Column(String(16), nullable=False, index=True)
    smc_pattern = Column(String(64), nullable=False, index=True)
    smc_grade = Column(String(32), nullable=False, default="Prime SMC")
    smc_score = Column(Float, nullable=False, default=0.0)
    hpz_score = Column(Float, nullable=False, default=0.0)
    entry_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    target_1 = Column(Float, nullable=False)
    target_2 = Column(Float, nullable=False)
    quantity = Column(Integer, nullable=False, default=1)
    source = Column(String(24), nullable=False, default="live_auto", index=True)  # live_auto | historical_backfill
    outcome_status = Column(String(24), nullable=False, default="OPEN", index=True)
    is_win = Column(Boolean, nullable=True)
    realized_r = Column(Float, nullable=False, default=0.0)
    return_pct = Column(Float, nullable=False, default=0.0)
    peak_pct = Column(Float, nullable=False, default=0.0)
    moved_1pct = Column(Boolean, nullable=False, default=False)
    bars_tracked = Column(Integer, nullable=False, default=0)
    latest_close = Column(Float, nullable=False, default=0.0)
    notes = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, default=utc_now, nullable=False)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)
