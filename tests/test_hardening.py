"""Tests for the security hardening and bug-fix pass: input validation, export safety,
cache/database safety, security headers and rate limiting."""
import csv
import importlib
import io
import os

import pandas as pd
import pytest
from fastapi.testclient import TestClient

JSON = {"Content-Type": "application/json"}


@pytest.fixture(scope="module")
def ctx(tmp_path_factory):
    os.environ["DATABASE_PATH"] = str(tmp_path_factory.mktemp("db") / "hardening.db")
    from backend import config
    importlib.reload(config)
    from backend import auth, database, data_service, analysis_service, main
    for m in (database, data_service, analysis_service, auth, main):
        importlib.reload(m)
    main.auth.exchange_code = lambda code: {"sub": code, "email": f"{code}@example.com", "name": code.title(), "picture": ""}
    with TestClient(main.app) as c:
        _login(c, "carol-google-id")
        pid = c.get("/api/portfolios").json()[0]["id"]
        r = c.post(f"/api/portfolios/{pid}/assets", json={"ticker": "RELIANCE.NS", "mode": "amount", "value": 100000})
        assert r.status_code == 201, r.text
        yield {"c": c, "pid": pid, "main": main, "ds": data_service, "an": analysis_service, "db": database}


def _login(c, sub):
    r = c.post("/api/auth/google", json={"code": sub}, headers={"X-Requested-With": "XmlHttpRequest"})
    assert r.status_code == 200, r.text


# ---------- 1. input validation and safe maths ----------

@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", "1e13"])
def test_portfolio_capital_rejects_nan_inf_and_huge(ctx, bad):
    c, pid = ctx["c"], ctx["pid"]
    body = '{"name": "x", "capital": %s}' % bad
    assert c.post("/api/portfolios", content=body, headers=JSON).status_code == 422
    assert c.put(f"/api/portfolios/{pid}", content=body, headers=JSON).status_code == 422


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "1e13"])
def test_asset_value_rejects_nan_inf_and_huge(ctx, bad):
    c, pid = ctx["c"], ctx["pid"]
    body = '{"ticker": "TCS.NS", "mode": "amount", "value": %s}' % bad
    assert c.post(f"/api/portfolios/{pid}/assets", content=body, headers=JSON).status_code == 422


@pytest.mark.parametrize("field", ["drop_threshold", "zscore_threshold", "iforest_contamination", "cache_hours"])
def test_settings_reject_nan_and_inf(ctx, field):
    for bad in ("NaN", "Infinity", "-Infinity"):
        r = ctx["c"].put("/api/settings", content='{"%s": %s}' % (field, bad), headers=JSON)
        assert r.status_code == 422, (field, bad, r.text)
        assert r.json()["detail"][0]["msg"]           # readable message, no echo of the bad input


def test_update_asset_enforces_ticker(ctx):
    c, pid = ctx["c"], ctx["pid"]
    asset = c.get(f"/api/portfolios/{pid}").json()["assets"][0]
    assert asset["ticker"] == "RELIANCE.NS"
    url = f"/api/portfolios/{pid}/assets/{asset['id']}"
    # A different symbol must not be used to price this holding.
    r = c.put(url, json={"ticker": "TCS.NS", "mode": "amount", "value": 50000})
    assert r.status_code == 422 and "RELIANCE.NS" in r.json()["detail"]
    # Same symbol (any case) works, and the quantity comes from RELIANCE.NS's own price.
    price = c.get("/api/validate?ticker=RELIANCE.NS").json()["last_price_inr"]
    r = c.put(url, json={"ticker": "reliance.ns", "mode": "amount", "value": 50000})
    assert r.status_code == 200, r.text
    updated = next(a for a in r.json()["assets"] if a["id"] == asset["id"])
    assert updated["ticker"] == "RELIANCE.NS"
    assert updated["quantity"] == pytest.approx(50000 / price)


def test_refresh_pid_zero_is_404_and_does_not_clear_cache(ctx):
    c, db = ctx["c"], ctx["db"]
    with db.db() as conn:
        before = conn.execute("SELECT ticker, fetched_at FROM fetch_log ORDER BY ticker").fetchall()
    assert c.post("/api/data/refresh?pid=0").status_code == 404
    with db.db() as conn:
        after = conn.execute("SELECT ticker, fetched_at FROM fetch_log ORDER BY ticker").fetchall()
    assert [tuple(r) for r in before] == [tuple(r) for r in after]


