"""Unit tests for the calculation engine. Run with:  pytest -q
They use small hand-made price series whose correct answers we know."""
import numpy as np
import pandas as pd
import pytest

from backend.calculations import anomalies, forecasting, risk_metrics as rm, scoring


def series(values, start="2024-01-01"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def random_walk(n=800, vol=0.01, seed=1, drift=0.0003):
    rng = np.random.default_rng(seed)
    return series(100 * np.exp(np.cumsum(rng.normal(drift, vol, n))))


def test_daily_and_cumulative_returns():
    p = series([100, 110, 99])
    r = rm.daily_returns(p)
    assert r.round(4).tolist() == [0.10, -0.10]
    assert rm.cumulative_returns(r).iloc[-1] == pytest.approx(-0.01)


def test_max_drawdown_known_answer():
    p = series([100, 120, 90, 130, 104])
    out = rm.max_drawdown(p)
    assert out["mdd"] == pytest.approx(0.25)          # 120 -> 90
    assert out["peak"] == p.index[1] and out["trough"] == p.index[2]


def test_volatility_scaling():
    r = pd.Series([0.01, -0.01] * 50)
    assert rm.annualized_volatility(r) == pytest.approx(r.std() * np.sqrt(252))


def test_var_and_cvar():
    r = pd.Series(np.linspace(-0.05, 0.05, 101))     # evenly spread returns
    var = rm.historical_var(r, 0.95)
    cvar = rm.historical_cvar(r, 0.95)
    assert var == pytest.approx(0.045, abs=1e-6)
    assert cvar > var                                  # average of the tail is worse than its edge


def test_beta_of_scaled_series_is_scale():
    b = pd.Series(np.random.default_rng(0).normal(0, 0.01, 300))
    assert rm.beta(2 * b, b) == pytest.approx(2.0)


def test_risk_contributions_sum_to_one():
    rng = np.random.default_rng(3)
    rets = pd.DataFrame(rng.normal(0, 0.01, (400, 3)), columns=list("ABC"))
    w = pd.Series({"A": 0.5, "B": 0.3, "C": 0.2})
    assert rm.risk_contribution(rets, w).sum() == pytest.approx(1.0)


def test_zscore_flags_injected_crash():
    p = random_walk(300, 0.008)
    r = rm.daily_returns(p)
    r.iloc[200] = -0.08
    found = anomalies.zscore_anomalies(r, "TEST", -2)
    assert any(a["date"] == r.index[200].strftime("%Y-%m-%d") and a["severity"] == "High" for a in found)


def test_isolation_forest_returns_direction():
    r = rm.daily_returns(random_walk(400, 0.01))
    r.iloc[300] = -0.09
    found = anomalies.isolation_forest_anomalies(r, "TEST", 0.02)
    assert found and all(a["direction"] in ("up", "down") for a in found)
    assert any(a["date"] == r.index[300].strftime("%Y-%m-%d") for a in found)


def test_garch_handles_short_data():
    out = forecasting.garch_forecast(pd.Series(np.random.default_rng(1).normal(0, 0.01, 50)))
    assert out["available"] is False and "250" in out["reason"]


def test_garch_forecast_shape():
    r = rm.daily_returns(random_walk(700, 0.012))
    out = forecasting.garch_forecast(r)
    assert out["available"]
    assert len(out["forecast"]) == 5 and all(f["daily_vol"] > 0 for f in out["forecast"])


def test_drop_target_has_no_lookahead_in_features():
    r = rm.daily_returns(random_walk(400))
    feats = forecasting.build_features(r)
    r2 = r.copy()
    r2.iloc[-1] = 0.5                                   # change only the last day
    feats2 = forecasting.build_features(r2)
    # every row except the last must be unchanged: features never use future data
    pd.testing.assert_frame_equal(feats.iloc[:-1], feats2.iloc[:-1])
    y = forecasting.build_target(r, -0.03, 5)
    assert y.iloc[-5:].isna().all()                     # unknown future = unlabelled


def test_drop_probability_runs_chronologically():
    r = rm.daily_returns(random_walk(1500, 0.015, seed=7))
    out = forecasting.drop_probability(r, -0.03)
    assert out["available"], out.get("reason")
    ev = out["evaluation"]
    assert ev["train_period"][1] < ev["test_period"][0]  # test comes strictly after training
    assert 0 <= out["probability"] <= 1


def test_score_rescales_missing_metric():
    s = scoring.composite_score({"volatility": 0.30, "var95": 0.03, "max_drawdown": 0.275, "drop_probability": None})
    assert s["score"] == pytest.approx(50.0)            # each sub-score is exactly 50
    assert "not available" in s["note"].lower()
    assert scoring.category(34.9) == "Low" and scoring.category(50) == "Medium" and scoring.category(66) == "High"


def test_score_all_metrics_weights():
    s = scoring.composite_score({"volatility": 0.50, "var95": 0.01, "max_drawdown": 0.05, "drop_probability": 0.05})
    assert s["score"] == pytest.approx(30.0)            # only volatility (30%) is at 100
