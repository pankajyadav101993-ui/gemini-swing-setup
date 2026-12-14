"""
3-State Markov-Switching GARCH(1,1) / Gaussian Hidden Markov Model (HMM)
for quantitative NSE Market Regime detection (Bullish / Choppy / Bearish).

Uses:
- GARCH(1,1) recursion for conditional volatility sigma_t^2 = omega + alpha*r_{t-1}^2 + beta*sigma_{t-1}^2
- Log-space Baum-Welch EM + Forward-Backward filtering over [log_return, garch_vol, vix_level]
- Deterministic state ordering into Bullish (low-vol uptrend), Choppy (mixed), Bearish (high-vol stress)
"""

import math
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd


REGIME_NAMES: Tuple[str, str, str] = ("Bullish", "Choppy", "Bearish")


def _logsumexp(arr: np.ndarray, axis: Optional[int] = None) -> np.ndarray:
    m = np.max(arr, axis=axis, keepdims=True)
    res = m + np.log(np.sum(np.exp(arr - m), axis=axis, keepdims=True) + 1e-300)
    if axis is not None:
        return np.squeeze(res, axis=axis)
    return res


def _compute_garch11_vol(
    returns_pct: np.ndarray,
    alpha: float = 0.09,
    beta: float = 0.88,
) -> np.ndarray:
    """Compute conditional daily volatility (%) via GARCH(1,1) recursion."""
    n = len(returns_pct)
    if n == 0:
        return np.array([], dtype=float)
    uncond_var = float(np.var(returns_pct)) if n > 5 else 1.0
    uncond_var = max(uncond_var, 0.25)
    omega = max(1e-6, (1.0 - alpha - beta) * uncond_var)

    var_t = np.empty(n, dtype=float)
    var_t[0] = uncond_var
    for t in range(1, n):
        var_t[t] = omega + alpha * (returns_pct[t - 1] ** 2) + beta * var_t[t - 1]
    return np.sqrt(np.maximum(var_t, 1e-6))


def _gaussian_log_likelihood(X: np.ndarray, means: np.ndarray, vars_: np.ndarray) -> np.ndarray:
    """Diagonal Gaussian log emission probabilities shape (T, K)."""
    diff = X[:, None, :] - means[None, :, :]
    log_det = np.sum(np.log(2.0 * math.pi * vars_), axis=1)[None, :]
    quad = np.sum((diff ** 2) / vars_[None, :, :], axis=2)
    return -0.5 * (log_det + quad)


