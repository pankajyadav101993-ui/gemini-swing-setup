"""Vectorized technical indicators, RS metrics, and pattern detectors."""

from typing import Optional, Tuple
import numpy as np
import pandas as pd


def compute_ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def compute_sma(series: pd.Series, window: int) -> pd.Series:
    return series.rolling(window=window, min_periods=min(window, 20)).mean()


def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    close = df["close"].astype(float)
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / period, adjust=False).mean()


def compute_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.astype(float).diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.fillna(50.0)


def compute_bollinger_width(close: pd.Series, window: int = 20, num_std: float = 2.0) -> pd.Series:
    sma = close.rolling(window=window, min_periods=window).mean()
    std = close.rolling(window=window, min_periods=window).std(ddof=0)
    width = (2.0 * num_std * std) / sma.replace(0.0, np.nan)
    return width.bfill().fillna(0.05)


def rolling_percentile_rank(series: pd.Series, window: int = 126) -> pd.Series:
    """Compute percentile rank (0-100) of current value within trailing window."""
    def _pct(arr: np.ndarray) -> float:
        if len(arr) < 2:
            return 50.0
        cur = arr[-1]
        return float(np.sum(arr <= cur) / len(arr) * 100.0)

    return series.rolling(window=window, min_periods=min(20, window)).apply(_pct, raw=True).fillna(50.0)


