"""Tests for evaluation/walk_forward.py."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from typing import Dict, Any

from trader.evaluation.walk_forward import walk_forward_analysis, WalkForwardResult


# ---------------------------------------------------------------------------
# Stub strategy / optimize functions
# ---------------------------------------------------------------------------

def _make_ohlcv(n: int = 1200, seed: int = 42) -> pd.DataFrame:
    """Create a simple OHLCV DataFrame with a date index."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2019-01-01", periods=n, freq="D")
    close = 10_000.0 * np.cumprod(1 + rng.normal(0.001, 0.02, n))
    return pd.DataFrame(
        {
            "open": close * (1 + rng.uniform(-0.005, 0.005, n)),
            "high": close * (1 + rng.uniform(0.0, 0.01, n)),
            "low": close * (1 - rng.uniform(0.0, 0.01, n)),
            "close": close,
            "volume": rng.uniform(100, 1000, n),
        },
        index=dates,
    )


def _dummy_optimize(
    data: pd.DataFrame, capital: float, fee: float
) -> Dict[str, Any]:
    """Return fixed parameters (no real optimisation)."""
    return {"window": 20, "threshold": 0.01}


def _dummy_strategy(
    data: pd.DataFrame,
    params: Dict[str, Any],
    capital: float,
    fee: float,
) -> Dict[str, Any]:
    """Return a random-but-deterministic result based on data hash."""
    n = len(data)
    if n == 0:
        return {"return_pct": 0.0, "sharpe_ratio": 0.0, "max_drawdown_pct": 0.0}
    rng = np.random.default_rng(abs(hash(str(data.index[0]))) % (2**31))
    ret = float(rng.normal(5.0, 10.0))
    return {
        "return_pct": ret,
        "sharpe_ratio": float(rng.uniform(0.5, 2.0)),
        "max_drawdown_pct": float(rng.uniform(-20.0, -2.0)),
    }


def _positive_strategy(
    data: pd.DataFrame, params: Dict[str, Any], capital: float, fee: float
) -> Dict[str, Any]:
    return {"return_pct": 10.0, "sharpe_ratio": 1.5, "max_drawdown_pct": -5.0}


def _negative_strategy(
    data: pd.DataFrame, params: Dict[str, Any], capital: float, fee: float
) -> Dict[str, Any]:
    return {"return_pct": -5.0, "sharpe_ratio": -0.5, "max_drawdown_pct": -15.0}


# ---------------------------------------------------------------------------
# 1. Normal case — sufficient data produces multiple walks
# ---------------------------------------------------------------------------

def test_normal_case_multiple_walks():
    data = _make_ohlcv(n=1200)
    result = walk_forward_analysis(
        data,
        _dummy_strategy,
        _dummy_optimize,
        in_sample_days=365,
        out_of_sample_days=90,
        step_days=90,
    )
    assert isinstance(result, WalkForwardResult)
    assert result.num_walks >= 5
    assert len(result.walks) == result.num_walks


# ---------------------------------------------------------------------------
# 2. Insufficient data → empty result
# ---------------------------------------------------------------------------

def test_insufficient_data_returns_empty():
    data = _make_ohlcv(n=100)
    result = walk_forward_analysis(
        data,
        _dummy_strategy,
        _dummy_optimize,
        in_sample_days=365,
        out_of_sample_days=90,
        step_days=90,
    )
    assert result.num_walks == 0
    assert result.walks == []
    assert result.p_value == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# 3. All-positive OOS returns → consistency_ratio = 1.0
# ---------------------------------------------------------------------------

def test_all_positive_oos_consistency_ratio():
    data = _make_ohlcv(n=1200)
    result = walk_forward_analysis(
        data,
        _positive_strategy,
        _dummy_optimize,
        in_sample_days=365,
        out_of_sample_days=90,
        step_days=90,
    )
    assert result.consistency_ratio == pytest.approx(1.0)
    assert result.out_of_sample_avg_return > 0


