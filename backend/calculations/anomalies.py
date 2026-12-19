"""Unusual price-movement detection with two methods.

A. Z-score (simple statistics)
   For each day we compare the return with the mean and standard deviation of the
   PREVIOUS 60 trading days (so we never use future information). If
   z = (return - mean) / std is below the threshold (default -2), the fall is unusual.

B. Isolation Forest (machine learning, scikit-learn)
   Each day is described by two features: its return and its 20-day rolling volatility.
   The model builds many random decision trees; days that get separated from the rest
   in very few splits are "isolated" and therefore unusual. It can flag unusual rises
   as well as falls, so we report the direction and never call a rise a crash.

Severity is based on how extreme the move is (in standard deviations), not on the method.
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

LOOKBACK = 60   # days used for the rolling mean/std in the Z-score method
VOL_WINDOW = 20


def _severity(z: float) -> str:
    a = abs(z)
    if a >= 4:
        return "High"
    if a >= 3:
        return "Medium"
    return "Low"


def _explain(ret: float, z: float, vol: float, typical_vol: float, method: str) -> str:
    direction = "fell" if ret < 0 else "rose"
    parts = [f"Price {direction} {abs(ret) * 100:.2f}% in one day, about {abs(z):.1f} standard deviations "
             f"{'below' if z < 0 else 'above'} its recent average move."]
    if typical_vol and vol and vol > 1.5 * typical_vol:
        parts.append(f"It happened while 20-day volatility ({vol * 100:.2f}% a day) was well above normal ({typical_vol * 100:.2f}%).")
    elif typical_vol and vol and vol < 0.75 * typical_vol and method == "Isolation Forest":
        parts.append("It stood out because the market had been unusually calm beforehand.")
    if abs(ret) < 0.03:
        parts.append("This is a statistical outlier, not necessarily a market crash.")
    return " ".join(parts)


def rolling_z(returns: pd.Series) -> pd.Series:
    """Z-score of each return versus the previous LOOKBACK days (shifted to avoid look-ahead)."""
    mean = returns.rolling(LOOKBACK, min_periods=30).mean().shift(1)
    std = returns.rolling(LOOKBACK, min_periods=30).std().shift(1)
    return (returns - mean) / std


def zscore_anomalies(returns: pd.Series, symbol: str, threshold: float = -2.0) -> list[dict]:
    """Flag NEGATIVE returns whose Z-score is below `threshold`."""
    r = returns.dropna()
    z = rolling_z(r)
    vol = r.rolling(VOL_WINDOW, min_periods=10).std()
    typical = float(r.std()) if len(r) > 2 else None
    out = []
    for d in z.index[(z < threshold) & (r < 0)]:
        out.append({
            "date": d.strftime("%Y-%m-%d"), "symbol": symbol, "return": float(r[d]), "zscore": float(z[d]),
            "method": "Z-score", "direction": "down", "severity": _severity(z[d]),
            "explanation": _explain(r[d], z[d], vol.get(d), typical, "Z-score"),
        })
    return out


def isolation_forest_anomalies(returns: pd.Series, symbol: str, contamination: float = 0.02,
                               random_state: int = 42) -> list[dict]:
    """Flag unusual days using IsolationForest on [return, 20-day volatility]."""
    r = returns.dropna()
    vol = r.rolling(VOL_WINDOW, min_periods=VOL_WINDOW).std()
    feats = pd.DataFrame({"ret": r, "vol": vol}).dropna()
    if len(feats) < 60:
        return []                                  # too little data for a meaningful model
    # Put both features on the same scale so neither dominates.
    X = (feats - feats.mean()) / feats.std().replace(0, 1)
    model = IsolationForest(n_estimators=200, contamination=contamination, random_state=random_state)
    labels = model.fit_predict(X.values)             # -1 = anomaly, 1 = normal
    scores = -model.score_samples(X.values)          # higher = more unusual
    z = rolling_z(r)
    typical = float(r.std())
    out = []
    for (d, row), lab, sc in zip(feats.iterrows(), labels, scores):
        if lab != -1:
            continue
        zz = z.get(d)
        if zz is None or np.isnan(zz):
            zz = (row["ret"] - r.mean()) / (typical or 1)
        out.append({
            "date": d.strftime("%Y-%m-%d"), "symbol": symbol, "return": float(row["ret"]), "zscore": float(zz),
            "method": "Isolation Forest", "direction": "down" if row["ret"] < 0 else "up",
            "severity": _severity(zz), "anomaly_score": float(sc),
            "explanation": _explain(row["ret"], zz, row["vol"], typical, "Isolation Forest"),
        })
    return out


def detect_all(returns: pd.DataFrame, z_threshold: float, contamination: float) -> list[dict]:
    """Run both methods on every column (asset or 'PORTFOLIO') and sort newest first."""
    found = []
    for col in returns.columns:
        series = returns[col]
        found += zscore_anomalies(series, col, z_threshold)
        found += isolation_forest_anomalies(series, col, contamination)
    found.sort(key=lambda a: (a["date"], a["symbol"]), reverse=True)
    return found
