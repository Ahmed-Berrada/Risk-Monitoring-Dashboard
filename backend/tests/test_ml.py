import numpy as np
import pandas as pd
import pytest

from app.services.ml.garch import fit_and_forecast, fit_garch, forecast_volatility
from app.services.ml.hmm import filtered_state_probs, fit_hmm


def simulate_garch(n=1500, omega=1e-6, alpha=0.1, beta=0.85, seed=3):
    rng = np.random.default_rng(seed)
    r = np.zeros(n)
    var = omega / (1 - alpha - beta)
    for t in range(n):
        r[t] = np.sqrt(var) * rng.standard_normal()
        var = omega + alpha * r[t] ** 2 + beta * var
    idx = pd.bdate_range("2018-01-01", periods=n)
    return pd.Series(r, index=idx)


def test_garch_fit_shape_and_params():
    r = simulate_garch()
    out = fit_and_forecast(r, horizon=7)
    assert out is not None
    assert len(out["forecast"]["forecast_vol"]) == 7
    assert len(out["conditional_vol"]["values"]) == len(r)
    p = out["forecast"]["params"]
    assert p["alpha"] > 0 and p["beta"] > 0
    assert 0.5 < p["persistence"] < 1.0  # true value 0.95
    assert all(v > 0 for v in out["forecast"]["forecast_vol"])


def test_garch_forecast_reverts_to_long_run_vol():
    r = simulate_garch()
    res = fit_garch(r)
    f = forecast_volatility(res, horizon=250)["forecast_vol"]
    long_run = np.sqrt(1e-6 / 0.05) * np.sqrt(252)  # true unconditional vol
    assert f[-1] == pytest.approx(long_run, rel=0.4)


def test_garch_insufficient_data():
    assert fit_garch(simulate_garch(n=100)) is None


def regime_data(seed=5):
    rng = np.random.default_rng(seed)
    calm = rng.normal(0.0005, 0.004, 700)
    wild = rng.normal(-0.001, 0.025, 300)
    r = np.concatenate([calm, wild])  # ends in the high-vol regime
    return pd.Series(r, index=pd.bdate_range("2015-01-01", periods=len(r)))


def test_hmm_current_regime_is_filtered_and_high_vol():
    res = fit_hmm(regime_data())
    assert res is not None
    assert res["current_regime_method"] == "filtered_forward"
    assert res["current_regime"] == "high_vol"
    probs = res["current_regime_probabilities"]
    assert sum(probs.values()) == pytest.approx(1.0, abs=1e-3)
    assert probs["high_vol"] > 0.8
    assert res["regime_series"]["method"] == "viterbi_in_sample"
    assert len(res["regime_series"]["filtered_labels"]) == 1000
    vols = [s["volatility"] for s in res["regime_stats"]]
    assert vols == sorted(vols)  # regimes ordered by volatility


def test_filtered_probs_have_no_lookahead():
    from hmmlearn.hmm import GaussianHMM

    clean = regime_data().values
    X = np.column_stack([clean, np.abs(clean)])
    model = GaussianHMM(3, covariance_type="full", n_iter=100, random_state=42).fit(X)
    full = filtered_state_probs(model, X)
    assert np.allclose(full.sum(axis=1), 1.0)
    # probabilities at t must not change when the future is removed
    assert np.allclose(filtered_state_probs(model, X[:500]), full[:500])
    # ...whereas smoothed posteriors (forward-backward) do depend on the future
    smoothed_prefix = model.predict_proba(X[:500])
    assert not np.allclose(smoothed_prefix, model.predict_proba(X)[:500])


def test_hmm_insufficient_data():
    assert fit_hmm(regime_data().iloc[:100]) is None
