"""Tests for evaluation/deflated_sharpe.py."""
from __future__ import annotations

import math
import pytest

from trader.evaluation.deflated_sharpe import deflated_sharpe_ratio, DeflatedSharpeResult


# ---------------------------------------------------------------------------
# 1. Normal case — multiple strategies, good Sharpe
# ---------------------------------------------------------------------------

def test_normal_case_significant_sharpe():
    """High observed SR with few strategies tested should be significant."""
    result = deflated_sharpe_ratio(
        observed_sharpe=3.0,
        num_strategies=10,
        num_observations=500,
    )
    assert isinstance(result, DeflatedSharpeResult)
    assert result.is_significant
    assert result.p_value < 0.05
    assert result.haircut_pct < 100.0


# ---------------------------------------------------------------------------
# 2. Large strategy search → higher expected max SR → more haircut
# ---------------------------------------------------------------------------

def test_many_strategies_larger_haircut():
    low_result = deflated_sharpe_ratio(2.0, num_strategies=5, num_observations=500)
    high_result = deflated_sharpe_ratio(2.0, num_strategies=500, num_observations=500)

    assert high_result.expected_max_sharpe > low_result.expected_max_sharpe
    assert high_result.haircut_pct > low_result.haircut_pct


# ---------------------------------------------------------------------------
# 3. Zero strategies → guard returns non-significant
# ---------------------------------------------------------------------------

def test_zero_strategies_non_significant():
    result = deflated_sharpe_ratio(2.0, num_strategies=0, num_observations=500)
    assert not result.is_significant
    assert result.p_value == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# 4. Zero observations → guard returns non-significant
# ---------------------------------------------------------------------------

def test_zero_observations_non_significant():
    result = deflated_sharpe_ratio(2.0, num_strategies=10, num_observations=0)
    assert not result.is_significant
    assert result.p_value == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# 5. Observed SR = 0 → haircut = 100%
# ---------------------------------------------------------------------------

def test_zero_observed_sharpe_haircut():
    result = deflated_sharpe_ratio(0.0, num_strategies=10, num_observations=250)
    assert result.haircut_pct == pytest.approx(100.0)
    assert result.observed_sharpe == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# 6. Single strategy (num_strategies=1) → E[max SR] = 0
# ---------------------------------------------------------------------------

def test_single_strategy_expected_max_sr_zero():
    result = deflated_sharpe_ratio(1.5, num_strategies=1, num_observations=252)
    assert result.expected_max_sharpe == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# 7. Expected max SR grows with log(N)
# ---------------------------------------------------------------------------

def test_expected_max_sr_increases_with_num_strategies():
    results = [
        deflated_sharpe_ratio(5.0, num_strategies=n, num_observations=252)
        for n in [10, 100, 1000]
    ]
    for i in range(len(results) - 1):
        assert results[i + 1].expected_max_sharpe > results[i].expected_max_sharpe


# ---------------------------------------------------------------------------
# 8. Immutability
# ---------------------------------------------------------------------------

def test_result_is_frozen():
    result = deflated_sharpe_ratio(2.0, num_strategies=10, num_observations=252)
    with pytest.raises((AttributeError, TypeError)):
        result.observed_sharpe = 999.0  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 9. to_dict has all expected keys
# ---------------------------------------------------------------------------

def test_to_dict_has_all_fields():
    result = deflated_sharpe_ratio(2.0, num_strategies=10, num_observations=252)
    d = result.to_dict()
    expected = {
        "observed_sharpe", "deflated_sharpe", "p_value", "is_significant",
        "num_strategies_tested", "expected_max_sharpe", "haircut_pct",
    }
    assert expected.issubset(d.keys())


# ---------------------------------------------------------------------------
# 10. Significance level parameter is respected
# ---------------------------------------------------------------------------

def test_custom_significance_level():
    # With a very strict alpha, even moderate SR should not be significant
    result_strict = deflated_sharpe_ratio(
        2.0, num_strategies=5, num_observations=252, significance_level=0.001
    )
    result_loose = deflated_sharpe_ratio(
        2.0, num_strategies=5, num_observations=252, significance_level=0.5
    )
    # Same p-value, different significance verdict
    assert result_strict.p_value == pytest.approx(result_loose.p_value, rel=1e-6)
    # Loose should be significant if p < 0.5, strict should not if p > 0.001
    if result_loose.p_value < 0.5:
        assert result_loose.is_significant
    if result_strict.p_value > 0.001:
        assert not result_strict.is_significant


# ---------------------------------------------------------------------------
# 11. Non-normal returns (high kurtosis) increase SE → reduce significance
# ---------------------------------------------------------------------------

def test_high_kurtosis_reduces_significance():
    normal_result = deflated_sharpe_ratio(
        2.0, num_strategies=10, num_observations=500, kurtosis=3.0
    )
    fat_tail_result = deflated_sharpe_ratio(
        2.0, num_strategies=10, num_observations=500, kurtosis=9.0
    )
    # Higher kurtosis → larger SE → lower deflated SR → higher p-value
    assert fat_tail_result.p_value >= normal_result.p_value


# ---------------------------------------------------------------------------
# 12. p_value is in [0, 1]
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("sr,n_strat,n_obs", [
    (0.5, 5, 100),
    (1.5, 50, 250),
    (3.0, 1000, 1000),
    (-1.0, 20, 300),
])
def test_p_value_in_valid_range(sr, n_strat, n_obs):
    result = deflated_sharpe_ratio(sr, n_strat, n_obs)
    assert 0.0 <= result.p_value <= 1.0