def enrich_indicators(df: pd.DataFrame, nifty_df: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """Return copy of OHLCV DataFrame enriched with all swing & anti-trap indicators."""
    out = df.copy()
    for col in ["open", "high", "low", "close", "volume"]:
        out[col] = out[col].astype(float)
    if "delivery_pct" not in out.columns:
        out["delivery_pct"] = 45.0
    out["delivery_pct"] = out["delivery_pct"].astype(float)

    out["ema_10"] = compute_ema(out["close"], 10)
    out["ema_20"] = compute_ema(out["close"], 20)
    out["ema_50"] = compute_ema(out["close"], 50)
    out["ema_150"] = compute_ema(out["close"], 150)
    out["ema_200"] = compute_ema(out["close"], 200)
    out["sma_200"] = compute_sma(out["close"], 200)

    out["atr_14"] = compute_atr(out, 14)
    out["rsi_14"] = compute_rsi(out["close"], 14)
    out["bb_width"] = compute_bollinger_width(out["close"], 20, 2.0)
    out["bb_width_pct_6m"] = rolling_percentile_rank(out["bb_width"], 126)

    # Prior 20-session baselines so breakout bar volume doesn't dilute its own surge multiple
    out["vol_20dma"] = out["volume"].shift(1).rolling(20, min_periods=5).mean().bfill()
    out["vol_ratio"] = out["volume"] / out["vol_20dma"].replace(0.0, np.nan)
    out["vol_ratio"] = out["vol_ratio"].fillna(1.0)

    out["deliv_20dma"] = out["delivery_pct"].shift(1).rolling(20, min_periods=5).mean().bfill()
    out["deliv_ratio"] = out["delivery_pct"] / out["deliv_20dma"].replace(0.0, np.nan)
    out["deliv_ratio"] = out["deliv_ratio"].fillna(1.0)

    # 20-day Average Daily Turnover in INR Crores (1 Cr = 1e7)
    out["turnover_cr"] = (out["close"] * out["volume"]) / 1e7
    out["avg_turnover_20d_cr"] = out["turnover_cr"].rolling(20, min_periods=5).mean().bfill()

    # 52-week high (up to 252 trading sessions)
    out["high_52w"] = out["high"].rolling(252, min_periods=20).max()
    out["pct_from_52w_high"] = ((out["high_52w"] - out["close"]) / out["high_52w"].replace(0.0, np.nan) * 100.0).clip(lower=0.0)

    # Candle geometry
    bar_range = (out["high"] - out["low"]).replace(0.0, np.nan)
    out["close_pos"] = ((out["close"] - out["low"]) / bar_range).fillna(0.5).clip(0.0, 1.0)
    top_body = np.maximum(out["open"], out["close"])
    out["upper_wick_pct"] = (((out["high"] - top_body) / bar_range) * 100.0).fillna(0.0).clip(0.0, 100.0)

    # Stock returns
    out["ret_20d"] = (out["close"] / out["close"].shift(20) - 1.0) * 100.0
    out["ret_60d"] = (out["close"] / out["close"].shift(60) - 1.0) * 100.0

    # Relative strength vs Nifty 50
    if nifty_df is not None and not nifty_df.empty:
        nifty_aligned = nifty_df.set_index("date")["close"].reindex(out["date"]).ffill().bfill()
        nifty_vals = nifty_aligned.values.astype(float)
        out["nifty_close"] = nifty_vals
        out["rs_ratio"] = out["close"] / pd.Series(nifty_vals, index=out.index).replace(0.0, np.nan)
        out["rs_ratio_40d_high"] = out["rs_ratio"].rolling(40, min_periods=10).max()
        nifty_s = pd.Series(nifty_vals, index=out.index)
        out["nifty_ret_20d"] = (nifty_s / nifty_s.shift(20) - 1.0) * 100.0
        out["nifty_ret_60d"] = (nifty_s / nifty_s.shift(60) - 1.0) * 100.0
        out["rs_vs_nifty_20d"] = (out["ret_20d"] - out["nifty_ret_20d"]).fillna(0.0)
        out["rs_vs_nifty_60d"] = (out["ret_60d"] - out["nifty_ret_60d"]).fillna(0.0)
    else:
        out["rs_ratio"] = 1.0
        out["rs_ratio_40d_high"] = 1.0
        out["rs_vs_nifty_20d"] = out["ret_20d"].fillna(0.0)
        out["rs_vs_nifty_60d"] = out["ret_60d"].fillna(0.0)

    return out


def detect_bearish_rsi_divergence(df: pd.DataFrame, idx: int, lookback: int = 30) -> Tuple[bool, str]:
    """
    Detect bearish RSI divergence over prior 15-30 bars ending at `idx`:
    Higher price peak paired with meaningfully lower RSI peak.
    """
    if idx < 15:
        return False, "Insufficient bars for divergence check"

    start = max(0, idx - lookback)
    window = df.iloc[start : idx + 1].reset_index(drop=True)
    n = len(window)
    if n < 15:
        return False, "Insufficient window"

    highs = window["high"].values
    rsis = window["rsi_14"].values

    # Find local price peaks in earlier segment [2 .. n-5] and recent segment [n-5 .. n-1]
    early_end = max(5, n - 5)
    early_slice_h = highs[:early_end]
    early_slice_r = rsis[:early_end]
    recent_slice_h = highs[early_end - 1 :]
    recent_slice_r = rsis[early_end - 1 :]

    early_peak_idx = int(np.argmax(early_slice_h))
    early_peak_price = float(early_slice_h[early_peak_idx])
    early_peak_rsi = float(np.max(early_slice_r[max(0, early_peak_idx - 1) : early_peak_idx + 2]))

    recent_peak_idx = int(np.argmax(recent_slice_h))
    recent_peak_price = float(recent_slice_h[recent_peak_idx])
    recent_peak_rsi = float(recent_slice_r[recent_peak_idx])

    # Bearish divergence: price pushed >= 0.8% higher while RSI dropped >= 6.0 points (below 72)
    if recent_peak_price >= early_peak_price * 1.008 and recent_peak_rsi <= early_peak_rsi - 6.0 and recent_peak_rsi < 72.0:
        return (
            True,
            f"Bearish divergence: price made higher high (₹{recent_peak_price:.2f} vs ₹{early_peak_price:.2f}) while RSI fell ({recent_peak_rsi:.1f} vs {early_peak_rsi:.1f})",
        )

    return False, "No bearish RSI divergence detected"


def detect_overhead_resistance(
    df: pd.DataFrame,
    trigger_idx: int,
    pivot: float,
    current_close: float,
) -> Optional[float]:
    """
    Find nearest significant overhead resistance (6-month swing high or 200 SMA)
    strictly above pivot/current price.
    """
    candidates = []
    lookback_start = max(0, trigger_idx - 126)
    # Exclude the immediate base/pivot formation right before the trigger
    search_end = max(lookback_start, trigger_idx - 8)
    if search_end - lookback_start >= 10:
        hist = df.iloc[lookback_start:search_end]
        highs = hist["high"].values
        for i in range(2, len(highs) - 2):
            if highs[i] >= highs[i - 1] and highs[i] >= highs[i - 2] and highs[i] >= highs[i + 1] and highs[i] >= highs[i + 2]:
                lvl = float(highs[i])
                if lvl > max(pivot, current_close) * 1.005:
                    candidates.append(lvl)
        # Also include overall 6M high if above current close
        max_6m = float(hist["high"].max())
        if max_6m > max(pivot, current_close) * 1.005:
            candidates.append(max_6m)

    sma200 = float(df.iloc[-1].get("sma_200", 0.0) or 0.0)
    if sma200 > max(pivot, current_close) * 1.01:
        candidates.append(sma200)

    if not candidates:
        return None
    return min(candidates)


def count_circuit_locks(df: pd.DataFrame, lookback: int = 20) -> int:
    """Count probable 2%/5% circuit-limit lock days in the trailing `lookback` sessions."""
    sub = df.tail(lookback + 1).reset_index(drop=True)
    if len(sub) < 3:
        return 0
    locks = 0
    for i in range(1, len(sub)):
        prev_c = float(sub.loc[i - 1, "close"])
        c = float(sub.loc[i, "close"])
        h = float(sub.loc[i, "high"])
        l = float(sub.loc[i, "low"])
        if prev_c <= 0 or c <= 0:
            continue
        ret = abs(c - prev_c) / prev_c
        intraday_range = (h - l) / c
        # Locked session: tight intraday range (<0.3%) after a >=1.9% or >=4.7% limit move
        if intraday_range <= 0.003 and (0.0185 <= ret <= 0.022 or ret >= 0.047):
            locks += 1
    return locks
