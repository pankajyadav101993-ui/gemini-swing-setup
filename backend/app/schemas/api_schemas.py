"""Pydantic schemas and 2-decimal serialization helpers."""

from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


def round_nested_floats(value: Any) -> Any:
    """Recursively round all floating-point numbers to 2 decimal places."""
    if isinstance(value, float):
        return round(value, 2)
    if isinstance(value, dict):
        return {k: round_nested_floats(v) for k, v in value.items()}
    if isinstance(value, list):
        return [round_nested_floats(v) for v in value]
    return value


class MarketRegimeResponse(BaseModel):
    regime: str
    nifty_close: float
    nifty_change: float
    nifty_change_pct: float
    nifty_ema20: float
    nifty_ema50: float
    india_vix: float
    vix_change_pct: float
    advances: int
    declines: int
    advance_decline_ratio: float
    data_mode: str
    synced_at_ist: str
    regime_notes: str
    total_scanned: int
    qualified_count: int
    trap_count: int
    high_conviction_count: int = 0
    watch_count: int = 0
    fresh_t0_count: int = 0
    confirmed_follow_through_count: int = 0
    hmm_regime: Optional[str] = None
    hmm_probs: Optional[Dict[str, float]] = None
    garch_vol_annualized_pct: Optional[float] = None
    suggested_size_mult: Optional[float] = None


class GateAuditItem(BaseModel):
    gate_number: int
    gate_name: str
    rule_summary: str
    status: str  # PASS | WARN | FAIL
    metric_label: str
    reason: str


class ScoreBreakdown(BaseModel):
    candle_quality: float
    volume_delivery: float
    follow_through_tightness: float
    relative_strength: float
    overhead_clearance: float
    momentum_health: float


class EventRiskInfo(BaseModel):
    has_risk: bool = False
    event_title: Optional[str] = None
    days_away: Optional[int] = None
    event_date: Optional[str] = None


class SetupItem(BaseModel):
    symbol: str
    name: str
    sector: str
    universe_tier: str
    strategy_code: str
    strategy_label: str
    signal_age_days: int
    age_badge: str
    age_status: str
    confirmation_status: str
    classification: str
    quality_score: float
    score_breakdown: ScoreBreakdown
    close: float
    prev_close: float
    change_pct: float
    volume: float
    avg_volume_20d: float
    volume_ratio: float
    delivery_pct: float
    avg_delivery_pct_20d: float
    delivery_ratio: float
    avg_turnover_cr: float
    rsi_14: float
    atr_14: float
    rs_vs_nifty_20d: float
    rs_vs_nifty_60d: float
    rs_rating: float
    pct_from_52w_high: float
    pivot: float
    entry_zone_low: float
    entry_zone_high: float
    stop_loss: float
    risk_pct: float
    target_1: float
    target_1_pct: float
    target_2: float
    target_2_pct: float
    rr_ratio: float
    extension_atr: float
    extension_pct: float
    candle_close_pos: float
    upper_wick_pct: float
    overhead_resistance: float
    overhead_clearance_rr: float
    event_risk: EventRiskInfo
    is_qualified: bool
    primary_trap_type: Optional[str] = None
    rejection_reasons: List[str] = Field(default_factory=list)
    gates: List[GateAuditItem] = Field(default_factory=list)
    trigger_date: str
    latest_date: str
    notes_summary: str = ""


class ScanTriggerRequest(BaseModel):
    mode: str = "live"


class MLTrainRequest(BaseModel):
    horizon_days: int = Field(default=20, ge=5, le=40)


class WatchlistCreateRequest(BaseModel):
    symbol: str
    name: Optional[str] = ""
    sector: Optional[str] = ""
    strategy_label: Optional[str] = ""
    strategy_logic: Optional[str] = ""
    selection_reason: Optional[str] = ""
    validity_snapshot: Optional[str] = ""
    status: str = "watching"
    notes: str = ""
    entry_price: Optional[float] = None
    stop_loss: Optional[float] = None
    target_1: Optional[float] = None
    target_2: Optional[float] = None
    exit_price: Optional[float] = None
    quantity: int = 0

    @field_validator("symbol")
    @classmethod
    def clean_symbol(cls, v: str) -> str:
        return v.strip().upper().replace(".NS", "")


class PortfolioExecuteRequest(BaseModel):
    symbol: str
    entry_price: float = Field(..., gt=0)
    stop_loss: float = Field(..., gt=0)
    target_1: Optional[float] = None
    target_2: Optional[float] = None
    quantity: int = Field(..., ge=1)
    notes: str = ""
    strategy_label: Optional[str] = ""
    strategy_logic: Optional[str] = ""
    selection_reason: Optional[str] = ""
    validity_snapshot: Optional[str] = ""

    @field_validator("symbol")
    @classmethod
    def clean_symbol(cls, v: str) -> str:
        return v.strip().upper().replace(".NS", "")


class WatchlistUpdateRequest(BaseModel):
    status: Optional[str] = None
    notes: Optional[str] = None
    entry_price: Optional[float] = None
    stop_loss: Optional[float] = None
    target_1: Optional[float] = None
    target_2: Optional[float] = None
    exit_price: Optional[float] = None
    quantity: Optional[int] = None


class WatchlistItemResponse(BaseModel):
    id: int
    symbol: str
    name: str
    sector: str
    strategy_label: str
    status: str
    notes: str
    entry_price: Optional[float]
    stop_loss: Optional[float]
    target_1: Optional[float]
    target_2: Optional[float]
    exit_price: Optional[float]
    quantity: int
    pnl_inr: float
    r_multiple: float
    current_price: Optional[float] = None
    created_at: datetime
    updated_at: datetime


class ScannerConfigSchema(BaseModel):
    universe: str = "Nifty 500"
    custom_tickers: str = ""
    min_avg_turnover_cr: float = 10.0
    min_price: float = 50.0
    max_signal_age: int = Field(default=3, ge=1, le=5)
    min_volume_mult: float = 1.5
    min_delivery_pct: float = 35.0
    max_upper_wick_pct: float = 35.0
    rsi_min: float = 55.0
    rsi_max: float = 72.0
    max_extension_atr: float = 1.5
    max_extension_pct: float = 5.0
