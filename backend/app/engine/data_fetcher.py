"""Live NSE data fetcher using yfinance (.NS, ^NSEI, ^INDIAVIX) and NSE Bhavcopy delivery %."""

import calendar
from datetime import datetime
import json
import time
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

_INTRADAY_CACHE: Dict[Tuple[str, str], Tuple[float, pd.DataFrame]] = {}
_INTRADAY_TTL_SEC = 180.0

SECTORAL_INDICES: List[Dict[str, Any]] = [
    {"symbol": "^NSEI", "name": "Nifty 50", "short_name": "NIFTY 50", "is_benchmark": True},
    {"symbol": "^NSEBANK", "name": "Nifty Bank", "short_name": "BANK", "is_benchmark": False},
    {"symbol": "^CNXIT", "name": "Nifty IT", "short_name": "IT", "is_benchmark": False},
    {"symbol": "^CNXAUTO", "name": "Nifty Auto", "short_name": "AUTO", "is_benchmark": False},
    {"symbol": "^CNXPHARMA", "name": "Nifty Pharma", "short_name": "PHARMA", "is_benchmark": False},
    {"symbol": "^CNXFMCG", "name": "Nifty FMCG", "short_name": "FMCG", "is_benchmark": False},
    {"symbol": "^CNXMETAL", "name": "Nifty Metal", "short_name": "METAL", "is_benchmark": False},
    {"symbol": "^CNXREALTY", "name": "Nifty Realty", "short_name": "REALTY", "is_benchmark": False},
    {"symbol": "^CNXENERGY", "name": "Nifty Energy", "short_name": "ENERGY", "is_benchmark": False},
    {"symbol": "^CNXPSUBANK", "name": "Nifty PSU Bank", "short_name": "PSU BANK", "is_benchmark": False},
    {"symbol": "^CNXINFRA", "name": "Nifty Infra", "short_name": "INFRA", "is_benchmark": False},
]
SECTORAL_INDEX_SYMBOLS = {item["symbol"] for item in SECTORAL_INDICES}

_SECTORAL_CACHE: Dict[str, Any] = {
    "ts": 0.0,
    "dfs": {},
    "items": [],
    "synced_at_ist": "",
}
_SECTORAL_TTL_SEC = 300.0

SECTOR_TO_INDEX: Dict[str, str] = {
    "Financial Services": "^NSEBANK",
    "Banking": "^NSEBANK",
    "PSU Bank": "^CNXPSUBANK",
    "IT": "^CNXIT",
    "Information Technology": "^CNXIT",
    "Automobile": "^CNXAUTO",
    "Auto": "^CNXAUTO",
    "Pharma": "^CNXPHARMA",
    "Healthcare": "^CNXPHARMA",
    "FMCG": "^CNXFMCG",
    "Consumer Goods": "^CNXFMCG",
    "Metals": "^CNXMETAL",
    "Metal": "^CNXMETAL",
    "Realty": "^CNXREALTY",
    "Real Estate": "^CNXREALTY",
    "Energy": "^CNXENERGY",
    "Oil & Gas": "^CNXENERGY",
    "Power": "^CNXENERGY",
    "Infrastructure": "^CNXINFRA",
    "Capital Goods": "^CNXINFRA",
    "Industrials": "^CNXINFRA",
}

TIMEFRAME_CONFIG: Dict[str, Dict[str, Any]] = {
    "5m": {"interval": "5m", "period": "60d", "label": "5-Min NSE Intraday", "max_bars": 240, "intraday": True},
    "15m": {"interval": "15m", "period": "60d", "label": "15-Min NSE Intraday", "max_bars": 220, "intraday": True},
    "2h": {"interval": "60m", "period": "1y", "label": "2-Hour NSE Session", "max_bars": 200, "intraday": True},
    "4h": {"interval": "60m", "period": "1y", "label": "4-Hour NSE Session", "max_bars": 180, "intraday": True},
    "1d": {"interval": "1d", "period": "1y", "label": "Daily NSE OHLCV", "max_bars": 180, "intraday": False},
}


