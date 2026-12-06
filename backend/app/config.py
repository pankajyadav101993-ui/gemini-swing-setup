"""Application configuration and institutional screener defaults."""

from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
FRONTEND_DIR = BASE_DIR.parent / "frontend"


class Settings(BaseSettings):
    """Runtime settings for Gemini Swing Setup."""

    app_name: str = "Gemini Swing Setup"
    database_url: str = f"sqlite:///{(BASE_DIR / 'gemini_swing.db').as_posix()}"
    host: str = "127.0.0.1"
    port: int = 8080
    cors_origins: List[str] = ["*"]
    cache_ttl_minutes: int = 60

    # Institutional screening defaults
    default_universe: str = "Nifty 500"
    default_min_avg_turnover_cr: float = 10.0
    default_min_price: float = 50.0
    default_max_signal_age: int = 3
    default_min_volume_mult: float = 1.5
    default_min_delivery_pct: float = 35.0
    default_max_upper_wick_pct: float = 35.0
    default_rsi_min: float = 55.0
    default_rsi_max: float = 72.0
    default_max_extension_atr: float = 1.5
    default_max_extension_pct: float = 5.0


settings = Settings()
