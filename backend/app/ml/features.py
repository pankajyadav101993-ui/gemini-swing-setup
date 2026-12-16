"""Shared ML feature extraction schema for training and live setup inference."""

from typing import Any, Dict, List
import numpy as np

FEATURE_COLUMNS: List[str] = [
    "candle_close_pos",
    "upper_wick_pct",
    "volume_ratio",
    "delivery_pct",
    "delivery_ratio",
    "rsi_14",
    "rs_vs_nifty_20d",
    "rs_vs_nifty_60d",
    "pct_from_52w_high",
    "extension_atr",
    "extension_pct",
    "overhead_clearance_rr",
    "bb_width_pct_6m",
    "risk_pct",
    "regime_bullish",
    "regime_choppy",
    "strat_vcp",
    "strat_ema",
    "strat_rs",
    "strat_smc",
    "hpz_score",
]

FEATURE_LABELS: Dict[str, Dict[str, str]] = {
    "candle_close_pos": {"label": "Closing Range Position (%)", "pillar": "candle_quality"},
    "upper_wick_pct": {"label": "Upper Wick Rejection (%)", "pillar": "candle_quality"},
    "volume_ratio": {"label": "Volume Expansion (x 20-DMA)", "pillar": "volume_delivery"},
    "delivery_pct": {"label": "NSE Delivery (%)", "pillar": "volume_delivery"},
    "delivery_ratio": {"label": "Delivery vs 20D Avg", "pillar": "volume_delivery"},
    "rsi_14": {"label": "RSI(14) Momentum", "pillar": "momentum_health"},
    "rs_vs_nifty_20d": {"label": "20D RS vs Nifty 50 (%)", "pillar": "relative_strength"},
    "rs_vs_nifty_60d": {"label": "60D RS vs Nifty 50 (%)", "pillar": "relative_strength"},
    "pct_from_52w_high": {"label": "Distance from 52W High (%)", "pillar": "relative_strength"},
    "extension_atr": {"label": "Extension Above Pivot (x ATR)", "pillar": "follow_through_tightness"},
    "extension_pct": {"label": "Extension Above Pivot (%)", "pillar": "follow_through_tightness"},
    "overhead_clearance_rr": {"label": "Overhead Clearance (x SL)", "pillar": "overhead_clearance"},
    "bb_width_pct_6m": {"label": "6M Bollinger Width Percentile", "pillar": "follow_through_tightness"},
    "risk_pct": {"label": "Stop-Loss Risk (%)", "pillar": "overhead_clearance"},
    "regime_bullish": {"label": "Market Regime: Bullish", "pillar": "momentum_health"},
    "regime_choppy": {"label": "Market Regime: Choppy", "pillar": "momentum_health"},
    "strat_vcp": {"label": "Strategy: VCP Breakout", "pillar": "follow_through_tightness"},
    "strat_ema": {"label": "Strategy: EMA Pullback", "pillar": "follow_through_tightness"},
    "strat_rs": {"label": "Strategy: RS Momentum", "pillar": "relative_strength"},
    "strat_smc": {"label": "Strategy: SMC + Fib HPZ", "pillar": "candle_quality"},
    "hpz_score": {"label": "SMC + Fib HPZ Confluence", "pillar": "overhead_clearance"},
}


