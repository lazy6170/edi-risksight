"""Runs the complete analysis for one portfolio by combining the data service and
the calculation modules. The result is a single JSON-ready dictionary that every
dashboard page reads from.
"""
import hashlib
import json
import threading
import time
from collections import OrderedDict

import numpy as np
import pandas as pd

from . import data_service, database
from .calculations import anomalies as anom
from .calculations import forecasting, scoring
from .calculations import risk_metrics as rm
from .calculations.risk_metrics import safe
from .config import ANALYSIS_PERIODS, BENCHMARK_TICKER

MIN_DAYS = 60
_cache: "OrderedDict[str, tuple[float, dict]]" = OrderedDict()   # recent results (LRU + TTL)
_cache_lock = threading.Lock()
CACHE_SECONDS = 300
CACHE_MAX_ENTRIES = 64
HISTORY_MIN_GAP_SECONDS = 600     # an unchanged score is saved to history at most once per 10 minutes


def _cache_get(key: str) -> dict | None:
    with _cache_lock:
        hit = _cache.get(key)
        if hit is None:
            return None
        if time.time() - hit[0] >= CACHE_SECONDS:
            del _cache[key]
            return None
        _cache.move_to_end(key)
        return hit[1]


def _cache_put(key: str, result: dict) -> None:
    with _cache_lock:
        _cache[key] = (time.time(), result)
        _cache.move_to_end(key)
        now = time.time()
        for k in [k for k, (t, _) in _cache.items() if now - t >= CACHE_SECONDS]:
            del _cache[k]
        while len(_cache) > CACHE_MAX_ENTRIES:
            _cache.popitem(last=False)


class AnalysisError(Exception):
    pass


def get_portfolio(portfolio_id: int) -> dict:
    with database.db() as conn:
        p = conn.execute("SELECT * FROM portfolios WHERE id=?", (portfolio_id,)).fetchone()
        if not p:
            raise AnalysisError("Portfolio not found.")
        assets = conn.execute("SELECT * FROM assets WHERE portfolio_id=? ORDER BY added_at", (portfolio_id,)).fetchall()
    return {**dict(p), "assets": database.rows_to_dicts(assets)}


def _dates(idx) -> list[str]:
    return [d.strftime("%Y-%m-%d") for d in idx]


def run_analysis(portfolio_id: int, period: str | None = None, force: bool = False, save_history: bool = True) -> dict:
    pf = get_portfolio(portfolio_id)
    settings = database.get_settings(pf["user_id"])
    period = period if period in ANALYSIS_PERIODS else settings["analysis_period"]
    key = hashlib.md5(json.dumps([portfolio_id, period, settings, pf["assets"], pf["capital"]], sort_keys=True, default=str).encode()).hexdigest()
    if not force:
        cached = _cache_get(key)
        if cached is not None:
            return cached
    result = _compute(pf, period, settings, force, save_history)
    _cache_put(key, result)
    return result


