"""Forecasting: GARCH(1,1) volatility and an experimental 5-day drop probability.

GARCH(1,1) in one sentence: tomorrow's variance = a long-run level + a share of today's
squared surprise (alpha) + a share of today's variance (beta). It captures "volatility
clustering": calm days follow calm days and stormy days follow stormy days.

5-day drop probability: a logistic-regression classifier that answers
"based on recent behaviour, how often were similar situations followed by a fall of
at least X% over the next 5 trading days?" It is a statistical estimate, NOT a prediction.
"""
import warnings

import numpy as np
import pandas as pd

TRADING_DAYS = 252


# ---------- GARCH(1,1) ----------

def garch_forecast(returns: pd.Series, horizon: int = 5, history_days: int = 250) -> dict:
    """Fit GARCH(1,1) to daily returns and forecast volatility for the next `horizon` days."""
    r = returns.dropna()
    if len(r) < 250:
        return {"available": False, "reason": f"GARCH needs at least 250 daily returns; only {len(r)} available."}
    try:
        from arch import arch_model
        # arch works best with returns in percent (e.g. 1.2 instead of 0.012).
        model = arch_model(r * 100, mean="Constant", vol="GARCH", p=1, q=1, dist="normal", rescale=False)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            res = model.fit(disp="off", show_warning=False)
        if res.convergence_flag != 0:
            return {"available": False, "reason": "The GARCH model did not converge on this data."}
        params = res.params
        omega, alpha, beta_ = float(params["omega"]), float(params["alpha[1]"]), float(params["beta[1]"])
        cond_vol = res.conditional_volatility / 100                         # daily, as a fraction
        fc = res.forecast(horizon=horizon, reindex=False)
        var_path = fc.variance.values[-1]                                    # percent^2
        daily_fc = np.sqrt(var_path) / 100
        last_date = r.index[-1]
        future_dates = pd.bdate_range(last_date + pd.Timedelta(days=1), periods=horizon)
        persistence = alpha + beta_
        long_run = np.sqrt(omega / (1 - persistence)) / 100 if persistence < 0.995 else None  # near-unit-root: long-run level is not meaningful
        hist = cond_vol.iloc[-history_days:]
        return {
            "available": True,
            "params": {"omega": omega, "alpha": alpha, "beta": beta_, "persistence": persistence},
            "long_run_daily_vol": long_run,
            "history": [{"date": d.strftime("%Y-%m-%d"), "daily_vol": float(v), "annual_vol": float(v * np.sqrt(TRADING_DAYS))}
                        for d, v in hist.items()],
            "forecast": [{"date": d.strftime("%Y-%m-%d"), "day": i + 1, "daily_vol": float(v),
                          "annual_vol": float(v * np.sqrt(TRADING_DAYS))} for i, (d, v) in enumerate(zip(future_dates, daily_fc))],
            "five_day_vol": float(np.sqrt(var_path.sum()) / 100),            # volatility of the 5-day total return
        }
    except Exception as exc:
        return {"available": False, "reason": f"GARCH fitting failed: {exc}"}


# ---------- 5-day drop probability ----------

FEATURE_INFO = {
    "ret_1": "Yesterday's return",
    "ret_5": "Return over the last 5 days",
    "ret_20": "Return over the last 20 days",
    "vol_10": "10-day volatility",
    "vol_20": "20-day volatility",
    "vol_ratio": "10-day vs 60-day volatility (rising stress)",
    "dd_60": "Distance below the 60-day high",
}


def build_features(returns: pd.Series) -> pd.DataFrame:
    """Features for day t use ONLY data up to and including day t (no look-ahead)."""
    r = returns.dropna()
    price = (1 + r).cumprod()
    f = pd.DataFrame(index=r.index)
    f["ret_1"] = r
    f["ret_5"] = price / price.shift(5) - 1
    f["ret_20"] = price / price.shift(20) - 1
    f["vol_10"] = r.rolling(10).std()
    f["vol_20"] = r.rolling(20).std()
    f["vol_ratio"] = r.rolling(10).std() / r.rolling(60).std()
    f["dd_60"] = price / price.rolling(60).max() - 1
    return f


