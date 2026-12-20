"""FastAPI application: all API endpoints plus serving the frontend files.

Run from the project folder with:
    uvicorn backend.main:app --reload
Then open http://127.0.0.1:8000
API documentation is generated automatically at http://127.0.0.1:8000/docs
"""
import logging
import hashlib
import re
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import pandas as pd

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analysis_service, auth, data_service, database
from .calculations import reports
from .calculations.risk_metrics import annualized_volatility, daily_returns, max_drawdown, safe
from .config import ANALYSIS_PERIODS, BENCHMARK_TICKER, FRONTEND_DIR

log = logging.getLogger("edi")

@asynccontextmanager
async def lifespan(_app):
    database.init_db()          # create tables on startup
    yield


app = FastAPI(title="RiskSight - Portfolio Risk Analysis API", version="1.0", lifespan=lifespan)


@app.exception_handler(analysis_service.AnalysisError)
def analysis_error(_, exc):
    # AnalysisError messages are written by us for the user (no stack traces or library errors).
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(RequestValidationError)
def validation_error(_, exc: RequestValidationError):
    """422 with only field + message. FastAPI's default echoes the rejected input back, which
    crashes on NaN/Infinity (not valid JSON) and can reflect whatever the client sent."""
    errors = [{"loc": list(e.get("loc", [])), "msg": str(e.get("msg", "Invalid value")), "type": e.get("type", "value_error")}
              for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.exception_handler(Exception)
def unexpected_error(request: Request, exc: Exception):
    """Anything unexpected: log the full details here, send only a short message to the browser."""
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on the server. Details are in the server window."})


# ---------- rate limiting (in memory, per signed-in user) ----------
# Expensive endpoints only. Limits are generous for one person using the app,
# but stop a script (or a stuck browser tab) from hammering Yahoo and the CPU.
RATE_LIMITS = [  # (path pattern, bucket name, max requests, window in seconds)
    (re.compile(r"^/api/portfolios/\d+/dashboard$"), "dashboard", 40, 60),
    (re.compile(r"^/api/portfolios/\d+/report\.pdf$"), "pdf", 10, 60),
    (re.compile(r"^/api/portfolios/\d+/export\.csv$"), "csv", 20, 60),
    (re.compile(r"^/api/live/quotes$"), "quotes", 60, 60),
    (re.compile(r"^/api/market/overview$"), "market", 30, 60),
]
_rate_hits: dict[tuple[str, str], deque] = {}
_rate_lock = threading.Lock()
_RATE_MAX_KEYS = 5000


def rate_limited(path: str, who: str) -> int | None:
    """None if the request may go ahead, otherwise seconds to wait before trying again."""
    for pattern, bucket, limit, window in RATE_LIMITS:
        if pattern.match(path):
            break
    else:
        return None
    return hit(who, bucket, limit, window)


def hit(who: str, bucket: str, limit: int, window: int) -> int | None:
    """Count one request from `who` in `bucket`; seconds to wait if over `limit` per `window` seconds."""
    now = time.monotonic()
    with _rate_lock:
        if len(_rate_hits) > _RATE_MAX_KEYS:              # forget idle callers so memory stays bounded
            for k in [k for k, q in _rate_hits.items() if not q or now - q[-1] > 3600]:
                del _rate_hits[k]
        q = _rate_hits.setdefault((who, bucket), deque())
        while q and now - q[0] >= window:
            q.popleft()
        if len(q) >= limit:
            return max(1, int(window - (now - q[0])) + 1)
        q.append(now)
    return None


def reset_rate_limits() -> None:
    with _rate_lock:
        _rate_hits.clear()


# ---------- security headers ----------
# Content-Security-Policy: our own files, Google Sign-In (accounts.google.com/gsi) and Google Fonts.
# 'unsafe-inline' is only allowed for styles (pages and Chart.js set style="" attributes); no inline scripts.
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://accounts.google.com/gsi/client",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://accounts.google.com/gsi/style",
    "font-src 'self' https://fonts.gstatic.com data:",
    "img-src 'self' data: https://*.googleusercontent.com",
    "connect-src 'self' https://accounts.google.com/gsi/",
    "frame-src https://accounts.google.com/gsi/",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")   # FastAPI's API docs load their own CDN scripts


# ---------- sign-in gate ----------
# Every /api/ route needs a valid session cookie, except these.
PUBLIC_API = {"/api/health", "/api/auth/config", "/api/auth/google", "/api/auth/logout", "/api/auth/signup", "/api/auth/login"}


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in PUBLIC_API:
        user = auth.user_from_request(request)
        if not user:
            return JSONResponse(status_code=401, content={"detail": "Please sign in."})
        request.state.user = user
        wait = rate_limited(path, user["id"])
        if wait:
            return JSONResponse(status_code=429, headers={"Retry-After": str(wait)},
                                content={"detail": f"Too many requests. Please wait {wait} seconds and try again."})
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Added last, so it runs outermost and also covers 401/429 responses."""
    response = await call_next(request)
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if not request.url.path.startswith(DOCS_PATHS):
        h.setdefault("Content-Security-Policy", CSP)
    if request.url.path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")
    elif request.url.path == "/" or request.url.path.startswith("/static/"):
        # Always check with the server, so a browser never shows an old cached copy of the app
        # while the server is not running (which looked like "Cannot reach the server").
        h.setdefault("Cache-Control", "no-cache")
    return response


def current_user(request: Request) -> dict:
    return request.state.user


User = Annotated[dict, Depends(current_user)]


# ---------- request bodies ----------

# NaN and Infinity are refused everywhere (Python's JSON parser accepts them), and every
# number has a finite upper bound so later maths cannot overflow.
MAX_MONEY = 1e12


class PortfolioIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    capital: float = Field(default=500000, gt=0, le=MAX_MONEY, allow_inf_nan=False)


class AssetIn(BaseModel):
    ticker: str = Field(min_length=1, max_length=20)
    mode: Literal["amount", "quantity", "weight"] = "amount"
    value: float = Field(gt=0, le=MAX_MONEY, allow_inf_nan=False)


class SettingsIn(BaseModel):
    analysis_period: Literal["1y", "2y", "3y", "5y"] | None = None
    drop_threshold: float | None = Field(default=None, ge=-0.2, le=-0.005, allow_inf_nan=False)
    zscore_threshold: float | None = Field(default=None, ge=-5, le=-1, allow_inf_nan=False)
    iforest_contamination: float | None = Field(default=None, ge=0.005, le=0.1, allow_inf_nan=False)
    cache_hours: float | None = Field(default=None, ge=0, le=168, allow_inf_nan=False)
    auto_refresh_minutes: int | None = Field(default=None, ge=0, le=240)


class GoogleCodeIn(BaseModel):
    code: str = Field(min_length=10, max_length=2048)


class SignUpIn(BaseModel):
    name: str = Field(default="", max_length=60)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class SignInIn(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class StateIn(BaseModel):
    pid: int | None = None
    period: Literal["1y", "2y", "3y", "5y"] | None = None
    page: str | None = Field(default=None, max_length=30)
    range: str | None = Field(default=None, max_length=10)
    mrange: str | None = Field(default=None, max_length=10)
    mticker: str | None = Field(default=None, max_length=30)


# ---------- authentication ----------

@app.get("/api/auth/config")
def auth_config():
    """The login page needs the public OAuth client id (never the secret)."""
    return {"google_client_id": auth.GOOGLE_CLIENT_ID, "configured": auth.configured()}


def _xhr_only(request: Request) -> None:
    """Sign-in calls must come from our own page's JavaScript (blocks plain cross-site form posts)."""
    if request.headers.get("x-requested-with") != "XmlHttpRequest":
        raise HTTPException(400, "Missing X-Requested-With header.")


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _limit(who: str, bucket: str, limit: int, window: int) -> None:
    wait = hit(who, bucket, limit, window)
    if wait:
        raise HTTPException(429, f"Too many attempts. Please wait {wait} seconds and try again.", headers={"Retry-After": str(wait)})


def _signed_in(request: Request, user: dict) -> JSONResponse:
    token = auth.create_session(user["id"])
    res = JSONResponse({"user": auth.public_user(user), "state": database.get_state(user["id"])})
    res.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite="lax",
                   secure=request.url.scheme == "https", path="/")
    return res


