import numpy as np
import pandas as pd
import pytest

from app.services.returns import log_returns, log_to_simple, simple_returns, simple_to_log
from app.services.risk_engine import metrics as m


@pytest.fixture
def linear_returns():
    # -5.0% ... +5.0% in 0.1% steps (101 points)
    return pd.Series(np.linspace(-0.05, 0.05, 101))


def test_var_known_answer(linear_returns):
    # 5th percentile of the grid is exactly -4.5%
    assert m.var_historical(linear_returns, 0.95) == pytest.approx(0.045)
    assert m.var_historical(linear_returns, 0.99) == pytest.approx(0.049)


def test_cvar_known_answer_and_ordering(linear_returns):
    # tail = {-5.0, -4.9, ..., -4.5}% -> mean -4.75%
    assert m.cvar_historical(linear_returns, 0.95) == pytest.approx(0.0475)
    for c in (0.95, 0.99):
        assert m.cvar_historical(linear_returns, c) >= m.var_historical(linear_returns, c)


def test_var_too_few_points_is_nan():
    assert np.isnan(m.var_historical(pd.Series([0.01] * 5)))
    assert np.isnan(m.cvar_historical(pd.Series(dtype=float)))


def test_drawdown_known_answer():
    prices = pd.Series([100.0, 120.0, 90.0, 110.0, 60.0])
    dd = m.drawdown_series(prices)
    assert dd.iloc[2] == pytest.approx(-0.25)
    assert m.max_drawdown(prices) == pytest.approx(0.5)
    assert m.current_drawdown(prices) == pytest.approx(0.5)
    assert m.current_drawdown(pd.Series([1.0, 2.0, 3.0])) == 0.0


def test_sharpe_known_answer():
    r = pd.Series([0.01, -0.005] * 126)  # 252 obs
    expected = (r.mean() * 252 - 0.03) / (r.std() * np.sqrt(252))
    assert m.sharpe_ratio(r) == pytest.approx(expected)
    assert np.isnan(m.sharpe_ratio(pd.Series([0.01] * 252)))  # zero vol


def test_sortino_known_answer():
    r = pd.Series([0.01, -0.005, 0.02, -0.01] * 63)
    down = r[r < 0]
    expected = (r.mean() * 252 - 0.03) / (down.std() * np.sqrt(252))
    assert m.sortino_ratio(r) == pytest.approx(expected)
    assert np.isnan(m.sortino_ratio(pd.Series([0.01, 0.02] * 100)))  # no downside


def test_rolling_volatility_constant_amplitude():
    r = pd.Series([0.01, -0.01] * 50)
    vol = m.current_volatility(r, 20)
    assert vol == pytest.approx(r.iloc[:20].std() * np.sqrt(252))


def test_risk_contribution_sums_to_one():
    rng = np.random.default_rng(0)
    df = pd.DataFrame(rng.normal(0, 0.01, (300, 3)), columns=list("ABC"))
    rc = m.risk_contribution(df, {"A": 0.5, "B": 0.3, "C": 0.2})
    assert sum(rc.values()) == pytest.approx(1.0)


def test_return_conversions_round_trip():
    prices = pd.Series([100.0, 102.0, 99.0, 105.0])
    s, lg = simple_returns(prices), log_returns(prices)
    assert np.allclose(log_to_simple(lg), s)
    assert np.allclose(simple_to_log(s), lg)
    assert s.iloc[0] == pytest.approx(0.02)
