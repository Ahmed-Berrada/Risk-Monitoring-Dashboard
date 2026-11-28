"""
Hidden Markov Model (HMM) Regime Detection.

Uses a Gaussian HMM to classify market conditions into discrete
regimes based on return characteristics. This is a widely used
technique in quantitative finance for:

- Identifying bull / bear / crisis market states
- Adjusting risk limits based on current regime
- Regime-aware portfolio allocation

Typical 3-regime interpretation:
- Low-vol regime  → "calm" / bull market
- Medium-vol regime → "normal" / transition
- High-vol regime  → "stressed" / crisis

The model is fitted on 2D features: [daily_return, abs_return]
to capture both direction and magnitude of moves.
"""

import numpy as np
import pandas as pd
from hmmlearn.hmm import GaussianHMM

from scipy.special import logsumexp
from scipy.stats import multivariate_normal

import structlog

logger = structlog.get_logger(__name__)

# Regime labels ordered by volatility (ascending)
REGIME_LABELS = ["low_vol", "medium_vol", "high_vol"]
REGIME_DISPLAY = {
    "low_vol": "Calm",
    "medium_vol": "Normal",
    "high_vol": "Stressed",
}


def filtered_state_probs(model: GaussianHMM, X: np.ndarray) -> np.ndarray:
    """
    Filtered state probabilities P(state_t | x_1..x_t) via the forward algorithm.

    Unlike Viterbi decoding or predict_proba (forward-backward smoothing), the
    probability at time t only uses observations up to and including t, so there
    is no look-ahead in the state inference. Note the model PARAMETERS are still
    estimated on the full sample (see Limitations in the README).

    Returns an array of shape (T, n_components); rows sum to 1. State ids are
    the model's raw ids (not volatility-sorted).
    """
    n = model.n_components
    T = X.shape[0]
    log_b = np.column_stack([
        multivariate_normal(
            mean=model.means_[k], cov=model.covars_[k], allow_singular=True
        ).logpdf(X)
        for k in range(n)
    ]).reshape(T, n)
    log_pi = np.log(np.clip(model.startprob_, 1e-300, None))
    log_A = np.log(np.clip(model.transmat_, 1e-300, None))

    log_alpha = np.empty((T, n))
    log_alpha[0] = log_pi + log_b[0]
    log_alpha[0] -= logsumexp(log_alpha[0])
    for t in range(1, T):
        pred = logsumexp(log_alpha[t - 1][:, None] + log_A, axis=0)
        log_alpha[t] = pred + log_b[t]
        log_alpha[t] -= logsumexp(log_alpha[t])
    return np.exp(log_alpha)