def extract_feature_dict(
    setup: Dict[str, Any],
    market_regime: str = "Bullish",
    bb_width_pct_6m: float = 40.0,
) -> Dict[str, float]:
    strat = str(setup.get("strategy_code", "VCP_BREAKOUT"))
    reg = str(market_regime or "Bullish")
    return {
        "candle_close_pos": float(setup.get("candle_close_pos", 50.0)),
        "upper_wick_pct": float(setup.get("upper_wick_pct", 20.0)),
        "volume_ratio": float(setup.get("volume_ratio", 1.0)),
        "delivery_pct": float(setup.get("delivery_pct", 45.0)),
        "delivery_ratio": float(setup.get("delivery_ratio", 1.0)),
        "rsi_14": float(setup.get("rsi_14", 60.0)),
        "rs_vs_nifty_20d": float(setup.get("rs_vs_nifty_20d", 0.0)),
        "rs_vs_nifty_60d": float(setup.get("rs_vs_nifty_60d", 0.0)),
        "pct_from_52w_high": float(setup.get("pct_from_52w_high", 10.0)),
        "extension_atr": float(setup.get("extension_atr", 0.5)),
        "extension_pct": float(setup.get("extension_pct", 1.5)),
        "overhead_clearance_rr": float(setup.get("overhead_clearance_rr", 2.5)),
        "bb_width_pct_6m": float(bb_width_pct_6m),
        "risk_pct": float(setup.get("risk_pct", 3.0)),
        "regime_bullish": 1.0 if reg == "Bullish" else 0.0,
        "regime_choppy": 1.0 if reg == "Choppy" else 0.0,
        "strat_vcp": 1.0 if strat == "VCP_BREAKOUT" else 0.0,
        "strat_ema": 1.0 if strat == "EMA_PULLBACK" else 0.0,
        "strat_rs": 1.0 if strat == "RS_MOMENTUM" else 0.0,
        "strat_smc": 1.0 if strat == "SMC_FIB_HPZ" else 0.0,
        "hpz_score": float((setup.get("hpz") or {}).get("hpz_score", setup.get("hpz_score", 0.0))),
    }


def vectorize_feature_dicts(feature_dicts: List[Dict[str, float]]) -> np.ndarray:
    rows = []
    for fd in feature_dicts:
        row = [
            float(np.clip(fd.get("candle_close_pos", 50.0), 0.0, 100.0)),
            float(np.clip(fd.get("upper_wick_pct", 20.0), 0.0, 100.0)),
            float(np.clip(fd.get("volume_ratio", 1.0), 0.0, 10.0)),
            float(np.clip(fd.get("delivery_pct", 45.0), 0.0, 100.0)),
            float(np.clip(fd.get("delivery_ratio", 1.0), 0.1, 4.0)),
            float(np.clip(fd.get("rsi_14", 60.0), 10.0, 95.0)),
            float(np.clip(fd.get("rs_vs_nifty_20d", 0.0), -30.0, 40.0)),
            float(np.clip(fd.get("rs_vs_nifty_60d", 0.0), -40.0, 60.0)),
            float(np.clip(fd.get("pct_from_52w_high", 10.0), 0.0, 50.0)),
            float(np.clip(fd.get("extension_atr", 0.5), 0.0, 4.0)),
            float(np.clip(fd.get("extension_pct", 1.5), 0.0, 15.0)),
            float(np.clip(fd.get("overhead_clearance_rr", 2.5), 0.0, 6.0)),
            float(np.clip(fd.get("bb_width_pct_6m", 40.0), 0.0, 100.0)),
            float(np.clip(fd.get("risk_pct", 3.0), 0.5, 12.0)),
            1.0 if float(fd.get("regime_bullish", 0.0)) > 0.5 else 0.0,
            1.0 if float(fd.get("regime_choppy", 0.0)) > 0.5 else 0.0,
            1.0 if float(fd.get("strat_vcp", 0.0)) > 0.5 else 0.0,
            1.0 if float(fd.get("strat_ema", 0.0)) > 0.5 else 0.0,
            1.0 if float(fd.get("strat_rs", 0.0)) > 0.5 else 0.0,
            1.0 if float(fd.get("strat_smc", 0.0)) > 0.5 else 0.0,
            float(np.clip(fd.get("hpz_score", 0.0), 0.0, 100.0)),
        ]
        rows.append(row)
    arr = np.asarray(rows, dtype=float)
    return np.nan_to_num(arr, nan=0.0, posinf=10.0, neginf=-10.0)
