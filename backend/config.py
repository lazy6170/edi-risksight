"""Reads configuration from environment variables (or a .env file)."""
import os
from pathlib import Path

from dotenv import load_dotenv

# Project root = the folder that contains backend/ and frontend/
ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATABASE_PATH = ROOT / os.getenv("DATABASE_PATH", "data/riskapp.db")
# Set this (e.g. a free Neon PostgreSQL URL) to keep data in PostgreSQL instead of the SQLite file.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
ALLOW_DEMO_DATA = os.getenv("ALLOW_DEMO_DATA", "true").lower() in ("1", "true", "yes")
BENCHMARK_TICKER = os.getenv("BENCHMARK_TICKER", "^NSEI")
FRONTEND_DIR = ROOT / "frontend"

# Google Sign-In (OAuth 2.0 "Web application" client from Google Cloud Console).
def _real(name: str) -> str:
    """The value, or "" while it is still the placeholder copied from .env.example."""
    v = os.getenv(name, "").strip()
    return "" if v.startswith("your-") else v


GOOGLE_CLIENT_ID = _real("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = _real("GOOGLE_CLIENT_SECRET")
SESSION_DAYS = int(os.getenv("SESSION_DAYS", "30"))   # how long you stay signed in

# Defaults for user-editable settings (stored in the database once changed).
DEFAULT_SETTINGS = {
    "analysis_period": "2y",        # 1y, 2y, 3y or 5y of history used for analysis
    "drop_threshold": -0.03,        # "significant drop" = 5-day return at or below -3%
    "zscore_threshold": -2.0,       # Z-score below this is flagged
    "iforest_contamination": 0.02,  # share of days IsolationForest treats as unusual
    "cache_hours": 6,               # re-download prices after this many hours
    "auto_refresh_minutes": 0,      # 0 = off; otherwise the dashboard reloads itself
}

ANALYSIS_PERIODS = {"1y": 252, "2y": 504, "3y": 756, "5y": 1260}