def _compute(pf: dict, period: str, settings: dict, force: bool, save_history: bool = True) -> dict:
    base = {"portfolio": {k: pf[k] for k in ("id", "name", "capital")}, "period": period,
            "generated_at": database.now_iso(), "settings": settings}
    if not pf["assets"]:
        return {**base, "empty": True, "message": "Add at least one asset to start the analysis."}

    tickers = [a["ticker"] for a in pf["assets"]]
    all_prices, metas, warnings = data_service.prices_inr(tickers + [BENCHMARK_TICKER], settings["cache_hours"], force)
    if all_prices.empty:
        raise AnalysisError("No price data could be loaded. " + " ".join(warnings))

    # ---- holdings at today's prices ----
    holdings, usable = [], []
    for a in pf["assets"]:
        t = a["ticker"]
        if t not in all_prices or all_prices[t].dropna().empty:
            warnings.append(f"{t} has no price data and was left out of the analysis.")
            continue
        s = all_prices[t].dropna()
        price, prev = float(s.iloc[-1]), float(s.iloc[-2]) if len(s) > 1 else float(s.iloc[-1])
        value, cost = a["quantity"] * price, a["quantity"] * a["cost_price"]
        holdings.append({"id": a["id"], "ticker": t, "name": metas[t]["name"], "currency": metas[t]["currency"],
                         "quantity": a["quantity"], "price": price, "price_date": s.index[-1].strftime("%Y-%m-%d"),
                         "value": value, "cost": cost, "pl": value - cost, "pl_pct": (value / cost - 1) if cost else None,
                         "day_change": price / prev - 1 if prev else None, "is_demo": metas[t]["is_demo"],
                         "input_mode": a["input_mode"], "input_value": a["input_value"]})
        if len(s) >= MIN_DAYS:
            usable.append(t)
        else:
            warnings.append(f"{t} has only {len(s)} days of history (needs {MIN_DAYS}); it is shown but left out of risk calculations.")
    total_value = sum(h["value"] for h in holdings)
    for h in holdings:
        h["weight"] = h["value"] / total_value if total_value else 0
    if not usable:
        raise AnalysisError("None of the assets has enough price history for risk analysis.")

    qty = {a["ticker"]: a["quantity"] for a in pf["assets"]}
    common = all_prices[usable].dropna()                         # days where every usable asset has a price
    if len(common) < MIN_DAYS:
        raise AnalysisError("The assets share too few common trading days. Remove the asset with the shortest history.")
    n_days = ANALYSIS_PERIODS[period]
    prices = common.iloc[-(n_days + 1):]

    # Portfolio value = today's quantities held through the period (buy-and-hold view).
    full_value = (common * pd.Series(qty)[usable]).sum(axis=1)
    value = full_value.loc[prices.index]
    port_ret = value.pct_change().dropna()
    full_port_ret = full_value.pct_change().dropna()
    rets = rm.daily_returns(prices)
    weights = pd.Series({h["ticker"]: h["value"] for h in holdings if h["ticker"] in usable})
    weights = weights / weights.sum()

    # ---- benchmark ----
    bench = {"ticker": BENCHMARK_TICKER, "name": metas.get(BENCHMARK_TICKER, {}).get("name", "Nifty 50"), "available": False}
    bench_ret = pd.Series(dtype=float)
    if BENCHMARK_TICKER in all_prices and not all_prices[BENCHMARK_TICKER].dropna().empty:
        bp = all_prices[BENCHMARK_TICKER].dropna()
        bp = bp.reindex(prices.index.union(bp.index)).ffill().reindex(prices.index)
        bench_ret = bp.pct_change().iloc[1:].fillna(0)   # same dates as the portfolio returns
        bench.update(available=True, cumulative_return=safe(bp.iloc[-1] / bp.iloc[0] - 1),
                     volatility=safe(rm.annualized_volatility(bench_ret)),
                     max_drawdown=safe(rm.max_drawdown(bp)["mdd"]), is_demo=metas[BENCHMARK_TICKER]["is_demo"])

    # ---- portfolio metrics ----
    dd = rm.max_drawdown(value)
    corr = rm.correlation_matrix(rets) if len(usable) > 1 else None
    avg_corr = None
    if corr is not None:
        mask = ~np.eye(len(corr), dtype=bool)
        avg_corr = float(corr.values[mask].mean())
    metrics = {
        "volatility": safe(rm.annualized_volatility(port_ret)),
        "var95": safe(rm.historical_var(port_ret, 0.95)),
        "cvar95": safe(rm.historical_cvar(port_ret, 0.95)),
        "max_drawdown": safe(dd["mdd"]),
        "mdd_peak": dd["peak"].strftime("%Y-%m-%d") if dd["peak"] is not None else None,
        "mdd_trough": dd["trough"].strftime("%Y-%m-%d") if dd["trough"] is not None else None,
        "beta": safe(rm.beta(port_ret, bench_ret)) if not bench_ret.empty else None,
        "cumulative_return": safe(value.iloc[-1] / value.iloc[0] - 1),
        "today_return": safe(port_ret.iloc[-1]) if len(port_ret) else None,
        "avg_correlation": safe(avg_corr),
        "observations": int(len(port_ret)),
        "start": prices.index[0].strftime("%Y-%m-%d"), "end": prices.index[-1].strftime("%Y-%m-%d"),
    }

    # ---- per-asset metrics ----
    contrib = rm.risk_contribution(rets, weights)
    assets_out = []
    for t in usable:
        r = rets[t]
        p = prices[t]
        assets_out.append({
            "ticker": t, "name": metas[t]["name"], "weight": safe(weights[t]),
            "volatility": safe(rm.annualized_volatility(r)), "var95": safe(rm.historical_var(r)),
            "cvar95": safe(rm.historical_cvar(r)), "max_drawdown": safe(rm.max_drawdown(p)["mdd"]),
            "beta": safe(rm.beta(r, bench_ret)) if not bench_ret.empty else None,
            "risk_contribution": safe(contrib[t]), "cumulative_return": safe(p.iloc[-1] / p.iloc[0] - 1),
        })

    # ---- machine learning and forecasting ----
    det_input = rets.copy()
    det_input["PORTFOLIO"] = port_ret
    found = anom.detect_all(det_input, settings["zscore_threshold"], settings["iforest_contamination"])
    garch = forecasting.garch_forecast(port_ret if len(port_ret) >= 250 else full_port_ret.iloc[-500:])
    drop = forecasting.drop_probability(full_port_ret, settings["drop_threshold"])

    score_metrics = {"volatility": metrics["volatility"], "var95": metrics["var95"], "max_drawdown": metrics["max_drawdown"],
                     "drop_probability": drop.get("probability") if drop.get("available") else None}
    score = scoring.composite_score(score_metrics)
    score["reasons"] = scoring.reasons(score, {**score_metrics, "avg_correlation": avg_corr})
    trend = scoring.score_trend(full_port_ret.iloc[-(n_days + 126):])
    alerts = scoring.build_alerts(score_metrics, score, found, corr, trend, garch)

    is_demo = any(m["is_demo"] for t, m in metas.items() if t in usable or t == BENCHMARK_TICKER)
    sources = [{k: m[k] for k in ("ticker", "name", "source", "is_demo", "last_updated", "currency")} for m in metas.values()]
    last_updated = max((m["last_updated"] for m in metas.values() if m["last_updated"]), default=None)

    # rebase benchmark to the portfolio's starting value so both lines start together
    bench_line = None
    if bench["available"]:
        bl = (1 + bench_ret).cumprod() * value.iloc[0]
        bench_line = [safe(value.iloc[0], 2)] + [safe(v, 2) for v in bl.values]

    result = {
        **base, "empty": False, "is_demo": is_demo, "warnings": sorted(set(warnings)), "data_sources": sources,
        "last_updated": last_updated,
        "summary": {"total_value": total_value, "total_cost": sum(h["cost"] for h in holdings),
                    "today_return": metrics["today_return"],
                    "today_change_value": safe(total_value * metrics["today_return"] / (1 + metrics["today_return"]), 2) if metrics["today_return"] is not None else None,
                    "score": score["score"], "category": score["category"]},
        "holdings": holdings,
        "value_history": {"dates": _dates(value.index), "values": [safe(v, 2) for v in value.values], "benchmark": bench_line},
        "drawdown": {"dates": _dates(dd["series"].index), "values": [safe(v) for v in dd["series"].values]},
        "metrics": metrics, "assets": assets_out, "benchmark": bench,
        "correlation": {"labels": list(corr.columns), "matrix": [[safe(x, 3) for x in row] for row in corr.values]} if corr is not None else None,
        "asset_prices": {t: [safe(v, 4) for v in prices[t].values] for t in usable}, "asset_dates": _dates(prices.index),
        "anomalies": found, "garch": garch, "drop": drop, "score": score, "trend": trend, "alerts": alerts,
    }
    if save_history:
        _save_history(pf["id"], period, score, metrics, is_demo)
    result["saved_history"] = history(pf["id"])
    return result


