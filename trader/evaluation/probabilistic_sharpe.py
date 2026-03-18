"""Probabilistic Sharpe Ratio (PSR) and Minimum Backtest Length.

From Bailey & Lopez de Prado (2012):
- PSR: Probability that the observed Sharpe Ratio exceeds a benchmark SR
- MinBTL: Minimum number of observations needed for statistical significance

The key insight is that the standard Sharpe Ratio estimator is biased when
returns exhibit skewness or excess kurtosis. PSR corrects for this by using
the full distribution of the estimator.

Reference:
    Bailey, D.H. & Lopez de Prado, M. (2012).
    "The Sharpe Ratio Efficient Frontier."
    Journal of Risk, 15(2), 3-44.
"""
from __future__ import annotations

import numpy as np
from scipy import stats
from dataclasses import dataclass, asdict
from typing import Dict, Any, Optional


@dataclass(frozen=True)
class PSRResult:
    """Immutable PSR computation result."""
    observed_sharpe: float
    benchmark_sharpe: float      # typically 0 or risk-free adjusted
    psr: float                   # Probability that true SR > benchmark SR
    is_significant: bool         # PSR >= significance_level (default 0.95)
    min_backtest_length: int     # Minimum observations for significance
    actual_observations: int
    has_enough_data: bool        # actual_observations >= min_backtest_length
    skewness: float
    kurtosis: float              # Regular (non-excess) kurtosis

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def probabilistic_sharpe_ratio(
    returns: np.ndarray,
    benchmark_sr: float = 0.0,
    significance_level: float = 0.95,
    annualisation_factor: Optional[float] = None,
) -> PSRResult:
    """Calculate Probabilistic Sharpe Ratio.

    PSR answers: what is the probability that the true Sharpe Ratio
    (population parameter) exceeds the benchmark SR, given the observed
    sample?

    Formula:
        PSR = Φ( (SR_hat - SR*) / σ(SR_hat) )

    where σ(SR_hat) = sqrt(
        (1 + 0.5*SR^2 - γ3*SR + (γ4-3)/4 * SR^2) / (T-1)
    )
    γ3 = sample skewness
    γ4 = sample kurtosis (non-excess, i.e. Normal = 3)

    Minimum Backtest Length:
        MinBTL = 1 + (1 + 0.5*SR^2 - γ3*SR + (γ4-3)/4*SR^2) * (z_α/(SR-SR*))^2

    Args:
        returns: 1-D array of period returns (not log-returns)
        benchmark_sr: The SR threshold to test against (default 0 = beat zero)
        significance_level: Confidence level for significance test (default 0.95)
        annualisation_factor: If provided, multiply SR by sqrt(factor).
                              E.g. 252 for daily->annual, 52 for weekly.
                              None means no annualisation (returns already annualised
                              or you want the raw per-period SR).

    Returns:
        PSRResult dataclass
    """
    returns = np.asarray(returns, dtype=np.float64).ravel()
    T = len(returns)

    # Minimum viable sample
    if T < 10:
        return PSRResult(
            observed_sharpe=0.0,
            benchmark_sharpe=benchmark_sr,
            psr=0.0,
            is_significant=False,
            min_backtest_length=999,
            actual_observations=T,
            has_enough_data=False,
            skewness=0.0,
            kurtosis=3.0,
        )

    mu = float(np.mean(returns))
    sigma = float(np.std(returns, ddof=1))

    # Per-period Sharpe
    sr_raw = mu / sigma if sigma > 0 else 0.0

    # Optionally annualise
    if annualisation_factor is not None and annualisation_factor > 0:
        sr = sr_raw * float(np.sqrt(annualisation_factor))
    else:
        sr = sr_raw

    # Higher moments (use per-period returns, not annualised SR, for the
    # moment correction — consistent with Bailey & LdP 2012)
    skew = float(stats.skew(returns))
    # fisher=False → regular kurtosis (Normal = 3, not excess kurtosis)
    kurt = float(stats.kurtosis(returns, fisher=False))

    # Variance of the SR estimator (Equation 7 in Bailey & LdP 2012)
    # Uses the un-annualised SR to stay consistent with derivation
    sr_var_numerator = (
        1.0
        + 0.5 * sr_raw ** 2
        - skew * sr_raw
        + (kurt - 3.0) / 4.0 * sr_raw ** 2
    )
    sr_std = float(np.sqrt(max(sr_var_numerator, 1e-12) / max(T - 1, 1)))

    # Scale benchmark to match annualisation
    if annualisation_factor is not None and annualisation_factor > 0:
        bm_adjusted = benchmark_sr / float(np.sqrt(annualisation_factor))
    else:
        bm_adjusted = benchmark_sr

    # PSR: use raw (per-period) quantities for the z-score so the units match
    sr_diff_raw = sr_raw - bm_adjusted
    if sr_std > 1e-12:
        z = sr_diff_raw / sr_std
        psr = float(stats.norm.cdf(z))
    else:
        psr = 0.5

    # Minimum Backtest Length (Equation 11 in Bailey & LdP 2012)
    z_alpha = float(stats.norm.ppf(significance_level))
    if abs(sr_diff_raw) > 1e-10:
        min_btl = int(
            np.ceil(1.0 + sr_var_numerator * (z_alpha / sr_diff_raw) ** 2)
        )
    else:
        min_btl = 99999

    min_btl = max(min_btl, 10)

    return PSRResult(
        observed_sharpe=round(sr, 4),
        benchmark_sharpe=round(benchmark_sr, 4),
        psr=round(psr, 4),
        is_significant=psr >= significance_level,
        min_backtest_length=min_btl,
        actual_observations=T,
        has_enough_data=T >= min_btl,
        skewness=round(skew, 4),
        kurtosis=round(kurt, 4),
    )


def deflated_sharpe_ratio(
    returns: np.ndarray,
    n_trials: int,
    benchmark_sr: float = 0.0,
    significance_level: float = 0.95,
) -> PSRResult:
    """Deflated Sharpe Ratio — adjusts for multiple-testing bias.

    When a strategy is the best of N tried configurations, the expected
    maximum SR grows with N even under the null of no alpha. DSR deflates
    the benchmark by the expected maximum of N i.i.d. standard normals.

    This is a thin wrapper around probabilistic_sharpe_ratio that sets the
    benchmark to the expected maximum SR over n_trials.

    Args:
        returns: 1-D array of period returns
        n_trials: Number of strategy configurations tested
        benchmark_sr: Base benchmark (default 0)
        significance_level: Confidence threshold

    Returns:
        PSRResult with deflated benchmark
    """
    if n_trials < 1:
        raise ValueError("n_trials must be >= 1")

    # Expected maximum of n_trials i.i.d. N(0,1) draws
    # Approximation: E[max] ≈ (1 - γ)*Φ^{-1}(1 - 1/n) + γ*Φ^{-1}(1 - 1/(n*e))
    # where γ is the Euler-Mascheroni constant ≈ 0.5772
    # Simpler bound: use E[max] ≈ sqrt(2 * ln(n_trials))
    euler_gamma = 0.5772156649
    n = float(n_trials)
    if n > 1:
        expected_max = (
            (1.0 - euler_gamma) * float(stats.norm.ppf(1.0 - 1.0 / n))
            + euler_gamma * float(stats.norm.ppf(1.0 - 1.0 / (n * np.e)))
        )
    else:
        expected_max = 0.0

    deflated_benchmark = benchmark_sr + expected_max
    return probabilistic_sharpe_ratio(
        returns, benchmark_sr=deflated_benchmark, significance_level=significance_level
    )
