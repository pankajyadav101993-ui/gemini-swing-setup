"""Live NSE data fetcher using yfinance (.NS, ^NSEI, ^INDIAVIX) and NSE Bhavcopy delivery %."""

from datetime import datetime
import json
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import httpx
import pandas as pd
import yfinance as yf

from app.config import DATA_DIR

IST = ZoneInfo("Asia/Kolkata")
SYMBOLS_PATH = DATA_DIR / "nifty500_symbols.json"
BHAVCOPY_CACHE_PATH = DATA_DIR / "bhavcopy_cache.json"
OHLCV_CACHE_PATH = DATA_DIR / "ohlcv_live_cache.json"

NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/csv,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

# In-memory cache of the most recent live fetch for instant single-stock chart loading
_LATEST_LIVE_CACHE: Dict[str, Any] = {
    "nifty_df": None,
    "vix_df": None,
    "stock_dfs": {},
}


def format_ist_timestamp(dt: Optional[datetime] = None) -> str:
    now_ist = (dt or datetime.now(IST)).astimezone(IST)
    return f"Synced: {now_ist.strftime('%d %b %Y, %-I:%M %p')} IST"


def _is_nse_market_open() -> bool:
    now_ist = datetime.now(IST)
    if now_ist.weekday() >= 5:
        return False
    hhmm = now_ist.hour * 100 + now_ist.minute
    return 915 <= hhmm <= 1545


def load_symbol_universe(universe: str = "Nifty 500", custom_tickers: str = "") -> List[Dict[str, Any]]:
    with open(SYMBOLS_PATH, "r", encoding="utf-8") as f:
        catalog: List[Dict[str, Any]] = json.load(f)

    if universe == "Custom Ticker List" and custom_tickers.strip():
        wanted = {t.strip().upper().replace(".NS", "") for t in custom_tickers.split(",") if t.strip()}
        by_sym = {row["symbol"]: row for row in catalog}
        selected = []
        for sym in sorted(wanted):
            if sym in by_sym:
                selected.append(by_sym[sym])
            else:
                selected.append(
                    {
                        "symbol": sym,
                        "name": f"{sym} (NSE)",
                        "sector": "Custom",
                        "universe_tier": "Custom",
                        "surveillance": "CLEAN",
                    }
                )
        return selected

    if universe == "Nifty 50":
        return [s for s in catalog if s.get("universe_tier") == "Nifty 50"]
    if universe == "Nifty 200":
        return [s for s in catalog if s.get('universe_tier') in ("Nifty 50", "Nifty 200")]
    return catalog


def _fetch_single_yfinance(symbol: str, period: str = "1y") -> Optional[pd.DataFrame]:
    ticker = symbol if symbol.startswith("^") else f"{symbol}.NS"
    try:
        hist = yf.Ticker(ticker).history(period=period, interval="1d", auto_adjust=True)
        if hist is None or hist.empty or len(hist) < 60:
            return None
        hist = hist.reset_index()
        date_col = "Date" if "Date" in hist.columns else hist.columns[0]
        out = pd.DataFrame(
            {
                "date": pd.to_datetime(hist[date_col]).dt.strftime("%Y-%m-%d"),
                "open": hist["Open"].astype(float),
                "high": hist["High"].astype(float),
                "low": hist["Low"].astype(float),
                "close": hist["Close"].astype(float),
                "volume": hist["Volume"].fillna(0).astype(float),
            }
        )
        out = out[out["close"] > 0].dropna().reset_index(drop=True)
        return out if len(out) >= 60 else None
    except Exception:
        return None


