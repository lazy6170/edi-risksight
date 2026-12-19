"""Composite 0-100 portfolio risk score, the reasons behind it, and risk alerts.

Scoring method (project methodology):
  1. Each metric is converted to a 0-100 sub-score by a straight line between a
     "low risk" anchor (0) and a "high risk" anchor (100), clipped to that range.
  2. Sub-scores are combined with fixed weights:
        Volatility 30%, VaR 25%, Maximum drawdown 20%, 5-day drop probability 25%.
  3. If a metric cannot be calculated, it is NOT replaced with a guess. It is left out
     and the remaining weights are scaled up so they still add to 100%. The screen shows
     which metrics were used.
Categories: 0-34 Low, 35-65 Medium, 66-100 High.
"""
import numpy as np
import pandas as pd

from .risk_metrics import annualized_volatility, historical_var, max_drawdown

COMPONENTS = [
    # key, label, weight, low anchor, high anchor, explanation of anchors
    ("volatility", "Annualized volatility", 0.30, 0.10, 0.50, "10% a year scores 0, 50% or more scores 100"),
    ("var95", "95% one-day VaR", 0.25, 0.01, 0.05, "1% daily VaR scores 0, 5% or more scores 100"),
    ("max_drawdown", "Maximum drawdown", 0.20, 0.05, 0.50, "5% drawdown scores 0, 50% or more scores 100"),
    ("drop_probability", "5-day drop probability", 0.25, 0.05, 0.50, "5% chance scores 0, 50% or more scores 100"),
]


def category(score: float | None) -> str | None:
    if score is None:
        return None
    if score < 35:
        return "Low"
    if score <= 65:
        return "Medium"
    return "High"


def normalize(value: float, low: float, high: float) -> float:
    return float(np.clip((value - low) / (high - low) * 100, 0, 100))


def composite_score(metrics: dict) -> dict:
    """metrics: dict with keys volatility, var95, max_drawdown, drop_probability (fractions or None)."""
    parts = []
    for key, label, weight, low, high, anchor in COMPONENTS:
        v = metrics.get(key)
        ok = v is not None and not (isinstance(v, float) and np.isnan(v))
        parts.append({"key": key, "label": label, "weight": weight, "value": v if ok else None,
                      "available": ok, "sub_score": normalize(v, low, high) if ok else None, "anchors": anchor})
    used = [p for p in parts if p["available"]]
    total_w = sum(p["weight"] for p in used)
    if not used:
        return {"score": None, "category": None, "components": parts, "note": "No metric could be calculated."}
    score = 0.0
    for p in parts:
        if p["available"]:
            p["effective_weight"] = p["weight"] / total_w
            p["contribution"] = p["sub_score"] * p["effective_weight"]
            score += p["contribution"]
        else:
            p["effective_weight"] = 0.0
            p["contribution"] = None
    missing = [p["label"] for p in parts if not p["available"]]
    note = None
    if missing:
        note = f"Not available: {', '.join(missing)}. The other weights were scaled up to total 100%."
    return {"score": round(score, 1), "category": category(score), "components": parts, "note": note}


def reasons(score_info: dict, metrics: dict) -> list[str]:
    """Plain-language reasons, starting with the biggest contributors."""
    out = []
    comps = sorted([c for c in score_info["components"] if c["available"]], key=lambda c: -c["contribution"])
    for c in comps[:3]:
        v = c["value"]
        level = "high" if c["sub_score"] >= 66 else "moderate" if c["sub_score"] >= 35 else "low"
        if c["key"] == "volatility":
            out.append(f"Volatility is {level}: the portfolio swings about {v * 100:.1f}% a year.")
        elif c["key"] == "var95":
            out.append(f"Daily loss risk is {level}: on 1 day in 20 it has lost {v * 100:.2f}% or more.")
        elif c["key"] == "max_drawdown":
            out.append(f"Drawdown is {level}: the worst fall from a peak was {v * 100:.1f}%.")
        elif c["key"] == "drop_probability":
            out.append(f"Short-term drop risk is {level}: the model estimates a {v * 100:.0f}% chance of a significant 5-day fall.")
    if metrics.get("avg_correlation") is not None and metrics["avg_correlation"] > 0.6:
        out.append(f"Holdings are highly correlated (average {metrics['avg_correlation']:.2f}), so they tend to fall together.")
    return out