# ---------------------------------------------------------------------------
# 4. All-negative OOS returns → consistency_ratio = 0.0
# ---------------------------------------------------------------------------

def test_all_negative_oos_consistency_ratio():
    data = _make_ohlcv(n=1200)
    result = walk_forward_analysis(
        data,
        _negative_strategy,
        _dummy_optimize,
        in_sample_days=365,
        out_of_sample_days=90,
        step_days=90,
    )
    assert result.consistency_ratio == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# 5. Result is immutable (frozen dataclass)
# ---------------------------------------------------------------------------

def test_walk_forward_result_is_frozen():
    data = _make_ohlcv(n=800)
    result = walk_forward_analysis(
        data,
        _positive_strategy,
        _dummy_optimize,
        in_sample_days=200,
        out_of_sample_days=100,
        step_days=100,
    )
    with pytest.raises((AttributeError, TypeError)):
        result.num_walks = 999  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 6. to_dict has all expected keys
# ---------------------------------------------------------------------------

def test_to_dict_has_all_fields():
    data = _make_ohlcv(n=800)
    result = walk_forward_analysis(
        data,
        _positive_strategy,
        _dummy_optimize,
        in_sample_days=200,
        out_of_sample_days=100,
        step_days=100,
    )
    d = result.to_dict()
    for key in (
        "num_walks", "in_sample_avg_return", "out_of_sample_avg_return",
        "oos_sharpe_avg", "oos_max_dd_avg", "consistency_ratio",
        "degradation_ratio", "is_statistically_significant", "p_value", "walks",
    ):
        assert key in d


# ---------------------------------------------------------------------------
# 7. Each walk dict contains required keys
# ---------------------------------------------------------------------------

def test_walk_entries_have_required_keys():
    data = _make_ohlcv(n=800)
    result = walk_forward_analysis(
        data,
        _dummy_strategy,
        _dummy_optimize,
        in_sample_days=200,
        out_of_sample_days=100,
        step_days=100,
    )
    required = {
        "walk", "is_start", "is_end", "oos_start", "oos_end",
        "best_params", "is_return_pct", "oos_return_pct",
        "oos_sharpe", "oos_max_dd",
    }
    for w in result.walks:
        assert required.issubset(w.keys())


# ---------------------------------------------------------------------------
# 8. Degradation ratio: IS ÷ OOS (perfect strategy: ratio ≈ 1)
# ---------------------------------------------------------------------------

def test_degradation_ratio_perfect_strategy():
    """Strategy returning same result in IS and OOS → degradation ≈ 1."""
    data = _make_ohlcv(n=1200)
    result = walk_forward_analysis(
        data,
        _positive_strategy,  # same 10% in IS and OOS
        _dummy_optimize,
        in_sample_days=365,
        out_of_sample_days=90,
        step_days=90,
    )
    assert result.degradation_ratio == pytest.approx(1.0, abs=1e-6)


# ---------------------------------------------------------------------------
# 9. Statistical significance with large positive OOS returns
# ---------------------------------------------------------------------------

def test_statistical_significance_positive_returns():
    data = _make_ohlcv(n=1500)
    result = walk_forward_analysis(
        data,
        _positive_strategy,
        _dummy_optimize,
        in_sample_days=365,
        out_of_sample_days=90,
        step_days=90,
    )
    if result.num_walks >= 2:
        assert result.is_statistically_significant
        assert result.p_value < 0.05


# ---------------------------------------------------------------------------
# 10. Walk numbering is sequential from 0
# ---------------------------------------------------------------------------

def test_walk_numbering_sequential():
    data = _make_ohlcv(n=1200)
    result = walk_forward_analysis(
        data,
        _dummy_strategy,
        _dummy_optimize,
        in_sample_days=365,
        out_of_sample_days=90,
        step_days=90,
    )
    for i, walk in enumerate(result.walks):
        assert walk["walk"] == i
