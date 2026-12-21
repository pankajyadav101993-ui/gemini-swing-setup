"""FastAPI entrypoint for Gemini Swing Setup."""

from contextlib import asynccontextmanager
import os
import threading
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.config import FRONTEND_DIR, settings
from app.database import Base, SessionLocal, engine
from app.engine.scanner import get_latest_scan_run, run_full_scan
from app.routes import router

_STARTUP_SCAN_LOCK = threading.Lock()


def _ensure_sqlite_columns() -> None:
    """Safely add newly introduced portfolio journal columns to existing SQLite DBs."""
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(watchlist_items)"))}
        for col_name, ddl in [
            ("strategy_logic", "TEXT NOT NULL DEFAULT ''"),
            ("selection_reason", "TEXT NOT NULL DEFAULT ''"),
            ("validity_snapshot", "VARCHAR(64) NOT NULL DEFAULT ''"),
        ]:
            if col_name not in cols:
                conn.execute(text(f"ALTER TABLE watchlist_items ADD COLUMN {col_name} {ddl}"))


def _background_initial_scan() -> None:
    if not _STARTUP_SCAN_LOCK.acquire(blocking=False):
        return
    db = SessionLocal()
    try:
        if not get_latest_scan_run(db):
            run_full_scan(db)
    except Exception:
        pass
    finally:
        db.close()
        _STARTUP_SCAN_LOCK.release()


def _seed_initial_state() -> None:
    _ensure_sqlite_columns()
    db = SessionLocal()
    try:
        needs_scan = get_latest_scan_run(db) is None
    finally:
        db.close()
    if needs_scan and not os.environ.get("PYTEST_CURRENT_TEST"):
        threading.Thread(target=_background_initial_scan, daemon=True).start()


def _scheduled_eod_scan() -> None:
    """Automated Mon-Fri 15:35 IST post-market NSE scan."""
    db = SessionLocal()
    try:
        run_full_scan(db)
    except Exception:
        pass
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _seed_initial_state()
    scheduler = None
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            from apscheduler.schedulers.background import BackgroundScheduler

            scheduler = BackgroundScheduler(timezone="Asia/Kolkata")
            scheduler.add_job(_scheduled_eod_scan, "cron", day_of_week="mon-fri", hour=15, minute=35)
            scheduler.start()
        except Exception:
            scheduler = None
    yield
    if scheduler is not None:
        try:
            scheduler.shutdown(wait=False)
        except Exception:
            pass


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


def _serve_spa():
    index_path = FRONTEND_DIR / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return {"status": "ok", "app": settings.app_name}


@app.get("/")
def page_dashboard():
    return _serve_spa()


@app.get("/traps")
def page_traps():
    return _serve_spa()


@app.get("/watchlist")
def page_watchlist():
    return _serve_spa()


@app.get("/settings")
def page_settings():
    return _serve_spa()


@app.get("/lab")
def page_ml_lab():
    return _serve_spa()


@app.get("/index")
def page_index():
    return _serve_spa()


@app.get("/smc")
def page_smc():
    return _serve_spa()


@app.get("/smc-success")
def page_smc_success():
    return _serve_spa()


@app.get("/stock/{symbol}")
def page_stock_detail(symbol: str):
    return _serve_spa()


@app.get("/health")
def health():
    return {"status": "healthy", "app": settings.app_name}
