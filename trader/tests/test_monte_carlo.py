"""Tests for evaluation/monte_carlo.py."""
from __future__ import annotations

import numpy as np
import pytest

from trader.evaluation.monte_carlo import monte_carlo_simulation, MonteCarloResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _uniform_returns(n: int = 50, value: float = 0.01) -> list[float]:
    return [value] * n


# ---------------------------------------------------------------------------
# 1. Normal case — positive expected return
# ---------------------------------------------------------------------------

def test_normal_case_positive_trades():
    returns = _uniform_returns(50, 0.02)
    result = monte_carlo_simulation(returns, num_simulations=500, seed=0)

    assert isinstance(result, MonteCarloResult)
    assert result.num_simulations == 500
    assert result.mean_return_pct > 0
    assert result.probability_of_loss < 0.5
    assert result.original_return_pct > 0


# ---------------------------------------------------------------------------
# 2. Empty trade list → empty result
# ---------------------------------------------------------------------------

def test_empty_trade_returns():
    result = monte_carlo_simulation([], num_simulations=100)

    assert result.num_simulations == 0
    assert result.mean_return_pct == 0.0
    assert result.original_return_pct == 0.0
    assert result.probability_of_loss == 0.0


# ---------------------------------------------------------------------------
# 3. Single trade → only one value; percentiles all equal
# ---------------------------------------------------------------------------

def test_single_trade_percentiles_equal():
    result = monte_carlo_simulation([0.05], num_simulations=200, seed=42)

    assert result.percentile_5 == pytest.approx(result.percentile_95, abs=1e-6)
    assert result.original_return_pct == pytest.approx(5.0, abs=0.001)


# ---------------------------------------------------------------------------
# 4. All-losing trades → probability_of_loss ≈ 1.0
# ---------------------------------------------------------------------------

def test_all_losing_trades_high_loss_probability():
    returns = [-0.02] * 50
    result = monte_carlo_simulation(returns, num_simulations=500, seed=1)

    assert result.probability_of_loss == pytest.approx(1.0)
    assert result.mean_return_pct < 0


# ---------------------------------------------------------------------------
# 5. Reproducibility — same seed gives identical results
# ---------------------------------------------------------------------------

def test_reproducibility_same_seed():
    returns = list(np.random.default_rng(99).normal(0.01, 0.02, 100))
    r1 = monte_carlo_simulation(returns, num_simulations=300, seed=7)
    r2 = monte_carlo_simulation(returns, num_simulations=300, seed=7)

    assert r1.mean_return_pct == pytest.approx(r2.mean_return_pct)
    assert r1.std_return_pct == pytest.approx(r2.std_return_pct)


# ---------------------------------------------------------------------------
# 6. Different seed → different (but close) results
# ---------------------------------------------------------------------------

def test_different_seeds_give_different_results():
    """Shuffling with different seeds should produce different max-drawdown paths."""
    returns = list(np.random.default_rng(0).normal(0.01, 0.02, 100))
    r1 = monte_carlo_simulation(returns, num_simulations=500, seed=1)
    r2 = monte_carlo_simulation(returns, num_simulations=500, seed=2)

    # Means of final equity are the same (compounding is order-invariant for
    # identical trades), but drawdown paths differ across seeds.
    assert r1.mean_max_drawdown_pct != pytest.approx(r2.mean_max_drawdown_pct, abs=0.0)


# ---------------------------------------------------------------------------
# 7. Percentile ordering is monotone
# ---------------------------------------------------------------------------

def test_percentile_ordering():
    returns = list(np.random.default_rng(5).normal(0.005, 0.03, 80))
    result = monte_carlo_simulation(returns, num_simulations=500, seed=42)

    assert result.confidence_95_lower <= result.percentile_5
    assert result.percentile_5 <= result.percentile_25
    assert result.percentile_25 <= result.median_return_pct
    assert result.median_return_pct <= result.percentile_75
    assert result.percentile_75 <= result.percentile_95
    assert result.percentile_95 <= result.confidence_95_upper


# ---------------------------------------------------------------------------
# 8. worst/best case bounds
# ---------------------------------------------------------------------------

def test_worst_best_case_bounds():
    returns = list(np.random.default_rng(3).normal(0.01, 0.02, 60))
    result = monte_carlo_simulation(returns, num_simulations=500, seed=42)

    assert result.worst_case_return_pct <= result.mean_return_pct
    assert result.best_case_return_pct >= result.mean_return_pct


# ---------------------------------------------------------------------------
# 9. Result is immutable (frozen dataclass)
# ---------------------------------------------------------------------------

def test_result_is_frozen():
    result = monte_carlo_simulation([0.01] * 10, num_simulations=50)
    with pytest.raises((AttributeError, TypeError)):
        result.mean_return_pct = 999.0  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 10. to_dict has all expected keys
# ---------------------------------------------------------------------------

def test_to_dict_has_all_fields():
    result = monte_carlo_simulation([0.01] * 20, num_simulations=100)
    d = result.to_dict()
    expected = {
        "num_simulations", "original_return_pct", "mean_return_pct",
        "median_return_pct", "std_return_pct",
        "percentile_5", "percentile_25", "percentile_75", "percentile_95",
        "probability_of_loss", "probability_of_ruin", "mean_max_drawdown_pct",
        "worst_case_return_pct", "best_case_return_pct",
        "confidence_95_lower", "confidence_95_upper",
    }
    assert expected.issubset(d.keys())


# ---------------------------------------------------------------------------
# 11. probability_of_ruin near zero for mild returns
# ---------------------------------------------------------------------------

def test_probability_of_ruin_low_for_mild_strategy():
    returns = [0.005] * 100  # consistent small gains
    result = monte_carlo_simulation(returns, num_simulations=500, seed=42)

    # A strategy that always gains 0.5% per trade has no 50% drawdown
    assert result.probability_of_ruin == pytest.approx(0.0, abs=1e-6)


# ---------------------------------------------------------------------------
# 12. Known original_return_pct for uniform positive returns
# ---------------------------------------------------------------------------

def test_known_original_return():
    # 10 trades each returning 10% → (1.1^10 - 1) * 100 ≈ 159.37%
    returns = [0.10] * 10
    result = monte_carlo_simulation(returns, num_simulations=100, seed=0)

    expected = (1.10 ** 10 - 1) * 100
    assert result.original_return_pct == pytest.approx(expected, rel=1e-4)
