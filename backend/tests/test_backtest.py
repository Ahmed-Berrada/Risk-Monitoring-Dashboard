import numpy as np
import pandas as pd
import pytest
from scipy import stats

from app.services.risk_engine.backtest import (
    backtest_var,
    christoffersen_independence,
    kupiec_pof,
    rolling_var_exceptions,
)


def test_kupiec_exact_coverage_not_rejected():
    res = kupiec_pof(n_obs=500, n_exceptions=25, confidence=0.95)
    assert res["lr"] == pytest.approx(0.0, abs=1e-9)
    assert res["p_value"] == pytest.approx(1.0)


def test_kupiec_zero_exceptions_known_answer():
    # LR = -2 * n * ln(1 - p) when x = 0
    res = kupiec_pof(250, 0, 0.95)
    assert res["lr"] == pytest.approx(-2 * 250 * np.log(0.95))
    assert res["p_value"] < 0.001


def test_kupiec_too_many_exceptions_rejected():
    assert kupiec_pof(250, 25, 0.95)["p_value"] < 0.01  # 10% vs 5%


def test_christoffersen_clustered_rejected_spread_not():
    clustered = np.zeros(400, dtype=int)
    clustered[100:110] = 1
    clustered[300:310] = 1
    spread = np.zeros(400, dtype=int)
    spread[::20] = 1  # same 5% rate, evenly spaced
    assert christoffersen_independence(clustered)["p_value"] < 0.01
    assert christoffersen_independence(spread)["p_value"] > 0.05


def test_christoffersen_no_hits_is_nan():
    assert np.isnan(christoffersen_independence(np.zeros(100))["p_value"])


def test_exceptions_use_only_past_data():
    # A crash on the last day cannot be in its own VaR window: must be a hit.
    r = pd.Series(np.full(300, 0.001))
    r.iloc[-1] = -0.5
    hits = rolling_var_exceptions(r, 0.95, window=252)
    assert hits.iloc[-1] == 1
    assert hits.iloc[:-1].sum() == 0


def test_backtest_iid_normal_is_calibrated():
    rng = np.random.default_rng(11)
    r = pd.Series(rng.normal(0, 0.01, 3000))
    res = backtest_var(r, 0.95, 252)
    assert res["n_obs"] == 3000 - 252
    assert 0.03 < res["exception_rate"] < 0.07
    assert res["kupiec_pof"]["p_value"] > 0.05
    assert res["christoffersen_independence"]["p_value"] > 0.05


def test_backtest_detects_vol_regime_break():
    # vol triples after the window: VaR calibrated on calm data is breached often
    rng = np.random.default_rng(1)
    r = pd.Series(np.concatenate([rng.normal(0, 0.005, 300), rng.normal(0, 0.02, 200)]))
    res = backtest_var(r, 0.99, 252)
    assert res["kupiec_reject_5pct"] is True
    assert res["exception_rate"] > 0.05


def test_backtest_too_short_returns_none():
    assert backtest_var(pd.Series(np.zeros(100)), 0.95, 252) is None
    assert stats.chi2.sf(0, 1) == 1.0