def test_clear_cache_empty_list_changes_nothing(ctx):
    ds, db = ctx["ds"], ctx["db"]
    with db.db() as conn:
        conn.execute("DELETE FROM fetch_log WHERE ticker='ZZZ.NS'")
        conn.execute("INSERT INTO fetch_log (ticker, fetched_at, source) VALUES ('ZZZ.NS', '2030-01-01T00:00:00+00:00', 'yahoo')")
    assert ds.clear_cache([]) == 0
    with db.db() as conn:
        assert conn.execute("SELECT fetched_at FROM fetch_log WHERE ticker='ZZZ.NS'").fetchone()[0].startswith("2030")
        conn.execute("DELETE FROM fetch_log WHERE ticker='ZZZ.NS'")


def test_list_reports_404_for_unknown_or_foreign_portfolio(ctx):
    c, main, pid = ctx["c"], ctx["main"], ctx["pid"]
    assert c.get("/api/portfolios/999999/reports").status_code == 404
    other = TestClient(main.app)
    _login(other, "dave-google-id")
    assert other.get(f"/api/portfolios/{pid}/reports").status_code == 404
    assert c.get(f"/api/portfolios/{pid}/reports").status_code == 200


def test_validate_ticker_length_and_stock_range(ctx):
    c = ctx["c"]
    assert c.get("/api/validate?ticker=").status_code == 422
    assert c.get("/api/validate?ticker=" + "A" * 26).status_code == 422
    assert c.get("/api/stock/RELIANCE.NS/history?range=10y").status_code == 422
    assert c.get("/api/stock/RELIANCE.NS/history?range=1m").status_code == 200


def test_stock_history_guards_zero_and_empty(ctx, monkeypatch):
    c, ds = ctx["c"], ctx["ds"]
    meta = {"ticker": "ZERO.NS", "name": "Zero", "currency": "INR", "source": "cache", "is_demo": True, "last_updated": None, "warning": None}
    idx = pd.bdate_range("2025-01-01", periods=30)
    monkeypatch.setattr(ds, "load_series", lambda t, h=6, force=False: (pd.Series([0.0] + [10.0] * 29, index=idx), meta))
    r = c.get("/api/stock/ZERO.NS/history?range=3m")
    assert r.status_code == 200 and r.json()["stats"]["change"] is None
    monkeypatch.setattr(ds, "load_series", lambda t, h=6, force=False: (pd.Series(dtype=float), meta))
    assert c.get("/api/stock/ZERO.NS/history?range=3m").status_code == 502


def test_download_errors_are_not_leaked(ctx, monkeypatch):
    ds = ctx["ds"]
    def boom(ticker, retries=3):
        raise RuntimeError(r"internal detail C:\Users\secret\yfinance.py line 42")
    monkeypatch.setattr(ds, "_download_yahoo", boom)
    monkeypatch.setattr(ds, "ALLOW_DEMO_DATA", False)
    out = ds.validate_ticker("NOPE123.NS")
    assert not out["valid"] and "secret" not in out["reason"] and "NOPE123.NS" in out["reason"]


# ---------- 2. export security ----------

def test_pdf_with_markup_characters_in_names(ctx):
    c, pid = ctx["c"], ctx["pid"]
    assert c.put(f"/api/portfolios/{pid}", json={"name": "Tom & Jerry <tag> <b>", "capital": 500000}).status_code == 200
    r = c.get(f"/api/portfolios/{pid}/report.pdf")
    assert r.status_code == 200, r.text
    assert r.content[:4] == b"%PDF"


def test_build_pdf_escapes_every_dynamic_string(ctx):
    from backend.calculations import reports
    a = ctx["c"].get(f"/api/portfolios/{ctx['pid']}/dashboard").json()
    a["portfolio"]["name"] = "<para>broken & </i>"
    a["alerts"] = [{"title": "A < B", "message": "x & y <unclosed>", "tip": "</b>", "level": "high"}]
    a["score"]["reasons"] = ["<font color='red'>"]
    a["holdings"][0]["name"] = "AT&T <x>"
    a["drop"] = {"available": False, "reason": "bad <reason> & more"}
    assert reports.build_pdf(a)[:4] == b"%PDF"


def test_csv_formula_injection_is_neutralized(ctx):
    from backend.calculations import reports
    for v in ("=1+1", "+cmd", "-2+3", "@SUM(A1)", "\tx", "\rx"):
        assert reports.csv_cell(v) == "'" + v
    assert reports.csv_cell("RELIANCE.NS") == "RELIANCE.NS"
    assert reports.csv_cell(-0.05) == -0.05            # numbers stay numbers
    a = ctx["c"].get(f"/api/portfolios/{ctx['pid']}/dashboard").json()
    a["holdings"][0]["name"] = '=HYPERLINK("http://evil","click")'
    rows = list(csv.reader(io.StringIO(reports.build_csv(a, "holdings"))))
    assert rows[1][1].startswith("'=HYPERLINK")