@app.post("/api/auth/google")
def auth_google(body: GoogleCodeIn, request: Request):
    _xhr_only(request)
    _limit(_client_ip(request), "auth-google", 20, 300)
    profile = auth.exchange_code(body.code)
    return _signed_in(request, database.upsert_user(profile))


@app.post("/api/auth/signup")
def auth_signup(body: SignUpIn, request: Request):
    _xhr_only(request)
    _limit(_client_ip(request), "auth-signup", 10, 3600)
    return _signed_in(request, auth.sign_up(body.name, body.email, body.password))


@app.post("/api/auth/login")
def auth_login(body: SignInIn, request: Request):
    _xhr_only(request)
    _limit(_client_ip(request), "auth-login-ip", 30, 900)                       # many accounts from one place
    _limit("email:" + body.email.strip().lower(), "auth-login-email", 10, 900)  # guessing one account's password
    return _signed_in(request, auth.sign_in(body.email, body.password))


@app.get("/api/auth/me")
def auth_me(user: User):
    return {"user": auth.public_user(user), "state": database.get_state(user["id"])}


@app.post("/api/auth/logout")
def auth_logout(request: Request):
    auth.end_session(request)
    res = JSONResponse({"signed_out": True})
    res.delete_cookie(auth.COOKIE, path="/")
    return res


