"""Market data: downloads prices from Yahoo Finance (yfinance), caches them in
SQLite, converts them to Indian rupees, and validates ticker symbols.

How it behaves when the internet or Yahoo is not available:
1. If we downloaded the ticker before, we use the cached prices and say how old they are.
2. Otherwise, if ALLOW_DEMO_DATA=true, we generate DEMONSTRATION prices.
   Every response marks these with is_demo=True so the screen can show a warning.
   Demo prices are never stored in the price cache, so they can't be mistaken for real data later.
"""
import hashlib
import logging
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import database
from .config import ALLOW_DEMO_DATA

logger = logging.getLogger("edi.data")

TICKER_RE = re.compile(r"^[A-Z0-9.^=&\-]{1,20}$")

# A small built-in list so search and names still work offline.
CATALOG = {
    "^NSEI": "Nifty 50", "^BSESN": "BSE Sensex", "^NSEBANK": "Nifty Bank", "^CNXIT": "Nifty IT",
    "RELIANCE.NS": "Reliance Industries", "TCS.NS": "Tata Consultancy Services", "HDFCBANK.NS": "HDFC Bank",
    "INFY.NS": "Infosys", "ICICIBANK.NS": "ICICI Bank", "HINDUNILVR.NS": "Hindustan Unilever", "ITC.NS": "ITC",
    "SBIN.NS": "State Bank of India", "BHARTIARTL.NS": "Bharti Airtel", "KOTAKBANK.NS": "Kotak Mahindra Bank",
    "LT.NS": "Larsen & Toubro", "AXISBANK.NS": "Axis Bank", "ASIANPAINT.NS": "Asian Paints",
    "MARUTI.NS": "Maruti Suzuki", "BAJFINANCE.NS": "Bajaj Finance", "HCLTECH.NS": "HCL Technologies",
    "SUNPHARMA.NS": "Sun Pharma", "TITAN.NS": "Titan Company", "WIPRO.NS": "Wipro", "ULTRACEMCO.NS": "UltraTech Cement",
    "NESTLEIND.NS": "Nestle India", "ONGC.NS": "ONGC", "NTPC.NS": "NTPC", "POWERGRID.NS": "Power Grid",
    "TATASTEEL.NS": "Tata Steel", "ADANIENT.NS": "Adani Enterprises", "ADANIPORTS.NS": "Adani Ports",
    "JSWSTEEL.NS": "JSW Steel", "COALINDIA.NS": "Coal India", "M&M.NS": "Mahindra & Mahindra",
    "HAL.NS": "Hindustan Aeronautics", "TECHM.NS": "Tech Mahindra", "DRREDDY.NS": "Dr. Reddy's",
    "NIFTYBEES.NS": "Nippon India Nifty 50 BeES", "BANKBEES.NS": "Nippon India Bank BeES",
    "GOLDBEES.NS": "Nippon India Gold BeES (gold ETF)", "SILVERBEES.NS": "Nippon India Silver ETF",
    "GC=F": "Gold futures (USD)", "SI=F": "Silver futures (USD)", "USDINR=X": "US dollar to rupee",
    "AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "NVIDIA", "GOOGL": "Alphabet", "AMZN": "Amazon",
    "BTC-USD": "Bitcoin", "ETH-USD": "Ethereum",
}


class DataError(Exception):
    """Raised when prices for a ticker cannot be obtained at all."""


# After a failed download we wait a few minutes before trying that ticker again,
# so an offline computer does not retry (slowly) on every single request.
_FAIL_COOLDOWN_SECONDS = 600
_MAX_TRACKED = 500                      # cap on remembered failures / live series (oldest dropped first)
_failed_at: "OrderedDict[str, float]" = OrderedDict()
_lock = threading.Lock()                # guards _failed_at and _live_cache (requests run in threads)


def _recent_failure(ticker: str) -> bool:
    with _lock:
        t = _failed_at.get(ticker)
        if t is not None and time.time() - t >= _FAIL_COOLDOWN_SECONDS:
            del _failed_at[ticker]
            t = None
        return t is not None