def build_target(returns: pd.Series, threshold: float, horizon: int = 5) -> pd.Series:
    """Target for day t = 1 if the total return over days t+1 ... t+horizon is <= threshold.
    The last `horizon` days have no known future, so their target is NaN (unlabelled)."""
    r = returns.dropna()
    price = (1 + r).cumprod()
    future = price.shift(-horizon) / price - 1
    y = (future <= threshold).astype(float)
    y[future.isna()] = np.nan
    return y


def drop_probability(returns: pd.Series, threshold: float = -0.03, horizon: int = 5) -> dict:
    """Train on the past, test on the most recent period, then estimate today's probability."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, brier_score_loss, roc_auc_score
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    target_text = f"Portfolio falls {abs(threshold) * 100:.1f}% or more in total over the next {horizon} trading days."
    feats = build_features(returns)
    y = build_target(returns, threshold, horizon)
    data = feats.join(y.rename("y")).replace([np.inf, -np.inf], np.nan)
    latest_row = data[list(FEATURE_INFO)].dropna().iloc[-1:] if not data[list(FEATURE_INFO)].dropna().empty else None
    labelled = data.dropna()

    base = {"target": target_text, "threshold": threshold, "horizon": horizon,
            "features": [{"name": k, "description": v} for k, v in FEATURE_INFO.items()],
            "model": "Logistic regression with standardised features (scikit-learn)"}
    if len(labelled) < 300 or latest_row is None:
        return {**base, "available": False, "reason": f"Needs at least 300 labelled days; only {len(labelled)} available. Choose a longer analysis period."}
    positives = int(labelled["y"].sum())
    if positives < 15:
        return {**base, "available": False, "reason": f"Only {positives} past {horizon}-day drops of {abs(threshold) * 100:.1f}% or more: too few to learn from."}

    # Chronological split: first 75% to train, then skip `horizon` days so the training
    # targets (which look 5 days ahead) cannot overlap the test period, then test.
    split = int(len(labelled) * 0.75)
    train, test = labelled.iloc[:split], labelled.iloc[split + horizon:]
    X_cols = list(FEATURE_INFO)
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    evaluation = {"train_days": len(train), "test_days": len(test),
                  "train_period": [train.index[0].strftime("%Y-%m-%d"), train.index[-1].strftime("%Y-%m-%d")],
                  "test_period": [test.index[0].strftime("%Y-%m-%d"), test.index[-1].strftime("%Y-%m-%d")] if len(test) else None,
                  "base_rate_train": float(train["y"].mean()), "base_rate_test": float(test["y"].mean()) if len(test) else None}
    if train["y"].nunique() < 2:
        return {**base, "available": False, "reason": "The training period contains no drops, so the model cannot learn."}
    model.fit(train[X_cols], train["y"])
    if len(test) >= 30:
        p_test = model.predict_proba(test[X_cols])[:, 1]
        evaluation["brier_score"] = float(brier_score_loss(test["y"], p_test))
        evaluation["brier_baseline"] = float(brier_score_loss(test["y"], np.full(len(test), train["y"].mean())))
        evaluation["accuracy_at_50pct"] = float(accuracy_score(test["y"], p_test >= 0.5))
        evaluation["roc_auc"] = float(roc_auc_score(test["y"], p_test)) if test["y"].nunique() == 2 else None

    # Refit on all labelled history, then score the most recent day.
    model.fit(labelled[X_cols], labelled["y"])
    prob = float(model.predict_proba(latest_row[X_cols])[:, 1][0])
    coefs = model.named_steps["logisticregression"].coef_[0]
    drivers = sorted(({"feature": FEATURE_INFO[c], "value": float(latest_row[c].iloc[0]), "coef": float(w)}
                      for c, w in zip(X_cols, coefs)), key=lambda d: -abs(d["coef"]))
    return {**base, "available": True, "probability": prob, "as_of": latest_row.index[0].strftime("%Y-%m-%d"),
            "historical_frequency": float(labelled["y"].mean()), "evaluation": evaluation, "drivers": drivers[:4]}