def _aggregate_nse_hours(df: pd.DataFrame, hours_per_bar: int) -> pd.DataFrame:
    """Group 60m NSE bars into 2-hour or 4-hour IST trading session candles."""
    ist_dt = df["ist_dt"]
    mins_since_open = (ist_dt.dt.hour * 60 + ist_dt.dt.minute - 555).clip(lower=0)
    bucket = mins_since_open // (hours_per_bar * 60)
    trade_date = ist_dt.dt.strftime("%Y-%m-%d")

    grouped = (
        df.assign(trade_date=trade_date, bucket=bucket)
        .groupby(["trade_date", "bucket"], sort=True, as_index=False)
        .agg(
            ist_dt=("ist_dt", "first"),
            open=("open", "first"),
            high=("high", "max"),
            low=("low", "min"),
            close=("close", "last"),
            volume=("volume", "sum"),
        )
    )
    return grouped


def fetch_symbol_timeframe_df(symbol: str, timeframe: str = "1d") -> Tuple[Optional[pd.DataFrame], Dict[str, Any]]:
    """Fetch OHLCV DataFrame for a stock in 5m, 15m, 2h, 4h, or 1d format."""
    tf = timeframe.strip().lower()
    if tf not in TIMEFRAME_CONFIG:
        tf = "1d"
    cfg = TIMEFRAME_CONFIG[tf]
    clean_sym = symbol.strip().upper().replace(".NS", "")

    if tf == "1d":
        cached = _LATEST_LIVE_CACHE.get("stock_dfs", {}).get(clean_sym)
        if cached is not None and not cached.empty:
            return cached.copy(), cfg
        idx_cached = _SECTORAL_CACHE.get("dfs", {}).get(clean_sym)
        if idx_cached is not None and not idx_cached.empty:
            return idx_cached.copy(), cfg
        fetched = _fetch_single_yfinance(clean_sym, period="1y")
        return fetched, cfg

    now = time.time()
    cache_key = (clean_sym, tf)
    if cache_key in _INTRADAY_CACHE:
        ts, cached_df = _INTRADAY_CACHE[cache_key]
        if now - ts <= _INTRADAY_TTL_SEC and not cached_df.empty:
            return cached_df.copy(), cfg

    ticker = clean_sym if clean_sym.startswith("^") else f"{clean_sym}.NS"
    try:
        hist = yf.Ticker(ticker).history(period=cfg["period"], interval=cfg["interval"], auto_adjust=True)
        if hist is None or hist.empty:
            return None, cfg
        hist = hist.reset_index()
        dt_col = "Datetime" if "Datetime" in hist.columns else ("Date" if "Date" in hist.columns else hist.columns[0])
        dt_series = pd.to_datetime(hist[dt_col])
        if dt_series.dt.tz is None:
            dt_series = dt_series.dt.tz_localize(IST)
        else:
            dt_series = dt_series.dt.tz_convert(IST)

        df = pd.DataFrame(
            {
                "ist_dt": dt_series,
                "open": hist["Open"].astype(float),
                "high": hist["High"].astype(float),
                "low": hist["Low"].astype(float),
                "close": hist["Close"].astype(float),
                "volume": hist["Volume"].fillna(0).astype(float),
            }
        )
        df = df[df["close"] > 0].dropna().sort_values("ist_dt").reset_index(drop=True)
        if df.empty:
            return None, cfg

        if tf == "2h":
            df = _aggregate_nse_hours(df, 2)
        elif tf == "4h":
            df = _aggregate_nse_hours(df, 4)

        df["time"] = df["ist_dt"].apply(lambda d: int(calendar.timegm(d.tz_localize(None).timetuple())))
        df["date"] = df["ist_dt"].dt.strftime("%Y-%m-%d %H:%M")
        df = df.drop_duplicates(subset=["time"]).sort_values("time").reset_index(drop=True)
        _INTRADAY_CACHE[cache_key] = (now, df.copy())
        return df, cfg
    except Exception:
        return None, cfg