def score_trend(portfolio_returns: pd.Series, window: int = 126, step: int = 21) -> list[dict]:
    """Rolling historical risk score using volatility, VaR and drawdown over 6-month windows.
    The drop probability is left out here (it would need a model refit at every point),
    so the remaining weights are rescaled exactly as in composite_score."""
    r = portfolio_returns.dropna()
    out = []
    for end in range(window, len(r) + 1, step):
        w = r.iloc[end - window:end]
        price = (1 + w).cumprod()
        m = {"volatility": annualized_volatility(w), "var95": historical_var(w, 0.95),
             "max_drawdown": max_drawdown(price)["mdd"], "drop_probability": None}
        s = composite_score(m)
        out.append({"date": w.index[-1].strftime("%Y-%m-%d"), "score": s["score"], "category": s["category"]})
    return out


def build_alerts(metrics: dict, score_info: dict, anomalies: list[dict], corr: pd.DataFrame | None,
                 history: list[dict], garch: dict) -> list[dict]:
    """Rule-based alerts with an educational note. They describe the past; none predicts prices."""
    alerts = []
    vol = metrics.get("volatility")
    if vol is not None and vol > 0.30:
        alerts.append({"level": "high", "title": "Unusually high volatility",
                       "message": f"Portfolio volatility is {vol * 100:.1f}% a year.",
                       "tip": "Higher volatility means wider swings in value. Spreading money across less related assets usually lowers it."})
    if garch.get("available") and garch.get("long_run_daily_vol"):
        f1 = garch["forecast"][0]["daily_vol"]
        if f1 > 1.3 * garch["long_run_daily_vol"]:
            alerts.append({"level": "medium", "title": "Volatility is above its long-run level",
                           "message": f"GARCH expects {f1 * 100:.2f}% daily volatility tomorrow versus a long-run {garch['long_run_daily_vol'] * 100:.2f}%.",
                           "tip": "Volatility tends to come in clusters; stressed periods often last several days."})
    mdd = metrics.get("max_drawdown")
    if mdd is not None and mdd > 0.20:
        alerts.append({"level": "high" if mdd > 0.35 else "medium", "title": "Significant historical drawdown",
                       "message": f"The portfolio fell {mdd * 100:.1f}% from a peak during this period.",
                       "tip": "Ask yourself whether you could hold through a fall of this size again."})
    recent = [a for a in anomalies if a["direction"] == "down"][:5]
    if recent:
        a = recent[0]
        alerts.append({"level": "medium" if a["severity"] != "High" else "high", "title": "Abnormal negative return detected",
                       "message": f"{a['symbol']} moved {a['return'] * 100:.2f}% on {a['date']} ({a['method']}, {a['severity'].lower()} severity).",
                       "tip": "One unusual day is not a trend. Check whether there was company or market news."})
    if corr is not None and len(corr) > 1:
        pairs = []
        cols = list(corr.columns)
        for i in range(len(cols)):
            for j in range(i + 1, len(cols)):
                if corr.iloc[i, j] > 0.8:
                    pairs.append(f"{cols[i]} and {cols[j]} ({corr.iloc[i, j]:.2f})")
        if pairs:
            alerts.append({"level": "medium", "title": "High correlation between assets",
                           "message": "These move almost together: " + "; ".join(pairs[:3]) + ".",
                           "tip": "Highly correlated holdings add less diversification than their number suggests."})
    if len(history) >= 2 and history[-1]["score"] is not None and history[-2]["score"] is not None:
        if history[-1]["score"] - history[-2]["score"] >= 10:
            alerts.append({"level": "medium", "title": "Risk score is increasing",
                           "message": f"The rolling risk score rose from {history[-2]['score']:.0f} to {history[-1]['score']:.0f} in the latest month.",
                           "tip": "Rising scores usually reflect rising volatility or a recent fall."})
    if not alerts:
        alerts.append({"level": "info", "title": "No major risk warnings",
                       "message": "None of the alert rules were triggered for this period.",
                       "tip": "Risk can change quickly; re-run the analysis regularly."})
    return alerts