def test_csv_export_endpoint(ctx):
    r = ctx["c"].get(f"/api/portfolios/{ctx['pid']}/export.csv?kind=holdings")
    assert r.status_code == 200 and r.text.startswith("ticker,name")


# ---------- 3. database and caches ----------

def test_sqlite_uses_wal_and_timeout(ctx):
    if ctx["db"].IS_POSTGRES:
        pytest.skip("SQLite settings; this run uses PostgreSQL (DATABASE_URL)")
    conn = ctx["db"].connect()
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] >= 30000
    finally:
        conn.close()


def test_analysis_cache_is_bounded(ctx):
    an = ctx["an"]
    an.invalidate()
    for i in range(an.CACHE_MAX_ENTRIES + 20):
        an._cache_put(f"k{i}", {"i": i})
    assert len(an._cache) == an.CACHE_MAX_ENTRIES
    assert an._cache_get("k0") is None and an._cache_get(f"k{an.CACHE_MAX_ENTRIES + 19}") == {"i": an.CACHE_MAX_ENTRIES + 19}
    an.invalidate()


def test_live_and_failure_caches_are_bounded(ctx, monkeypatch):
    ds = ctx["ds"]
    for i in range(ds._MAX_TRACKED + 50):
        ds._mark_failed(f"T{i}")
    assert len(ds._failed_at) == ds._MAX_TRACKED
    ds._clear_failed()
    many = [f"S{i}" for i in range(ds._MAX_TRACKED + 30)]
    monkeypatch.setattr(ds, "_download_intraday", lambda ts: {t: pd.Series([1.0]) for t in ts})
    ds.intraday(many)
    assert len(ds._live_cache) <= ds._MAX_TRACKED
    ds._live_cache.clear()


def test_history_is_not_flooded(ctx):
    c, pid, db = ctx["c"], ctx["pid"], ctx["db"]
    def count():
        with db.db() as conn:
            return conn.execute("SELECT COUNT(*) FROM analysis_history WHERE portfolio_id=?", (pid,)).fetchone()[0]
    ctx["an"].invalidate()
    n0 = count()
    assert c.get(f"/api/portfolios/{pid}/dashboard?period=1y&save_history=false").status_code == 200
    assert count() == n0                                    # quick check: nothing saved
    c.get(f"/api/portfolios/{pid}/dashboard?period=1y&refresh=true")
    n1 = count()
    assert n1 <= n0 + 1
    c.get(f"/api/portfolios/{pid}/dashboard?period=1y&refresh=true")
    assert count() == n1                                    # same score again within 10 min: no new row


# ---------- 5. HTTP hardening ----------

def test_security_headers(ctx):
    c = ctx["c"]
    for path in ("/", "/api/health", "/api/portfolios", "/static/js/api.js"):
        h = c.get(path).headers
        assert h["x-content-type-options"] == "nosniff"
        assert h["x-frame-options"] == "DENY"
        assert h["referrer-policy"] == "strict-origin-when-cross-origin"
        csp = h["content-security-policy"]
        assert "default-src 'self'" in csp and "https://accounts.google.com/gsi/client" in csp and "fonts.googleapis.com" in csp
    assert "no-store" in c.get("/api/portfolios").headers["cache-control"]
    assert TestClient(ctx["main"].app).get("/api/portfolios").headers["x-frame-options"] == "DENY"   # also on 401


def test_rate_limit_on_expensive_endpoints(ctx, monkeypatch):
    c, main, ds = ctx["c"], ctx["main"], ctx["ds"]
    monkeypatch.setattr(ds, "live_quotes", lambda syms, hours=6: [])
    main.reset_rate_limits()
    limit = next(l for p, b, l, w in main.RATE_LIMITS if b == "quotes")
    codes = [c.get("/api/live/quotes?tickers=TCS.NS").status_code for _ in range(limit + 1)]
    assert codes[:limit] == [200] * limit and codes[-1] == 429
    r = c.get("/api/live/quotes?tickers=TCS.NS")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    # another user has their own allowance; cheap endpoints are never limited
    other = TestClient(main.app)
    _login(other, "erin-google-id")
    assert other.get("/api/live/quotes?tickers=TCS.NS").status_code == 200
    assert c.get("/api/settings").status_code == 200
    main.reset_rate_limits()


def test_rate_limiter_unit(ctx):
    main = ctx["main"]
    main.reset_rate_limits()
    assert main.rate_limited("/api/settings", "u") is None
    for _ in range(10):
        assert main.rate_limited("/api/portfolios/1/report.pdf", "u") is None
    assert main.rate_limited("/api/portfolios/1/report.pdf", "u") >= 1
    assert main.rate_limited("/api/portfolios/1/report.pdf", "v") is None
    main.reset_rate_limits()