def fit_hmm(
    returns: pd.Series,
    n_regimes: int = 3,
    n_iter: int = 200,
    min_obs: int = 504,
) -> dict | None:
    """
    Fit a Gaussian HMM to a return series and classify regimes.

    Uses 2 features: daily return + absolute return.
    Regimes are sorted by volatility (ascending) for interpretability.

    Args:
        returns: Daily returns (fractions)
        n_regimes: Number of hidden states (default 3)
        n_iter: Max EM iterations
        min_obs: Minimum observations (default 2 years)

    Returns:
        Dict with regime data, or None if fitting fails
    """
    clean = returns.dropna()
    if len(clean) < min_obs:
        logger.warning("hmm.insufficient_data", n=len(clean), min=min_obs)
        return None

    # Feature matrix: [return, |return|]
    X = np.column_stack([clean.values, np.abs(clean.values)])

    try:
        model = GaussianHMM(
            n_components=n_regimes,
            covariance_type="full",
            n_iter=n_iter,
            random_state=42,
            verbose=False,
        )
        model.fit(X)

        # Viterbi: most likely state path given the WHOLE sample. In-sample,
        # historical labelling only (uses future data); never use for "now".
        hidden_states = model.predict(X)

        # Filtered probabilities (forward algorithm, no look-ahead) for "now".
        filtered_raw = filtered_state_probs(model, X)

        # Sort regimes by their mean absolute return (volatility proxy)
        state_vols = []
        for i in range(n_regimes):
            mask = hidden_states == i
            state_vols.append(np.mean(np.abs(clean.values[mask])))

        # Map original state IDs to sorted order
        sorted_order = np.argsort(state_vols)
        state_map = {old: new for new, old in enumerate(sorted_order)}
        mapped_states = np.array([state_map[s] for s in hidden_states])

        # Current regime = most probable state under the FILTERED distribution
        # at the last observation (no look-ahead), in volatility-sorted order.
        filtered = filtered_raw[:, sorted_order]
        current_probs = filtered[-1]
        current_regime_idx = int(np.argmax(current_probs))
        current_regime = REGIME_LABELS[current_regime_idx] if current_regime_idx < len(REGIME_LABELS) else f"regime_{current_regime_idx}"

        # Transition matrix (reordered)
        transmat = model.transmat_[sorted_order][:, sorted_order]

        # Per-regime statistics
        regime_stats = []
        for i in range(n_regimes):
            mask = mapped_states == i
            regime_returns = clean.values[mask]
            label = REGIME_LABELS[i] if i < len(REGIME_LABELS) else f"regime_{i}"
            regime_stats.append({
                "regime": label,
                "display": REGIME_DISPLAY.get(label, label),
                "mean_return": round(float(np.mean(regime_returns)) * 252, 6),  # annualised
                "volatility": round(float(np.std(regime_returns)) * np.sqrt(252), 6),  # annualised
                "frequency": round(float(np.mean(mask)), 4),  # fraction of time in this regime
                "n_days": int(np.sum(mask)),
            })

        # Regime time series for plotting
        # NOTE: `regimes`/`labels` are Viterbi, in-sample historical labelling
        # (look-ahead). `filtered_labels` are the no-look-ahead equivalent.
        filtered_states = filtered.argmax(axis=1)
        regime_series = {
            "method": "viterbi_in_sample",
            "dates": [d.strftime("%Y-%m-%d") for d in clean.index],
            "regimes": [int(s) for s in mapped_states],
            "labels": [REGIME_LABELS[s] if s < len(REGIME_LABELS) else f"regime_{s}" for s in mapped_states],
            "filtered_labels": [REGIME_LABELS[s] if s < len(REGIME_LABELS) else f"regime_{s}" for s in filtered_states],
        }

        # Transition probabilities
        transitions = {}
        for i in range(n_regimes):
            from_label = REGIME_LABELS[i] if i < len(REGIME_LABELS) else f"regime_{i}"
            transitions[from_label] = {}
            for j in range(n_regimes):
                to_label = REGIME_LABELS[j] if j < len(REGIME_LABELS) else f"regime_{j}"
                transitions[from_label][to_label] = round(float(transmat[i, j]), 4)

        return {
            "current_regime": current_regime,
            "current_regime_display": REGIME_DISPLAY.get(current_regime, current_regime),
            "current_regime_method": "filtered_forward",
            "current_regime_probabilities": {
                (REGIME_LABELS[i] if i < len(REGIME_LABELS) else f"regime_{i}"): round(float(current_probs[i]), 4)
                for i in range(n_regimes)
            },
            "regime_stats": regime_stats,
            "transitions": transitions,
            "regime_series": regime_series,
            "n_regimes": n_regimes,
            "log_likelihood": round(float(model.score(X)), 2),
        }

    except Exception as e:
        logger.error("hmm.fit_failed", error=str(e))
        return None


def get_regime_summary(hmm_results: dict[str, dict]) -> dict:
    """
    Summarise regime detection across all assets.

    Args:
        hmm_results: Dict mapping ticker → HMM result dict

    Returns:
        Overall market regime assessment
    """
    if not hmm_results:
        return {"overall_regime": "unknown", "per_asset": {}}

    regimes = {}
    for ticker, result in hmm_results.items():
        if result is not None:
            regimes[ticker] = result["current_regime"]

    # Overall regime = most common among assets
    if regimes:
        from collections import Counter
        regime_counts = Counter(regimes.values())
        overall = regime_counts.most_common(1)[0][0]
    else:
        overall = "unknown"

    return {
        "overall_regime": overall,
        "overall_display": REGIME_DISPLAY.get(overall, overall),
        "per_asset": {
            ticker: {
                "regime": regime,
                "display": REGIME_DISPLAY.get(regime, regime),
            }
            for ticker, regime in regimes.items()
        },
    }