def _mark_failed(ticker: str) -> None:
    with _lock:
        _failed_at[ticker] = time.time()
        _failed_at.move_to_end(ticker)
        while len(_failed_at) > _MAX_TRACKED:
            _failed_at.popitem(last=False)


def _clear_failed(ticker: str | None = None) -> None:
    with _lock:
        if ticker is None:
            _failed_at.clear()
        else:
            _failed_at.pop(ticker, None)


def clean_ticker(raw: str) -> str:
    return (raw or "").strip().upper()


def guess_currency(ticker: str) -> str:
    """Best guess of the trading currency when Yahoo can't tell us."""
    if ticker.endswith((".NS", ".BO")) or ticker in ("^NSEI", "^BSESN", "^NSEBANK", "^CNXIT"):
        return "INR"
    if ticker.endswith("INR=X"):
        return "INR"          # e.g. USDINR=X is already a rupee price
    return "USD"


# ---------- Yahoo Finance download ----------

def _download_yahoo(ticker: str, retries: int = 3) -> pd.Series:
    """Download ~10 years of adjusted daily closes. Retries with a growing pause."""
    import yfinance as yf

    last_error = None
    for attempt in range(retries):
        try:
            df = yf.download(ticker, period="10y", interval="1d", auto_adjust=True,
                             progress=False, threads=False)
            if df is None or df.empty:
                raise DataError(f"Yahoo Finance returned no data for {ticker}")
            close = df["Close"]
            if isinstance(close, pd.DataFrame):      # newer yfinance returns one column per ticker
                close = close.iloc[:, 0]
            close = close.dropna()
            if close.empty:
                raise DataError(f"No closing prices for {ticker}")
            close.index = pd.to_datetime(close.index).tz_localize(None).normalize()
            return close.astype(float)
        except Exception as exc:                      # network error, rate limit, bad ticker...
            last_error = exc
            text = f"{type(exc).__name__}: {exc}"
            if "RateLimit" in text or "Too Many Requests" in text:
                time.sleep(2 * (attempt + 1) + 2)       # back off longer on rate limits
            else:
                time.sleep(0.6 * (attempt + 1))
    raise DataError(str(last_error))


def _yahoo_meta(ticker: str) -> tuple[str | None, str | None]:
    """Name and currency from Yahoo. Failures are fine: we fall back to guesses."""
    try:
        import yfinance as yf
        t = yf.Ticker(ticker)
        currency = None
        try:
            currency = t.fast_info.get("currency")
        except Exception:
            pass
        name = None
        try:
            info = t.info or {}
            name = info.get("shortName") or info.get("longName")
            currency = currency or info.get("currency")
        except Exception:
            pass
        return name, currency
    except Exception:
        return None, None


# ---------- demonstration data ----------