def _save_history(portfolio_id: int, period: str, score: dict, metrics: dict, is_demo: bool) -> bool:
    """Add a history row, unless the same score was already saved for this portfolio and period
    in the last few minutes (re-opening a page should not flood the history). True if saved."""
    with database.db() as conn:
        last = conn.execute("SELECT created_at, score, category, is_demo FROM analysis_history "
                            "WHERE portfolio_id=? AND period=? ORDER BY id DESC LIMIT 1", (portfolio_id, period)).fetchone()
        if last and last["score"] == score["score"] and last["category"] == score["category"] \
                and last["is_demo"] == int(is_demo) and _seconds_since(last["created_at"]) < HISTORY_MIN_GAP_SECONDS:
            return False
        conn.execute(
            "INSERT INTO analysis_history (portfolio_id, created_at, period, score, category, is_demo, metrics_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (portfolio_id, database.now_iso(), period, score["score"], score["category"], int(is_demo), json.dumps(metrics)),
        )
    return True


def _seconds_since(iso: str) -> float:
    from datetime import datetime, timezone
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds()
    except ValueError:
        return float("inf")


def history(portfolio_id: int, limit: int = 50) -> list[dict]:
    with database.db() as conn:
        rows = conn.execute("SELECT id, created_at, period, score, category, is_demo FROM analysis_history "
                            "WHERE portfolio_id=? ORDER BY id DESC LIMIT ?", (portfolio_id, limit)).fetchall()
    return database.rows_to_dicts(rows)[::-1]


def invalidate() -> None:
    with _cache_lock:
        _cache.clear()