@app.put("/api/me/state")
def save_state(body: StateIn, user: User):
    """Where the user left off (portfolio, period, page, chart ranges). Restored at next sign-in."""
    return database.save_state(user["id"], body.model_dump(exclude_none=True))


# ---------- health and settings ----------

@app.get("/api/health")
def health():
    return {"status": "ok", "benchmark": BENCHMARK_TICKER, "app_version": "1.6 (Postgres-ready)",
            "database": "postgres" if database.IS_POSTGRES else "sqlite"}


@app.get("/api/settings")
def get_settings(user: User):
    return database.get_settings(user["id"])


@app.put("/api/settings")
def put_settings(body: SettingsIn, user: User):
    values = {k: v for k, v in body.model_dump().items() if v is not None}
    analysis_service.invalidate()
    return database.save_settings(user["id"], values)


# ---------- portfolios ----------

def _portfolio_or_404(pid: int, user: dict) -> dict:
    """The portfolio, but only if it belongs to the signed-in user (otherwise 404, so ids don't leak)."""
    try:
        pf = analysis_service.get_portfolio(pid)
    except analysis_service.AnalysisError:
        raise HTTPException(404, "Portfolio not found")
    if pf["user_id"] != user["id"]:
        raise HTTPException(404, "Portfolio not found")
    return pf


@app.get("/api/portfolios")
def list_portfolios(user: User):
    with database.db() as conn:
        rows = conn.execute("SELECT p.*, COUNT(a.id) AS asset_count FROM portfolios p LEFT JOIN assets a ON a.portfolio_id = p.id "
                            "WHERE p.user_id=? GROUP BY p.id ORDER BY p.id", (user["id"],)).fetchall()
    return database.rows_to_dicts(rows)