def _download_chunk_yfinance(chunk_syms: List[str]) -> Dict[str, pd.DataFrame]:
    out_map: Dict[str, pd.DataFrame] = {}
    yf_tickers = [f"{s}.NS" for s in chunk_syms]
    try:
        batch = yf.download(
            tickers=yf_tickers,
            period="1y",
            interval="1d",
            group_by="ticker",
            auto_adjust=True,
            threads=True,
            progress=False,
            timeout=30,
        )
        if batch is None or batch.empty:
            return out_map

        for sym in chunk_syms:
            tk = f"{sym}.NS"
            try:
                sub = (
                    batch[tk]
                    if isinstance(batch.columns, pd.MultiIndex) and tk in batch.columns.get_level_values(0)
                    else None
                )
                if sub is None or sub.empty:
                    continue
                sub = sub.dropna(subset=["Close"]).reset_index()
                if len(sub) < 60:
                    continue
                date_col = "Date" if "Date" in sub.columns else sub.columns[0]
                out = pd.DataFrame(
                    {
                        "date": pd.to_datetime(sub[date_col]).dt.strftime("%Y-%m-%d"),
                        "open": sub["Open"].astype(float),
                        "high": sub["High"].astype(float),
                        "low": sub["Low"].astype(float),
                        "close": sub["Close"].astype(float),
                        "volume": sub["Volume"].fillna(0).astype(float),
                    }
                )
                out = out[out["close"] > 0].dropna().reset_index(drop=True)
                if len(out) >= 60:
                    out_map[sym] = out
            except Exception:
                continue
    except Exception:
        pass
    return out_map