def demo_series(ticker: str, days: int = 2600) -> pd.Series:
    """Deterministic made-up prices (same ticker -> same numbers). ONLY used when real data
    is unavailable; callers must label it as demonstration data."""
    seed = int(hashlib.md5(ticker.encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    if ticker.endswith("=X"):
        vol, drift, start = 0.06, 0.03, 80.0
    elif ticker.startswith("^"):
        vol, drift, start = 0.15, 0.11, 20000.0
    elif "GOLD" in ticker or ticker == "GC=F":
        vol, drift, start = 0.14, 0.10, 50.0
    elif "SILVER" in ticker or ticker == "SI=F":
        vol, drift, start = 0.24, 0.08, 70.0
    elif ticker.endswith("-USD"):
        vol, drift, start = 0.65, 0.30, 20000.0
    else:
        vol, drift, start = 0.20 + rng.random() * 0.15, 0.06 + rng.random() * 0.12, 200 + rng.random() * 3000
    dates = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=days)
    daily = rng.normal(drift / 252 - 0.5 * (vol / np.sqrt(252)) ** 2, vol / np.sqrt(252), days)
    jumps = rng.random(days) < 0.004                       # occasional sharp falls
    daily[jumps] -= rng.uniform(0.04, 0.09, jumps.sum())
    prices = start * np.exp(np.cumsum(daily))
    return pd.Series(prices, index=dates, name=ticker)


# ---------- cache ----------

def _read_cache(ticker: str) -> pd.Series:
    with database.db() as conn:
        rows = conn.execute("SELECT date, close FROM price_cache WHERE ticker=? ORDER BY date", (ticker,)).fetchall()
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series([r["close"] for r in rows], index=pd.to_datetime([r["date"] for r in rows]))
    return s


def _write_cache(ticker: str, series: pd.Series, name, currency) -> None:
    with database.db() as conn:
        conn.execute("DELETE FROM price_cache WHERE ticker=?", (ticker,))
        conn.executemany(
            "INSERT INTO price_cache (ticker, date, close) VALUES (?, ?, ?)",
            [(ticker, d.strftime("%Y-%m-%d"), float(v)) for d, v in series.items()],
        )
        conn.execute(
            "INSERT INTO fetch_log (ticker, fetched_at, source, name, currency, error) VALUES (?, ?, 'yahoo', ?, ?, NULL) "
            "ON CONFLICT(ticker) DO UPDATE SET fetched_at=excluded.fetched_at, source='yahoo', "
            "name=COALESCE(excluded.name, fetch_log.name), currency=COALESCE(excluded.currency, fetch_log.currency), error=NULL",
            (ticker, database.now_iso(), name, currency),
        )


def _log(ticker: str) -> dict | None:
    with database.db() as conn:
        row = conn.execute("SELECT * FROM fetch_log WHERE ticker=?", (ticker,)).fetchone()
    return dict(row) if row else None


def _log_error(ticker: str, error: str) -> None:
    with database.db() as conn:
        conn.execute(
            "INSERT INTO fetch_log (ticker, fetched_at, source, error) VALUES (?, ?, 'none', ?) "
            "ON CONFLICT(ticker) DO UPDATE SET error=excluded.error",
            (ticker, database.now_iso(), error[:300]),
        )


def _age_hours(iso: str) -> float:
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds() / 3600


def load_series(ticker: str, cache_hours: float = 6, force: bool = False) -> tuple[pd.Series, dict]:
    """Return (prices in the asset's own currency, meta). Meta says where the data came from."""
    ticker = clean_ticker(ticker)
    log = _log(ticker)
    cached = _read_cache(ticker)
    fresh = log and log["source"] == "yahoo" and not cached.empty and _age_hours(log["fetched_at"]) < cache_hours

    if fresh and not force:
        return cached, _meta(ticker, log, "cache", is_demo=False)

    try:
        if not force and _recent_failure(ticker):
            raise DataError("recent download failed; waiting before retrying")
        series = _download_yahoo(ticker)
        _clear_failed(ticker)
        name, currency = (log or {}).get("name"), (log or {}).get("currency")
        if not name or not currency:
            yname, ycur = _yahoo_meta(ticker)
            name, currency = name or yname, currency or ycur
        _write_cache(ticker, series, name, currency)
        return series, _meta(ticker, _log(ticker), "yahoo", is_demo=False)
    except Exception as exc:
        if "waiting before retrying" not in str(exc):
            _mark_failed(ticker)
            _log_error(ticker, str(exc))
            logger.warning("Price download failed for %s: %s: %s", ticker, type(exc).__name__, exc)
        if not cached.empty:                                   # stale but real data
            meta = _meta(ticker, log, "cache", is_demo=False)
            meta["warning"] = f"Could not refresh {ticker}; using prices saved on {log['fetched_at'][:16].replace('T', ' ')} UTC."
            return cached, meta
        if ALLOW_DEMO_DATA:
            meta = _meta(ticker, None, "demo", is_demo=True)
            meta["warning"] = f"Yahoo Finance could not be reached for {ticker}. Showing DEMONSTRATION data, not real prices."
            return demo_series(ticker), meta
        # Full error is logged above; the user only sees a plain message.
        raise DataError(f"Could not download prices for {ticker}. Check the symbol and your internet connection.")


def _meta(ticker: str, log: dict | None, source: str, is_demo: bool) -> dict:
    return {
        "ticker": ticker,
        "name": (log or {}).get("name") or CATALOG.get(ticker) or ticker,
        "currency": (log or {}).get("currency") or guess_currency(ticker),
        "source": source,
        "is_demo": is_demo,
        "last_updated": None if is_demo else (log or {}).get("fetched_at"),
        "warning": None,
    }


# ---------- currency conversion ----------

def to_inr(series: pd.Series, currency: str, cache_hours: float = 6) -> tuple[pd.Series, list[dict]]:
    """Convert a price series to rupees using Yahoo's <CUR>INR=X exchange rate."""
    currency = (currency or "INR").upper()
    if currency == "INR":
        return series, []
    fx, fx_meta = load_series(f"{currency}INR=X", cache_hours)
    fx = fx.reindex(series.index.union(fx.index)).ffill().reindex(series.index)
    converted = (series * fx).dropna()
    return converted, [fx_meta]


def prices_inr(tickers: list[str], cache_hours: float = 6, force: bool = False) -> tuple[pd.DataFrame, dict, list[str]]:
    """Load several tickers, convert to INR and align them on common trading days.

    Returns (DataFrame of prices, meta per ticker, list of warnings). A ticker that
    fails completely is left out with a warning instead of crashing the whole analysis.
    """
    columns, metas, warnings = {}, {}, []
    for t in tickers:
        try:
            s, meta = load_series(t, cache_hours, force)
            s, fx_metas = to_inr(s, meta["currency"], cache_hours)
            for fm in fx_metas:
                if fm["is_demo"]:
                    meta["is_demo"] = True
                    meta["warning"] = meta["warning"] or f"Exchange rate for {meta['currency']} is demonstration data."
            columns[t] = s
            metas[t] = meta
            if meta["warning"]:
                warnings.append(meta["warning"])
        except DataError as exc:
            warnings.append(str(exc))
    if not columns:
        return pd.DataFrame(), metas, warnings
    df = pd.DataFrame(columns).sort_index()
    df = df.ffill(limit=5)              # fill short gaps such as one-off holidays
    return df, metas, warnings


def validate_ticker(raw: str, cache_hours: float = 6) -> dict:
    """Check that a symbol looks valid and that prices exist for it."""
    ticker = clean_ticker(raw)
    if not TICKER_RE.match(ticker):
        return {"valid": False, "ticker": ticker, "reason": "Use a Yahoo Finance symbol such as RELIANCE.NS, ^NSEI or GOLDBEES.NS."}
    try:
        s, meta = load_series(ticker, cache_hours)
    except DataError as exc:
        return {"valid": False, "ticker": ticker, "reason": str(exc)}
    if len(s.dropna()) < 2:
        return {"valid": False, "ticker": ticker, "reason": f"Not enough price history for {ticker}."}
    inr, _ = to_inr(s, meta["currency"], cache_hours)
    return {
        "valid": True, "ticker": ticker, "name": meta["name"], "currency": meta["currency"],
        "last_price": float(s.iloc[-1]), "last_price_inr": float(inr.iloc[-1]) if len(inr) else None,
        "last_date": s.index[-1].strftime("%Y-%m-%d"), "history_days": int(len(s)),
        "is_demo": meta["is_demo"], "verified": not meta["is_demo"], "warning": meta["warning"],
    }


def search(query: str, limit: int = 8) -> list[dict]:
    """Search Yahoo Finance; fall back to the built-in list when offline."""
    q = query.strip()
    if not q:
        return []
    results = []
    try:
        import yfinance as yf
        quotes = yf.Search(q, max_results=limit).quotes
        for item in quotes:
            sym = item.get("symbol")
            if sym:
                results.append({"ticker": sym, "name": item.get("shortname") or item.get("longname") or sym,
                                "exchange": item.get("exchange", ""), "source": "yahoo"})
    except Exception:
        pass
    if not results:
        ql = q.lower()
        for sym, name in CATALOG.items():
            if ql in sym.lower() or ql in name.lower():
                results.append({"ticker": sym, "name": name, "exchange": "NSE" if sym.endswith(".NS") else "", "source": "built-in list"})
    return results[:limit]


def clear_cache(tickers: list[str] | None = None) -> int:
    """Mark cached prices as old so the next request downloads them again.
    None = every ticker; an empty list = nothing (it must never mean "everything")."""
    if tickers is not None and len(tickers) == 0:
        return 0
    if tickers is None:
        _clear_failed()
    else:
        for t in tickers:
            _clear_failed(t)
    with database.db() as conn:
        if tickers:
            q = ",".join("?" * len(tickers))
            cur = conn.execute(f"UPDATE fetch_log SET fetched_at='2000-01-01T00:00:00+00:00' WHERE ticker IN ({q})", tickers)
        else:
            cur = conn.execute("UPDATE fetch_log SET fetched_at='2000-01-01T00:00:00+00:00'")
        return cur.rowcount


# ---------- live (intraday) prices ----------
# Yahoo Finance quotes for NSE/BSE are usually delayed by about 15 minutes; outside
# market hours (09:15-15:30 IST) the last session's prices are returned.
LIVE_TTL_SECONDS = 25          # several browser tabs share one download per ticker
_live_cache: "OrderedDict[str, tuple[float, pd.Series]]" = OrderedDict()


def _download_intraday(tickers: list[str]) -> dict[str, pd.Series]:
    """One request for all tickers: 1-minute closes of the latest trading session."""
    import yfinance as yf
    df = yf.download(tickers, period="1d", interval="1m", group_by="ticker", auto_adjust=False,
                     progress=False, threads=False)
    out = {}
    if df is None or df.empty:
        return out
    for t in tickers:
        try:
            close = df[t]["Close"] if isinstance(df.columns, pd.MultiIndex) else df["Close"]
            close = close.dropna()
            if not close.empty:
                out[t] = close.astype(float)
        except KeyError:
            pass
    return out


def intraday(tickers: list[str]) -> dict[str, pd.Series]:
    """Latest-session 1-minute prices per ticker (cached for a few seconds). Missing = unavailable."""
    tickers = [clean_ticker(t) for t in tickers if TICKER_RE.match(clean_ticker(t))]
    now = time.time()
    with _lock:
        need = [t for t in tickers if now - _live_cache.get(t, (0, None))[0] > LIVE_TTL_SECONDS]
    if need:
        try:
            fresh = _download_intraday(need)            # network call: done outside the lock
        except Exception as exc:
            logger.warning("Live price download failed: %s: %s", type(exc).__name__, exc)
            fresh = {}
        with _lock:
            for t in need:
                if t in fresh:
                    _live_cache[t] = (now, fresh[t])
                    _live_cache.move_to_end(t)
            while len(_live_cache) > _MAX_TRACKED:
                _live_cache.popitem(last=False)
    with _lock:
        return {t: _live_cache[t][1] for t in tickers if t in _live_cache}


def live_quotes(tickers: list[str], cache_hours: float = 6) -> list[dict]:
    """Last traded price, change vs the previous day's close, and time of the last trade."""
    data = intraday(tickers)
    out = []
    for raw in tickers:
        t = clean_ticker(raw)
        s = data.get(t)
        if s is None:
            out.append({"ticker": t, "available": False})
            continue
        last_time = s.index[-1]
        prev = None
        try:
            daily, meta = load_series(t, cache_hours)
            if not meta["is_demo"]:
                before = daily[daily.index < pd.Timestamp(last_time.date())]
                prev = float(before.iloc[-1]) if len(before) else None
        except DataError:
            pass
        price = float(s.iloc[-1])
        out.append({
            "ticker": t, "available": True, "name": CATALOG.get(t, t), "price": price, "prev_close": prev,
            "change": price - prev if prev else None, "change_pct": price / prev - 1 if prev else None,
            "time": last_time.isoformat(),
            "market_open": (pd.Timestamp.now(tz=last_time.tz) - last_time).total_seconds() < 30 * 60,
        })
    return out