@app.post("/api/portfolios", status_code=201)
def create_portfolio(body: PortfolioIn, user: User):
    t = database.now_iso()
    with database.db() as conn:
        cur = conn.execute("INSERT INTO portfolios (user_id, name, capital, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                           (user["id"], body.name.strip(), body.capital, t, t))
        pid = cur.lastrowid
    return _portfolio_or_404(pid, user)


@app.get("/api/portfolios/{pid}")
def get_portfolio(pid: int, user: User):
    return _portfolio_or_404(pid, user)


@app.put("/api/portfolios/{pid}")
def update_portfolio(pid: int, body: PortfolioIn, user: User):
    _portfolio_or_404(pid, user)
    with database.db() as conn:
        conn.execute("UPDATE portfolios SET name=?, capital=?, updated_at=? WHERE id=?", (body.name.strip(), body.capital, database.now_iso(), pid))
    analysis_service.invalidate()
    return _portfolio_or_404(pid, user)


@app.delete("/api/portfolios/{pid}")
def delete_portfolio(pid: int, user: User):
    _portfolio_or_404(pid, user)
    with database.db() as conn:
        if conn.execute("SELECT COUNT(*) FROM portfolios WHERE user_id=?", (user["id"],)).fetchone()[0] <= 1:
            raise HTTPException(400, "You need at least one portfolio.")
        conn.execute("DELETE FROM portfolios WHERE id=?", (pid,))
    analysis_service.invalidate()
    return {"deleted": pid}


def _quantity_for(body: AssetIn, capital: float, user: dict) -> tuple[dict, float, float]:
    """Validate the ticker and convert the user's input into a number of units."""
    info = data_service.validate_ticker(body.ticker, database.get_settings(user["id"])["cache_hours"])
    if not info["valid"]:
        raise HTTPException(422, info["reason"])
    price = info["last_price_inr"]
    if not price:
        raise HTTPException(422, "Could not determine a current price in INR.")
    if body.mode == "quantity":
        qty = body.value
    elif body.mode == "amount":
        qty = body.value / price
    else:
        if body.value > 100:
            raise HTTPException(422, "Weight must be between 0 and 100%.")
        qty = capital * body.value / 100 / price
    return info, qty, price


@app.post("/api/portfolios/{pid}/assets", status_code=201)
def add_asset(pid: int, body: AssetIn, user: User):
    pf = _portfolio_or_404(pid, user)
    info, qty, price = _quantity_for(body, pf["capital"], user)
    if any(a["ticker"] == info["ticker"] for a in pf["assets"]):
        raise HTTPException(409, f"{info['ticker']} is already in this portfolio. Edit it instead.")
    with database.db() as conn:
        conn.execute("INSERT INTO assets (portfolio_id, ticker, name, currency, quantity, cost_price, input_mode, input_value, added_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (pid, info["ticker"], info["name"], info["currency"], qty, price, body.mode, body.value, database.now_iso()))
    analysis_service.invalidate()
    return {"portfolio": _portfolio_or_404(pid, user), "asset": info}


@app.put("/api/portfolios/{pid}/assets/{aid}")
def update_asset(pid: int, aid: int, body: AssetIn, user: User):
    pf = _portfolio_or_404(pid, user)
    current = next((a for a in pf["assets"] if a["id"] == aid), None)
    if not current:
        raise HTTPException(404, "Asset not found")
    # The units are always computed from THIS asset's price, never from another symbol's.
    if data_service.clean_ticker(body.ticker) != current["ticker"]:
        raise HTTPException(422, f"This holding is {current['ticker']}. To hold a different symbol, add it as a new asset.")
    body = body.model_copy(update={"ticker": current["ticker"]})
    info, qty, price = _quantity_for(body, pf["capital"], user)
    with database.db() as conn:
        # keep the original cost price so profit/loss stays meaningful
        conn.execute("UPDATE assets SET quantity=?, input_mode=?, input_value=? WHERE id=? AND portfolio_id=?",
                     (qty, body.mode, body.value, aid, pid))
    analysis_service.invalidate()
    return _portfolio_or_404(pid, user)


@app.delete("/api/portfolios/{pid}/assets/{aid}")
def delete_asset(pid: int, aid: int, user: User):
    _portfolio_or_404(pid, user)
    with database.db() as conn:
        conn.execute("DELETE FROM assets WHERE id=? AND portfolio_id=?", (aid, pid))
    analysis_service.invalidate()
    return _portfolio_or_404(pid, user)


# ---------- market data ----------

@app.get("/api/validate")
def validate(user: User, ticker: str = Query(min_length=1, max_length=25)):
    return data_service.validate_ticker(ticker, database.get_settings(user["id"])["cache_hours"])


@app.get("/api/search")
def search(q: str = Query(min_length=1, max_length=40)):
    return data_service.search(q)


def _with_live(ticker: str, s):
    """Put today's live (intraday) price at the end of a daily price series."""
    live = data_service.intraday([ticker]).get(ticker)
    if live is None:
        return s
    s = s.copy()
    s.loc[pd.Timestamp(live.index[-1].date())] = float(live.iloc[-1])
    return s.sort_index()


@app.get("/api/live/quotes")
def live_quotes(user: User, tickers: str = Query(min_length=1, max_length=600)):
    """Live prices for a comma-separated list of symbols (max 40). Yahoo data is ~15 min delayed."""
    syms = [t for t in dict.fromkeys(data_service.clean_ticker(x) for x in tickers.split(",")) if t][:40]
    return {"quotes": data_service.live_quotes(syms, database.get_settings(user["id"])["cache_hours"]),
            "note": "Yahoo Finance prices; NSE/BSE quotes may be delayed by about 15 minutes."}


@app.get("/api/live/{ticker}/intraday")
def live_intraday(ticker: str, user: User):
    """1-minute prices of the latest trading session, for the live chart."""
    t = data_service.clean_ticker(ticker)
    if not data_service.TICKER_RE.match(t):
        raise HTTPException(422, "Invalid symbol")
    q = data_service.live_quotes([t], database.get_settings(user["id"])["cache_hours"])[0]
    s = data_service.intraday([t]).get(t)
    if s is None:
        raise HTTPException(502, f"Live prices for {t} are not available from Yahoo Finance right now.")
    return {"quote": q, "times": [d.isoformat() for d in s.index], "prices": [safe(v, 4) for v in s.values]}


RANGES = {"1w": 5, "1m": 21, "3m": 63, "6m": 126, "1y": 252, "3y": 756, "5y": 1260}


@app.get("/api/stock/{ticker}/history")
def stock_history(user: User, ticker: str, range: Literal["1w", "1m", "3m", "6m", "1y", "3y", "5y"] = "1y"):
    t = data_service.clean_ticker(ticker)
    if not data_service.TICKER_RE.match(t):
        raise HTTPException(422, "Invalid symbol")
    try:
        s, meta = data_service.load_series(t, database.get_settings(user["id"])["cache_hours"])
    except data_service.DataError as exc:
        raise HTTPException(502, str(exc))      # DataError messages are already user-safe
    if not meta["is_demo"]:
        s = _with_live(t, s)
    s = s.dropna().iloc[-(RANGES[range] + 1):]
    if s.empty:
        raise HTTPException(502, f"No prices are available for {t} right now.")
    first = float(s.iloc[0])
    change = s.iloc[-1] / first - 1 if first else None
    r = daily_returns(s)
    return {"meta": meta, "dates": [d.strftime("%Y-%m-%d") for d in s.index], "closes": [safe(v, 4) for v in s.values],
            "stats": {"change": safe(change), "volatility": safe(annualized_volatility(r)),
                      "max_drawdown": safe(max_drawdown(s)["mdd"]), "high": safe(s.max(), 4), "low": safe(s.min(), 4)}}


MARKET = ["^NSEI", "^BSESN", "^NSEBANK", "^CNXIT", "GOLDBEES.NS", "SILVERBEES.NS", "USDINR=X"]


@app.get("/api/market/overview")
def market_overview(user: User):
    out, hours = [], database.get_settings(user["id"])["cache_hours"]
    data_service.intraday(MARKET)          # one Yahoo request for all live prices
    for t in MARKET:
        try:
            s, meta = data_service.load_series(t, hours)
        except data_service.DataError as exc:
            out.append({"ticker": t, "available": False, "reason": str(exc)})
            continue
        s = s.dropna()
        if not meta["is_demo"]:
            s = _with_live(t, s)
        if s.empty:
            out.append({"ticker": t, "available": False, "reason": f"No prices are available for {t} right now."})
            continue
        ch = lambda n: safe(s.iloc[-1] / s.iloc[-n - 1] - 1) if len(s) > n and s.iloc[-n - 1] else None
        out.append({"ticker": t, "name": meta["name"], "available": True, "is_demo": meta["is_demo"], "currency": meta["currency"],
                    "last": safe(s.iloc[-1], 4), "date": s.index[-1].strftime("%Y-%m-%d"), "change_1d": ch(1), "change_1m": ch(21),
                    "change_1y": ch(252), "spark": [safe(v, 4) for v in s.iloc[-60:].values], "last_updated": meta["last_updated"]})
    return out


@app.post("/api/data/refresh")
def refresh(user: User, pid: int | None = None):
    tickers = None
    if pid is not None:           # pid=0 must be a 404, not "refresh everything"
        tickers = [a["ticker"] for a in _portfolio_or_404(pid, user)["assets"]] + [BENCHMARK_TICKER]
    n = data_service.clear_cache(tickers)
    analysis_service.invalidate()
    return {"marked_for_refresh": n}


# ---------- analysis ----------

def _analysis(pid: int, user: dict, period: str | None, force: bool = False, save_history: bool = True) -> dict:
    if period and period not in ANALYSIS_PERIODS:
        raise HTTPException(422, f"period must be one of {list(ANALYSIS_PERIODS)}")
    _portfolio_or_404(pid, user)
    return analysis_service.run_analysis(pid, period, force, save_history)


@app.get("/api/portfolios/{pid}/dashboard")
def dashboard(user: User, pid: int, period: str | None = None, refresh: bool = False, save_history: bool = True):
    """Everything the dashboard needs in one call (the other pages reuse the same cached result).
    save_history=false: a quick check (e.g. after editing holdings) that does not add a history row."""
    return _analysis(pid, user, period, refresh, save_history)


@app.get("/api/portfolios/{pid}/risk")
def risk(user: User, pid: int, period: str | None = None):
    a = _analysis(pid, user, period)
    if a.get("empty"):
        return a
    keys = ("metrics", "assets", "correlation", "score", "trend", "drawdown", "benchmark", "alerts", "is_demo", "warnings", "saved_history")
    return {k: a[k] for k in keys}


@app.get("/api/portfolios/{pid}/anomalies")
def anomalies(user: User, pid: int, period: str | None = None):
    a = _analysis(pid, user, period)
    if a.get("empty"):
        return a
    return {k: a[k] for k in ("anomalies", "asset_prices", "asset_dates", "value_history", "is_demo", "settings")}


@app.get("/api/portfolios/{pid}/forecast")
def forecast(user: User, pid: int, period: str | None = None):
    a = _analysis(pid, user, period)
    if a.get("empty"):
        return a
    return {k: a[k] for k in ("garch", "drop", "is_demo")}


@app.get("/api/portfolios/{pid}/history")
def saved_history(pid: int, user: User):
    _portfolio_or_404(pid, user)
    return analysis_service.history(pid)


# ---------- reports ----------

def _record_report(pid: int, kind: str, filename: str) -> None:
    with database.db() as conn:
        conn.execute("INSERT INTO reports (portfolio_id, created_at, kind, filename) VALUES (?, ?, ?, ?)", (pid, database.now_iso(), kind, filename))


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "portfolio"


@app.get("/api/portfolios/{pid}/report.pdf")
def report_pdf(user: User, pid: int, period: str | None = None):
    a = _analysis(pid, user, period)
    if a.get("empty"):
        raise HTTPException(422, a["message"])
    pdf = reports.build_pdf(a)
    name = f"risk-report-{_slug(a['portfolio']['name'])}-{a['generated_at'][:10]}.pdf"
    _record_report(pid, "pdf", name)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/portfolios/{pid}/export.csv")
def export_csv(user: User, pid: int, kind: Literal["holdings", "metrics", "anomalies", "prices"] = "holdings", period: str | None = None):
    a = _analysis(pid, user, period)
    if a.get("empty"):
        raise HTTPException(422, a["message"])
    text = reports.build_csv(a, kind)
    name = f"{kind}-{_slug(a['portfolio']['name'])}-{a['generated_at'][:10]}.csv"
    _record_report(pid, f"csv:{kind}", name)
    return Response(text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/portfolios/{pid}/reports")
def list_reports(pid: int, user: User):
    _portfolio_or_404(pid, user)
    with database.db() as conn:
        rows = conn.execute("SELECT * FROM reports WHERE portfolio_id=? ORDER BY id DESC LIMIT 30", (pid,)).fetchall()
    return database.rows_to_dicts(rows)


# ---------- frontend ----------

app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/")
def index():
    """index.html with ?v=<file hash> on every local CSS/JS link, so after an update the browser
    always loads the new files instead of an old cached copy."""
    html = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")

    def versioned(m):
        f = FRONTEND_DIR / m.group(2)
        v = hashlib.md5(f.read_bytes()).hexdigest()[:10] if f.is_file() else "0"
        return f'{m.group(1)}/static/{m.group(2)}?v={v}"'

    html = re.sub(r'((?:src|href)=")/static/([\w./-]+\.(?:js|css))"', versioned, html)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})