def _load_bhavcopy_cache() -> Dict[str, Dict[str, float]]:
    if BHAVCOPY_CACHE_PATH.exists():
        try:
            with open(BHAVCOPY_CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def _save_bhavcopy_cache(cache: Dict[str, Dict[str, float]]) -> None:
    try:
        trimmed_keys = sorted(cache.keys())[-30:]
        trimmed = {k: cache[k] for k in trimmed_keys}
        BHAVCOPY_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(BHAVCOPY_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(trimmed, f)
    except Exception:
        pass


def _fetch_nse_delivery_history(trading_dates: List[str]) -> Dict[str, Dict[str, float]]:
    """
    Fetch real NSE security-wise delivery % CSVs for recent trading dates,
    persisting downloaded sessions to disk cache so repeated scans are fast.
    """
    cache = _load_bhavcopy_cache()
    recent_dates = trading_dates[-10:]
    missing_dates = [d for d in recent_dates if d not in cache]

    if missing_dates:
        try:
            with httpx.Client(headers=NSE_HEADERS, timeout=5.0, follow_redirects=True) as client:
                for d_iso in reversed(missing_dates):
                    dt = datetime.strptime(d_iso, "%Y-%m-%d")
                    date_str = dt.strftime("%d%m%Y")
                    url = f"https://archives.nseindia.com/products/content/sec_bhavdata_full_{date_str}.csv"
                    try:
                        resp = client.get(url)
                        if resp.status_code == 200 and "SYMBOL" in resp.text[:250]:
                            day_map: Dict[str, float] = {}
                            lines = resp.text.splitlines()
                            headers = [h.strip() for h in lines[0].split(",")]
                            if "SYMBOL" in headers and "DELIV_PER" in headers and "SERIES" in headers:
                                s_idx = headers.index("SYMBOL")
                                ser_idx = headers.index("SERIES")
                                d_idx = headers.index("DELIV_PER")
                                for line in lines[1:]:
                                    parts = [p.strip() for p in line.split(",")]
                                    if len(parts) <= max(s_idx, ser_idx, d_idx):
                                        continue
                                    if parts[ser_idx] == "EQ":
                                        try:
                                            day_map[parts[s_idx]] = float(parts[d_idx])
                                        except ValueError:
                                            continue
                            if day_map:
                                cache[d_iso] = day_map
                    except Exception:
                        continue
            _save_bhavcopy_cache(cache)
        except Exception:
            pass

    return cache


def _apply_real_delivery_series(sym: str, df: pd.DataFrame, bhav_by_date: Dict[str, Dict[str, float]]) -> pd.DataFrame:
    """Attach real NSE delivery percentages by date; anchor missing older bars cleanly to symbol's real mean."""
    sym_history = {
        dt: day_map[sym]
        for dt, day_map in bhav_by_date.items()
        if sym in day_map
    }
    if sym_history:
        mean_deliv = sum(sym_history.values()) / len(sym_history)
        df["delivery_pct"] = [
            float(sym_history.get(str(d), mean_deliv))
            for d in df["date"]
        ]
    else:
        df["delivery_pct"] = 45.0
    return df


def _load_eod_ohlcv_cache(latest_date: str, wanted_symbols: List[str]) -> Optional[Dict[str, pd.DataFrame]]:
    if _is_nse_market_open() or not OHLCV_CACHE_PATH.exists():
        return None
    try:
        with open(OHLCV_CACHE_PATH, "r", encoding="utf-8") as f:
            payload = json.load(f)
        if payload.get("latest_date") != latest_date:
            return None
        stocks_raw = payload.get("stocks", {})
        present = [s for s in wanted_symbols if s in stocks_raw]
        if len(present) < int(len(wanted_symbols) * 0.9):
            return None
        out = {}
        for sym in present:
            df = pd.DataFrame(stocks_raw[sym])
            if len(df) >= 60:
                out[sym] = df
        return out
    except Exception:
        return None


def _save_eod_ohlcv_cache(latest_date: str, stock_dfs: Dict[str, pd.DataFrame]) -> None:
    if _is_nse_market_open():
        return
    try:
        serializable = {
            sym: df[["date", "open", "high", "low", "close", "volume"]].to_dict(orient="records")
            for sym, df in stock_dfs.items()
        }
        OHLCV_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(OHLCV_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump({"latest_date": latest_date, "stocks": serializable}, f)
    except Exception:
        pass


def fetch_market_bundle(
    universe: str = "Nifty 500",
    custom_tickers: str = "",
) -> Tuple[str, Dict[str, pd.DataFrame], pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
    """
    Fetch live OHLCV (yfinance) + live NSE delivery % (Bhavcopy) for the configured universe.
    Uses chunked parallel downloads across all 500 NSE symbols.
    """
    symbols_meta = load_symbol_universe(universe, custom_tickers)
    wanted_symbols = [m["symbol"] for m in symbols_meta]

    # Fast in-memory hit for single-stock inspection if already fetched in this process
    if (
        universe == "Custom Ticker List"
        and len(wanted_symbols) == 1
        and wanted_symbols[0] in _LATEST_LIVE_CACHE.get("stock_dfs", {})
        and _LATEST_LIVE_CACHE.get("nifty_df") is not None
    ):
        sym = wanted_symbols[0]
        return (
            "Live NSE EOD",
            {sym: _LATEST_LIVE_CACHE["stock_dfs"][sym]},
            _LATEST_LIVE_CACHE["nifty_df"],
            _LATEST_LIVE_CACHE["vix_df"],
            {},
        )

    nifty_df = _fetch_single_yfinance("^NSEI")
    if nifty_df is None or nifty_df.empty:
        raise RuntimeError("Live Nifty 50 (^NSEI) data unavailable from Yahoo Finance.")

    vix_df = _fetch_single_yfinance("^INDIAVIX")
    if vix_df is None or vix_df.empty:
        vix_df = pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])

    latest_date = str(nifty_df["date"].iloc[-1])
    bhav_by_date = _fetch_nse_delivery_history([str(d) for d in nifty_df["date"].tolist()])
    stock_dfs: Dict[str, pd.DataFrame] = {}

    if len(wanted_symbols) <= 3:
        for sym in wanted_symbols:
            df = _fetch_single_yfinance(sym)
            if df is not None and not df.empty:
                stock_dfs[sym] = _apply_real_delivery_series(sym, df, bhav_by_date)
    else:
        cached_dfs = _load_eod_ohlcv_cache(latest_date, wanted_symbols)
        if cached_dfs is not None:
            for sym, df in cached_dfs.items():
                stock_dfs[sym] = _apply_real_delivery_series(sym, df.copy(), bhav_by_date)
        else:
            chunks = [wanted_symbols[i : i + 250] for i in range(0, len(wanted_symbols), 250)]
            raw_dfs: Dict[str, pd.DataFrame] = {}
            # yfinance.download uses non-thread-safe shared state; run chunks sequentially (each chunk uses internal threads)
            for chunk in chunks:
                raw_dfs.update(_download_chunk_yfinance(chunk))

            if universe == "Nifty 500" and len(raw_dfs) >= 400:
                _save_eod_ohlcv_cache(latest_date, raw_dfs)

            for sym, df in raw_dfs.items():
                stock_dfs[sym] = _apply_real_delivery_series(sym, df, bhav_by_date)

    if not stock_dfs:
        raise RuntimeError("No live NSE equity OHLCV data could be retrieved.")

    if len(wanted_symbols) > 3:
        _LATEST_LIVE_CACHE["nifty_df"] = nifty_df
        _LATEST_LIVE_CACHE["vix_df"] = vix_df
        _LATEST_LIVE_CACHE["stock_dfs"] = dict(stock_dfs)

    return "Live NSE EOD", stock_dfs, nifty_df, vix_df, {}
