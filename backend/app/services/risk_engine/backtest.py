"""
VaR backtesting.

Out-of-sample check of the historical-simulation VaR used by the risk engine:
for each day t the VaR is computed ONLY from the preceding `window` returns
(t-window .. t-1) and compared with the realised return on day t. A day where
the realised loss exceeds the VaR is an "exception" (a hit).

Tests implemented:
- Kupiec (1995) proportion-of-failures (POF): are there as many exceptions as
  the confidence level implies? LR_pof ~ chi2(1) under H0.
- Christoffersen (1998) independence: are exceptions serially independent
  (not clustered)? LR_ind ~ chi2(1) under H0.
- Conditional coverage = POF + independence, chi2(2).

Pure functions on simple returns (see app.services.returns). No I/O.
"""

import numpy as np
import pandas as pd
from scipy import stats

from app.services.risk_engine.metrics import var_historical


def _xlogy(x: float, y: float) -> float:
    """x * log(y) with the convention 0 * log(0) = 0."""
    return 0.0 if x == 0 else float(x * np.log(y))


def kupiec_pof(n_obs: int, n_exceptions: int, confidence: float = 0.95) -> dict:
    """Kupiec proportion-of-failures likelihood-ratio test."""
    p = 1.0 - confidence
    x, n = n_exceptions, n_obs
    if n <= 0:
        return {"lr": np.nan, "p_value": np.nan}
    pi_hat = x / n
    ll0 = _xlogy(n - x, 1 - p) + _xlogy(x, p)
    ll1 = _xlogy(n - x, 1 - pi_hat) + _xlogy(x, pi_hat)
    lr = max(-2.0 * (ll0 - ll1), 0.0)
    return {"lr": float(lr), "p_value": float(stats.chi2.sf(lr, df=1))}


def christoffersen_independence(hits: np.ndarray) -> dict:
    """Christoffersen independence test on a 0/1 exception sequence."""
    h = np.asarray(hits, dtype=int)
    if len(h) < 2:
        return {"lr": np.nan, "p_value": np.nan}
    prev, cur = h[:-1], h[1:]
    n00 = int(np.sum((prev == 0) & (cur == 0)))
    n01 = int(np.sum((prev == 0) & (cur == 1)))
    n10 = int(np.sum((prev == 1) & (cur == 0)))
    n11 = int(np.sum((prev == 1) & (cur == 1)))
    if n01 + n11 == 0:  # no exceptions: independence untestable
        return {"lr": np.nan, "p_value": np.nan}
    pi01 = n01 / (n00 + n01) if (n00 + n01) else 0.0
    pi11 = n11 / (n10 + n11) if (n10 + n11) else 0.0
    pi = (n01 + n11) / (n00 + n01 + n10 + n11)
    ll0 = _xlogy(n00 + n10, 1 - pi) + _xlogy(n01 + n11, pi)
    ll1 = (
        _xlogy(n00, 1 - pi01) + _xlogy(n01, pi01)
        + _xlogy(n10, 1 - pi11) + _xlogy(n11, pi11)
    )
    lr = max(-2.0 * (ll0 - ll1), 0.0)
    return {"lr": float(lr), "p_value": float(stats.chi2.sf(lr, df=1))}


def rolling_var_exceptions(
    returns: pd.Series, confidence: float = 0.95, window: int = 252
) -> pd.Series:
    """
    0/1 exception series. VaR for day t uses returns[t-window:t] only
    (strictly out-of-sample); exception if -return_t > VaR_t.
    """
    r = returns.dropna()
    hits = []
    idx = []
    for t in range(window, len(r)):
        var_t = var_historical(r.iloc[t - window : t], confidence)
        hits.append(int(-r.iloc[t] > var_t))
        idx.append(r.index[t])
    return pd.Series(hits, index=idx, dtype=int)


def backtest_var(
    returns: pd.Series, confidence: float = 0.95, window: int = 252
) -> dict | None:
    """Rolling historical-VaR backtest with Kupiec POF + Christoffersen tests."""
    hits = rolling_var_exceptions(returns, confidence, window)
    n = len(hits)
    if n == 0:
        return None
    x = int(hits.sum())
    pof = kupiec_pof(n, x, confidence)
    ind = christoffersen_independence(hits.values)
    if np.isnan(pof["lr"]) or np.isnan(ind["lr"]):
        cc_lr, cc_p = np.nan, np.nan
    else:
        cc_lr = pof["lr"] + ind["lr"]
        cc_p = float(stats.chi2.sf(cc_lr, df=2))

    def clean(v: float) -> float | None:
        return None if v is None or np.isnan(v) else round(float(v), 6)

    return {
        "confidence": confidence,
        "window_days": window,
        "n_obs": n,
        "n_exceptions": x,
        "expected_exceptions": round(n * (1 - confidence), 2),
        "exception_rate": round(x / n, 6),
        "kupiec_pof": {"lr": clean(pof["lr"]), "p_value": clean(pof["p_value"])},
        "christoffersen_independence": {"lr": clean(ind["lr"]), "p_value": clean(ind["p_value"])},
        "conditional_coverage": {"lr": clean(cc_lr), "p_value": clean(cc_p)},
        # Convention: reject H0 (model mis-specified) when p < 0.05
        "kupiec_reject_5pct": bool(pof["p_value"] < 0.05) if not np.isnan(pof["p_value"]) else None,
    }
