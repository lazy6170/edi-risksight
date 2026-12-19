"""Core financial risk metrics.

Conventions used everywhere in this file:
- `prices` is a pandas Series (one asset) or DataFrame (many assets) indexed by date.
- `returns` are SIMPLE daily returns: (today / yesterday) - 1. A value of -0.02 means -2%.
- Losses (VaR, CVaR, drawdown) are returned as POSITIVE fractions: 0.05 means "a 5% loss".
"""
import numpy as np
import pandas as pd

TRADING_DAYS = 252


def daily_returns(prices: pd.Series | pd.DataFrame) -> pd.Series | pd.DataFrame:
    """Simple daily returns. The first day has no return, so it is dropped."""
    return prices.pct_change().dropna(how="all")


def cumulative_returns(returns: pd.Series) -> pd.Series:
    """Growth of 1 rupee: (1+r1)*(1+r2)*... - 1."""
    return (1 + returns).cumprod() - 1


def annualized_volatility(returns: pd.Series) -> float:
    """Standard deviation of daily returns scaled to a year (multiply by sqrt(252))."""
    r = returns.dropna()
    if len(r) < 2:
        return float("nan")
    return float(r.std(ddof=1) * np.sqrt(TRADING_DAYS))


def max_drawdown(prices: pd.Series) -> dict:
    """Largest fall from a previous peak to a later low.

    Returns the drawdown (positive fraction), the peak and trough dates, and the full
    drawdown series (0 at a new high, negative below it) for charting.
    """
    p = prices.dropna()
    if p.empty:
        return {"mdd": float("nan"), "peak": None, "trough": None, "series": pd.Series(dtype=float)}
    running_peak = p.cummax()
    dd = p / running_peak - 1
    trough = dd.idxmin()
    peak = p.loc[:trough].idxmax()
    return {"mdd": float(-dd.min()), "peak": peak, "trough": trough, "series": dd}


def historical_var(returns: pd.Series, confidence: float = 0.95) -> float:
    """Historical Value-at-Risk: the daily loss exceeded on only (1 - confidence) of days.
    At 95%, this is minus the 5th percentile of past daily returns."""
    r = returns.dropna()
    if len(r) < 20:
        return float("nan")
    return float(-np.percentile(r, (1 - confidence) * 100))


def historical_cvar(returns: pd.Series, confidence: float = 0.95) -> float:
    """Conditional VaR (Expected Shortfall): the AVERAGE loss on the days worse than VaR."""
    r = returns.dropna()
    if len(r) < 20:
        return float("nan")
    cutoff = np.percentile(r, (1 - confidence) * 100)
    tail = r[r <= cutoff]
    return float(-tail.mean())


def beta(asset_returns: pd.Series, benchmark_returns: pd.Series) -> float:
    """How much the asset moves when the benchmark moves 1%.
    beta = covariance(asset, benchmark) / variance(benchmark), on days both traded."""
    both = pd.concat([asset_returns, benchmark_returns], axis=1, join="inner").dropna()
    if len(both) < 30:
        return float("nan")
    a, b = both.iloc[:, 0], both.iloc[:, 1]
    var_b = b.var(ddof=1)
    if var_b == 0:
        return float("nan")
    return float(a.cov(b) / var_b)


def correlation_matrix(returns: pd.DataFrame) -> pd.DataFrame:
    """Pearson correlation of daily returns between every pair of assets."""
    return returns.corr()


def portfolio_returns(returns: pd.DataFrame, weights: pd.Series) -> pd.Series:
    """Daily portfolio return with weights held constant (rebalanced daily).
    This is the standard simplification used for risk measurement."""
    w = weights.reindex(returns.columns).fillna(0)
    return returns.mul(w, axis=1).sum(axis=1)


def risk_contribution(returns: pd.DataFrame, weights: pd.Series) -> pd.Series:
    """Share of total portfolio volatility coming from each asset (they add up to 1).

    Uses the Euler decomposition: contribution_i = w_i * (Cov @ w)_i / (w' Cov w).
    An asset can contribute more risk than its weight if it is volatile or highly
    correlated with the rest; a negative number means it reduces portfolio risk.
    """
    w = weights.reindex(returns.columns).fillna(0).values
    cov = returns.cov().values
    total_var = float(w @ cov @ w)
    if total_var <= 0:
        return pd.Series(np.nan, index=returns.columns)
    contrib = w * (cov @ w) / total_var
    return pd.Series(contrib, index=returns.columns)


def safe(x, digits: int = 6):
    """Turn numpy/NaN values into JSON-friendly Python numbers (NaN -> None)."""
    if x is None:
        return None
    try:
        xf = float(x)
    except (TypeError, ValueError):
        return None
    if np.isnan(xf) or np.isinf(xf):
        return None
    return round(xf, digits)
