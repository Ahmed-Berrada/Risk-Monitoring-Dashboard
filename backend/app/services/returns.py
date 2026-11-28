"""
Single place where prices are turned into returns.

Convention used across the backend:
- Risk engine (VaR, CVaR, Sharpe, Sortino, beta, risk contribution, portfolio
  aggregation) works on SIMPLE returns: (P1 - P0) / P0. Simple returns are
  additive across assets, which is required for weighted portfolio returns.
- ML models (GARCH, HMM, anomaly detection) work on LOG returns: ln(P1 / P0).
  Log returns are additive across time and are the standard input for GARCH.

Always call `simple_returns` / `log_returns` on a price frame instead of
calling pct_change() or np.log() inline, and use `log_to_simple` /
`simple_to_log` when a conversion is genuinely needed.
"""

import numpy as np
import pandas as pd


def simple_returns(prices: pd.DataFrame | pd.Series) -> pd.DataFrame | pd.Series:
    """Simple returns (P1 - P0) / P0, first (NaN) row dropped."""
    return prices.pct_change().dropna()


def log_returns(prices: pd.DataFrame | pd.Series) -> pd.DataFrame | pd.Series:
    """Log returns ln(P1 / P0), first (NaN) row dropped."""
    return np.log(prices / prices.shift(1)).dropna()


def log_to_simple(r):
    """Convert log return(s) to simple return(s): exp(r) - 1."""
    return np.exp(r) - 1.0


def simple_to_log(r):
    """Convert simple return(s) to log return(s): ln(1 + r)."""
    return np.log1p(r)
