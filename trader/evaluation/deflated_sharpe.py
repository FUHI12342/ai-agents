"""Deflated Sharpe Ratio — multiple-testing bias correction.

Reference: Bailey & Lopez de Prado (2014),
"The Deflated Sharpe Ratio: Correcting for Selection Bias,
Backtest Overfitting, and Non-Normality"
"""
from __future__ import annotations

import math
import numpy as np
from scipy import stats
from dataclasses import dataclass, asdict
from typing import Dict, Any


@dataclass(frozen=True)
class DeflatedSharpeResult:
    """Immutable deflated Sharpe ratio result."""
    observed_sharpe: float
    deflated_sharpe: float
    p_value: float
    is_significant: bool
    num_strategies_tested: int
    expected_max_sharpe: float   # E[max(SR)] under the null
    haircut_pct: float           # % reduction from observed SR

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def deflated_sharpe_ratio(
    observed_sharpe: float,
    num_strategies: int,
    num_observations: int,
    skewness: float = 0.0,
    kurtosis: float = 3.0,
    significance_level: float = 0.05,
) -> DeflatedSharpeResult:
    """Bailey & Lopez de Prado (2014) Deflated Sharpe Ratio.

    Corrects for multiple-testing bias when a Sharpe Ratio is selected from
    ``num_strategies`` alternatives.

    Parameters
    ----------
    observed_sharpe:
        The best (selected) annualised Sharpe Ratio.
    num_strategies:
        Total number of strategies / parameter combinations tested,
        including those that were discarded.
    num_observations:
        Length of the return series used to estimate the Sharpe Ratio.
    skewness:
        Sample skewness of the return series.
    kurtosis:
        Sample excess kurtosis of the return series (normal = 3).
    significance_level:
        Alpha level for the significance test (default 5%).

    Returns
    -------
    DeflatedSharpeResult
    """
    if num_strategies <= 0 or num_observations <= 0:
        return DeflatedSharpeResult(
            observed_sharpe=observed_sharpe,
            deflated_sharpe=0.0,
            p_value=1.0,
            is_significant=False,
            num_strategies_tested=max(num_strategies, 0),
            expected_max_sharpe=0.0,
            haircut_pct=100.0,
        )

    # ------------------------------------------------------------------
    # E[max(SR)] via Euler-Mascheroni approximation (Bailey & LdP eq. 4)
    # ------------------------------------------------------------------
    gamma_em = 0.5772156649015328  # Euler-Mascheroni constant
    if num_strategies > 1:
        log_n = math.log(num_strategies)
        e_max_sr = math.sqrt(2.0 * log_n) - (
            (math.log(math.pi) + gamma_em) / (2.0 * math.sqrt(2.0 * log_n))
        )
    else:
        e_max_sr = 0.0

    # ------------------------------------------------------------------
    # Standard error of the Sharpe Ratio (Lo 2002, generalised for non-normal)
    # excess kurtosis = kurtosis - 3 (pass population kurtosis, e.g. 3 for normal)
    # ------------------------------------------------------------------
    excess_kurt = kurtosis - 3.0
    sr2 = observed_sharpe ** 2
    sr_var = (
        1.0
        + 0.5 * sr2
        - skewness * observed_sharpe
        + (excess_kurt / 4.0) * sr2
    ) / max(num_observations - 1, 1)
    sr_std = math.sqrt(max(sr_var, 0.0))

    # ------------------------------------------------------------------
    # Deflated Sharpe statistic
    # ------------------------------------------------------------------
    if sr_std > 0:
        dsr_stat = (observed_sharpe - e_max_sr) / sr_std
        p_value = float(1.0 - stats.norm.cdf(dsr_stat))
    else:
        dsr_stat = 0.0
        p_value = 1.0

    deflated = round(dsr_stat, 4)

    # Haircut: how much the raw SR was reduced
    if observed_sharpe != 0:
        haircut = (observed_sharpe - deflated) / observed_sharpe * 100.0
    else:
        haircut = 100.0

    return DeflatedSharpeResult(
        observed_sharpe=round(observed_sharpe, 4),
        deflated_sharpe=deflated,
        p_value=round(p_value, 6),
        is_significant=p_value < significance_level,
        num_strategies_tested=num_strategies,
        expected_max_sharpe=round(e_max_sr, 4),
        haircut_pct=round(haircut, 2),
    )