def fit_markov_regime_garch(
    nifty_df: pd.DataFrame,
    vix_df: Optional[pd.DataFrame] = None,
    n_iter: int = 22,
) -> Dict[str, Any]:
    """
    Fit a 3-state Gaussian HMM over Nifty 50 daily returns, GARCH(1,1) conditional volatility,
    and India VIX (when available), returning filtered state probabilities and transition matrix.
    """
    if nifty_df is None or len(nifty_df) < 40:
        return {
            "hmm_regime": "Choppy",
            "state_probs": {"Bullish": 33.33, "Choppy": 33.34, "Bearish": 33.33},
            "next_day_probs": {"Bullish": 33.33, "Choppy": 33.34, "Bearish": 33.33},
            "transition_matrix": {
                "Bullish": {"Bullish": 85.0, "Choppy": 12.0, "Bearish": 3.0},
                "Choppy": {"Bullish": 20.0, "Choppy": 65.0, "Bearish": 15.0},
                "Bearish": {"Bullish": 5.0, "Choppy": 20.0, "Bearish": 75.0},
            },
            "garch_vol_daily_pct": 1.0,
            "garch_vol_annualized_pct": 15.87,
            "persistence_days": {"Bullish": 6.7, "Choppy": 2.9, "Bearish": 4.0},
            "bars_used": 0,
            "model_notes": "Insufficient history for HMM/MS-GARCH estimation; using uniform prior.",
        }

    closes = nifty_df["close"].astype(float).to_numpy()
    log_ret = np.diff(np.log(np.maximum(closes, 1.0))) * 100.0
    garch_vol = _compute_garch11_vol(log_ret)

    # Align India VIX if provided, otherwise use 2-feature observation [ret, garch_vol]
    has_vix = vix_df is not None and len(vix_df) >= len(closes)
    if has_vix:
        vix_vals = vix_df["close"].astype(float).to_numpy()[-len(log_ret) :]
        X_raw = np.column_stack([log_ret, garch_vol, vix_vals])
    else:
        X_raw = np.column_stack([log_ret, garch_vol])

    T, D = X_raw.shape
    mu_x = np.mean(X_raw, axis=0)
    sd_x = np.maximum(np.std(X_raw, axis=0), 1e-4)
    X = (X_raw - mu_x) / sd_x

    K = 3
    # Deterministic quantile initialization across [return - vol] regime score
    score_series = X[:, 0] - 0.8 * X[:, 1]
    q66, q33 = np.quantile(score_series, [0.67, 0.33])
    init_labels = np.where(score_series >= q66, 0, np.where(score_series >= q33, 1, 2))

    means = np.zeros((K, D), dtype=float)
    vars_ = np.ones((K, D), dtype=float)
    for k in range(K):
        mask = init_labels == k
        if np.sum(mask) >= 3:
            means[k] = np.mean(X[mask], axis=0)
            vars_[k] = np.maximum(np.var(X[mask], axis=0), 0.15)
        else:
            means[k] = np.array([1.0 - k, k - 1.0] + ([k - 1.0] if D == 3 else []))

    pi = np.array([0.4, 0.4, 0.2], dtype=float)
    A = np.array(
        [
            [0.86, 0.11, 0.03],
            [0.18, 0.66, 0.16],
            [0.05, 0.20, 0.75],
        ],
        dtype=float,
    )

    # Baum-Welch EM in log-space
    gamma = np.full((T, K), 1.0 / K)
    for _ in range(n_iter):
        log_B = _gaussian_log_likelihood(X, means, vars_)
        log_A = np.log(np.maximum(A, 1e-12))
        log_pi = np.log(np.maximum(pi, 1e-12))

        # Forward pass (scaled log-alpha)
        log_alpha = np.zeros((T, K), dtype=float)
        log_alpha[0] = log_pi + log_B[0]
        for t in range(1, T):
            log_alpha[t] = _logsumexp(log_alpha[t - 1][:, None] + log_A, axis=0) + log_B[t]

        log_lik = float(_logsumexp(log_alpha[-1], axis=0))

        # Backward pass (log-beta)
        log_beta = np.zeros((T, K), dtype=float)
        for t in range(T - 2, -1, -1):
            log_beta[t] = _logsumexp(log_A + log_B[t + 1][None, :] + log_beta[t + 1][None, :], axis=1)

        log_gamma = log_alpha + log_beta
        log_gamma -= _logsumexp(log_gamma, axis=1)[:, None]
        gamma = np.exp(log_gamma)

        # Expected transitions xi_sum (K, K)
        xi_sum = np.zeros((K, K), dtype=float)
        for t in range(T - 1):
            log_xi_t = (
                log_alpha[t][:, None]
                + log_A
                + log_B[t + 1][None, :]
                + log_beta[t + 1][None, :]
                - log_lik
            )
            xi_sum += np.exp(log_xi_t)

        # M-step with slight Dirichlet smoothing for numerical stability
        pi = (gamma[0] + 1e-3) / np.sum(gamma[0] + 1e-3)
        A = (xi_sum + 0.05) / np.sum(xi_sum + 0.05, axis=1, keepdims=True)
        nk = np.maximum(np.sum(gamma, axis=0), 1e-3)
        means = (gamma.T @ X) / nk[:, None]
        diff = X[:, None, :] - means[None, :, :]
        vars_ = np.sum(gamma[:, :, None] * (diff ** 2), axis=0) / nk[:, None]
        vars_ = np.maximum(vars_, 0.12)

    # Order states deterministically: highest (mean_ret - 0.8 * mean_garch_vol) -> Bullish, Choppy, Bearish
    raw_means = means * sd_x[None, :] + mu_x[None, :]
    order_scores = raw_means[:, 0] - 0.8 * raw_means[:, 1]
    order_idx = np.argsort(-order_scores)  # descending

    A_ord = A[np.ix_(order_idx, order_idx)]
    # Filtered probability at latest bar T-1 using forward pass (causal, no future lookahead)
    log_B = _gaussian_log_likelihood(X, means, vars_)
    log_A = np.log(np.maximum(A, 1e-12))
    log_alpha = np.zeros((T, K), dtype=float)
    log_alpha[0] = np.log(np.maximum(pi, 1e-12)) + log_B[0]
    for t in range(1, T):
        log_alpha[t] = _logsumexp(log_alpha[t - 1][:, None] + log_A, axis=0) + log_B[t]
    filt_log = log_alpha[-1] - _logsumexp(log_alpha[-1], axis=0)
    filt_probs_raw = np.exp(filt_log)
    filt_probs = filt_probs_raw[order_idx]
    filt_probs = filt_probs / np.sum(filt_probs)

    next_probs = filt_probs @ A_ord
    next_probs = next_probs / np.sum(next_probs)

    best_k = int(np.argmax(filt_probs))
    hmm_regime = REGIME_NAMES[best_k]

    garch_daily = float(garch_vol[-1])
    garch_ann = garch_daily * math.sqrt(252.0)

    state_probs = {REGIME_NAMES[k]: round(float(filt_probs[k] * 100.0), 2) for k in range(K)}
    next_day_probs = {REGIME_NAMES[k]: round(float(next_probs[k] * 100.0), 2) for k in range(K)}
    trans_mat = {
        REGIME_NAMES[i]: {REGIME_NAMES[j]: round(float(A_ord[i, j] * 100.0), 2) for j in range(K)}
        for i in range(K)
    }
    persistence = {
        REGIME_NAMES[k]: round(1.0 / max(0.02, 1.0 - float(A_ord[k, k])), 2)
        for k in range(K)
    }
    state_stats = {
        REGIME_NAMES[k]: {
            "mean_daily_ret_pct": round(float(raw_means[order_idx[k], 0]), 3),
            "mean_garch_daily_vol_pct": round(float(raw_means[order_idx[k], 1]), 3),
            "mean_garch_ann_vol_pct": round(float(raw_means[order_idx[k], 1] * math.sqrt(252.0)), 2),
        }
        for k in range(K)
    }

    return {
        "hmm_regime": hmm_regime,
        "state_probs": state_probs,
        "next_day_probs": next_day_probs,
        "transition_matrix": trans_mat,
        "persistence_days": persistence,
        "state_stats": state_stats,
        "garch_vol_daily_pct": round(garch_daily, 2),
        "garch_vol_annualized_pct": round(garch_ann, 2),
        "bars_used": int(T),
        "uses_vix_feature": bool(has_vix),
        "model_notes": (
            f"3-State Gaussian HMM + GARCH(1,1) over {T} sessions: "
            f"P(Bullish)={state_probs['Bullish']:.1f}%, P(Choppy)={state_probs['Choppy']:.1f}%, "
            f"P(Bearish)={state_probs['Bearish']:.1f}%; GARCH Ann Vol={garch_ann:.2f}%."
        ),
    }