def fetch_sectoral_indices_dfs(force_refresh: bool = False) -> Tuple[Dict[str, pd.DataFrame], str]:
    """Batch-fetch 1y daily OHLCV for verified NSE benchmark & sectoral indices."""
    now = time.time()
    if (
        not force_refresh
        and _SECTORAL_CACHE.get("dfs")
        and (now - float(_SECTORAL_CACHE.get("ts", 0.0)) <= _SECTORAL_TTL_SEC)
    ):
        return _SECTORAL_CACHE["dfs"], str(_SECTORAL_CACHE.get("synced_at_ist", ""))

    symbols = [item["symbol"] for item in SECTORAL_INDICES]
    out_dfs: Dict[str, pd.DataFrame] = {}

    try:
        batch = yf.download(
            tickers=symbols,
            period="1y",
            interval="1d",
            group_by="ticker",
            auto_adjust=True,
            threads=True,
            progress=False,
            timeout=25,
        )
        if batch is not None and not batch.empty:
            for sym in symbols:
                try:
                    sub = batch[sym] if sym in batch.columns.get_level_values(0) else None
                    if sub is None or sub.empty:
                        continue
                    sub = sub.dropna(subset=["Close"]).reset_index()
                    date_col = "Date" if "Date" in sub.columns else sub.columns[0]
                    df = pd.DataFrame(
                        {
                            "date": pd.to_datetime(sub[date_col]).dt.strftime("%Y-%m-%d"),
                            "open": sub["Open"].astype(float),
                            "high": sub["High"].astype(float),
                            "low": sub["Low"].astype(float),
                            "close": sub["Close"].astype(float),
                            "volume": sub["Volume"].fillna(0).astype(float),
                        }
                    )
                    df = df[df["close"] > 0].dropna().reset_index(drop=True)
                    if len(df) >= 20:
                        out_dfs[sym] = df
                except Exception:
                    continue
    except Exception:
        pass

    # Fallback for any missing individual index
    for sym in symbols:
        if sym not in out_dfs:
            df = _fetch_single_yfinance(sym, period="1y")
            if df is not None and not df.empty:
                out_dfs[sym] = df

    synced_at = format_ist_timestamp()
    if out_dfs:
        _SECTORAL_CACHE["ts"] = now
        _SECTORAL_CACHE["dfs"] = out_dfs
        _SECTORAL_CACHE["synced_at_ist"] = synced_at
    return out_dfs, synced_at


def get_sector_rs_map() -> Dict[str, Dict[str, Any]]:
    """Return {sector_index_symbol: {name, rs_20d, above_ema20}} using sectoral cache."""
    try:
        dfs, _ = fetch_sectoral_indices_dfs(force_refresh=False)
    except Exception:
        return {}
    if not dfs or "^NSEI" not in dfs or len(dfs["^NSEI"]) < 21:
        return {}
    nc = dfs["^NSEI"]["close"].astype(float)
    n_ret20 = ((float(nc.iloc[-1]) - float(nc.iloc[-21])) / float(nc.iloc[-21]) * 100.0) if float(nc.iloc[-21]) > 0 else 0.0

    name_map = {m["symbol"]: m["name"] for m in SECTORAL_INDICES}
    out: Dict[str, Dict[str, Any]] = {}
    for sym, df in dfs.items():
        if sym == "^NSEI" or len(df) < 21:
            continue
        c = df["close"].astype(float)
        ema20 = float(c.ewm(span=20, adjust=False).mean().iloc[-1])
        ret20 = ((float(c.iloc[-1]) - float(c.iloc[-21])) / float(c.iloc[-21]) * 100.0) if float(c.iloc[-21]) > 0 else 0.0
        out[sym] = {
            "index_symbol": sym,
            "index_name": name_map.get(sym, sym),
            "rs_20d": round(ret20 - n_ret20, 2),
            "above_ema20": bool(float(c.iloc[-1]) >= ema20),
        }
    return out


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
