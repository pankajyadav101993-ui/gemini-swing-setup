# Gemini Swing Setup

Clean, strictly daylight-theme NSE India swing & momentum screening portal featuring strict **1–3 session recency qualification** and a **7-Gate Anti-Trap & False Breakout Protection Engine** running purely on live NSE EOD market data.

## Quick Start

```bash
cd gemini-swing-setup
./run.sh
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080) in your browser.

## Run Tests

```bash
cd gemini-swing-setup/backend
.venv/bin/pytest -v
```

## Architecture

- `backend/app/engine/indicators.py` — Vectorized EMAs (`10/20/50/150/200`), SMA `200`, ATR(`14`), Wilder RSI(`14`), Bollinger Band Width percentile, 20-DMA turnover/volume/delivery, Mansfield RS vs Nifty 50, overhead resistance detection, bearish RSI divergence, and circuit-lock detection.
- `backend/app/engine/strategies.py` — VCP / Consolidation Box Breakout, Stage-2 Momentum Pullback (`10/20 EMA`), and Relative Strength (`RS`) & 52-Week High Momentum with strict `T0..T+3` recency gating.
- `backend/app/engine/trap_filter.py` — 7-Gate Anti-Trap Engine, 0–100 Breakout Quality Score, Setup Validity & Logic Review, and ATR-anchored Pivot / Entry Zone / Stop-Loss / 1:2 & 1:3 Target calculation.
- `backend/app/engine/data_fetcher.py` — Live `yfinance` (`.NS`, `^NSEI`, `^INDIAVIX`) + live NSE Bhavcopy security-wise delivery % fetcher across 216 active NSE equities.
- `frontend/` — Zero-dependency Daylight Theme UI (`#F8FAFC` / `#FFFFFF`) with TradingView Lightweight Charts, interactive Trade Execution Review modal, `₹` Position Size Calculator, Trap & Fakeout Radar (`/traps`), Portfolio & Watchlist (`/watchlist`), and Scanner Rules (`/settings`).
