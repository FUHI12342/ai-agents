"""Tests for evaluation/metrics.py."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from trader.evaluation.metrics import calculate_metrics, EvaluationResult, _max_consecutive


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_equity(returns: list[float], initial: float = 10_000.0) -> pd.Series:
    """Build an equity curve from a list of period returns."""
    prices = [initial]
    for r in returns:
        prices.append(prices[-1] * (1 + r))
    return pd.Series(prices)


def _make_trades(pnls: list[float]) -> pd.DataFrame:
    return pd.DataFrame({"pnl": pnls})


def _make_benchmark(n: int = 11, start: float = 100.0, growth: float = 0.01) -> pd.Series:
    return pd.Series([start * (1 + growth) ** i for i in range(n)])


# ---------------------------------------------------------------------------
# 1. Normal case — profitable strategy
# ---------------------------------------------------------------------------

def test_profitable_strategy_positive_return():
    """Mixed positive returns should produce positive total return and Sharpe."""
    # Use varied returns so std > 0, which is required for Sharpe > 0
    returns = [0.02, 0.01, 0.03, -0.005, 0.015, 0.01, 0.025, -0.002, 0.02, 0.01]
    equity = _make_equity(returns)
    trades = _make_trades([100.0] * 5 + [-20.0] * 2)
    benchmark = _make_benchmark(n=len(equity))

    result = calculate_metrics(equity, trades, benchmark, initial_capital=10_000.0)

    assert isinstance(result, EvaluationResult)
    assert result.total_return_pct > 0
    assert result.sharpe_ratio > 0
    assert result.max_drawdown_pct <= 0  # drawdown is non-positive
    assert result.total_trades == 7


# ---------------------------------------------------------------------------
# 2. Zero-return equity curve → Sharpe ≈ 0
# ---------------------------------------------------------------------------

def test_flat_equity_curve_sharpe_near_zero():
    """A flat equity curve has no excess return, so Sharpe should be ~0."""
    equity = pd.Series([10_000.0] * 11)
    trades = pd.DataFrame({"pnl": [0.0] * 3})
    benchmark = _make_benchmark()

    result = calculate_metrics(equity, trades, benchmark, initial_capital=10_000.0)

    assert result.total_return_pct == pytest.approx(0.0, abs=1e-6)
    assert result.sharpe_ratio == pytest.approx(0.0, abs=1e-6)


# ---------------------------------------------------------------------------
# 3. Empty equity curve → zero result
# ---------------------------------------------------------------------------

def test_empty_equity_curve_returns_zeros():
    result = calculate_metrics(
        equity_curve=pd.Series([], dtype=float),
        trades=pd.DataFrame({"pnl": []}),
        benchmark_prices=pd.Series([100.0, 110.0]),
        initial_capital=10_000.0,
    )
    assert result.total_return_pct == 0.0
    assert result.sharpe_ratio == 0.0
    assert result.total_trades == 0


# ---------------------------------------------------------------------------
# 4. No trades DataFrame → trade metrics should be 0
# ---------------------------------------------------------------------------

def test_no_trades_gives_zero_trade_metrics():
    equity = _make_equity([0.005] * 10)
    result = calculate_metrics(
        equity_curve=equity,
        trades=pd.DataFrame(),
        benchmark_prices=_make_benchmark(n=len(equity)),
        initial_capital=10_000.0,
    )
    assert result.total_trades == 0
    assert result.win_rate == 0.0
    assert result.profit_factor == 0.0


# ---------------------------------------------------------------------------
# 5. All-losing strategy → win_rate = 0, max_drawdown < 0
# ---------------------------------------------------------------------------

def test_all_losing_trades():
    returns = [-0.02] * 10
    equity = _make_equity(returns)
    trades = _make_trades([-50.0] * 5)
    benchmark = _make_benchmark(n=len(equity))

    result = calculate_metrics(equity, trades, benchmark, initial_capital=10_000.0)

    assert result.win_rate == pytest.approx(0.0)
    assert result.total_return_pct < 0
    assert result.max_drawdown_pct < 0


# ---------------------------------------------------------------------------
# 6. All-winning trades → profit_factor = inf
# ---------------------------------------------------------------------------

def test_all_winning_trades_profit_factor_inf():
    equity = _make_equity([0.01] * 10)
    trades = _make_trades([100.0, 200.0, 50.0])
    benchmark = _make_benchmark(n=len(equity))

    result = calculate_metrics(equity, trades, benchmark, initial_capital=10_000.0)

    assert result.win_rate == pytest.approx(100.0)
    assert result.profit_factor == float("inf")


# ---------------------------------------------------------------------------
# 7. Known-value: 100% return in 365 days → annualized ≈ 100%
# ---------------------------------------------------------------------------

def test_known_annualized_return():
    # Equity doubles over 365 periods (periods_per_year=365)
    n = 365
    initial = 10_000.0
    final = 20_000.0
    equity = pd.Series(
        [initial + (final - initial) * i / n for i in range(n + 1)]
    )
    benchmark = pd.Series([100.0] * (n + 1))
    trades = _make_trades([])

    result = calculate_metrics(
        equity, trades, benchmark, initial_capital=initial, periods_per_year=365
    )

    assert result.total_return_pct == pytest.approx(100.0, abs=0.01)
    # Annualised should also be close to 100% (1 year period)
    assert result.annualized_return_pct == pytest.approx(100.0, abs=1.0)


# ---------------------------------------------------------------------------
# 8. Max drawdown correctness
# ---------------------------------------------------------------------------

def test_max_drawdown_known_value():
    # 10000 → 12000 → 6000 → 9000: max drawdown = (6000-12000)/12000 = -50%
    equity = pd.Series([10_000.0, 12_000.0, 6_000.0, 9_000.0])
    trades = _make_trades([])
    benchmark = pd.Series([100.0, 100.0, 100.0, 100.0])

    result = calculate_metrics(equity, trades, benchmark, initial_capital=10_000.0)

    assert result.max_drawdown_pct == pytest.approx(-50.0, abs=0.01)


# ---------------------------------------------------------------------------
# 9. EvaluationResult is immutable (frozen dataclass)
# ---------------------------------------------------------------------------

def test_evaluation_result_is_frozen():
    equity = _make_equity([0.01] * 5)
    result = calculate_metrics(
        equity, pd.DataFrame(), _make_benchmark(n=len(equity)), 10_000.0
    )
    with pytest.raises((AttributeError, TypeError)):
        result.sharpe_ratio = 999.0  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 10. to_dict returns all expected keys
# ---------------------------------------------------------------------------

def test_to_dict_has_all_fields():
    equity = _make_equity([0.01] * 5)
    result = calculate_metrics(
        equity, pd.DataFrame(), _make_benchmark(n=len(equity)), 10_000.0
    )
    d = result.to_dict()
    expected_keys = {
        "total_return_pct", "annualized_return_pct", "max_drawdown_pct",
        "sharpe_ratio", "sortino_ratio", "calmar_ratio",
        "win_rate", "profit_factor", "avg_win", "avg_loss",
        "max_consecutive_wins", "max_consecutive_losses", "total_trades",
        "avg_trade_duration_days", "exposure_pct",
        "buy_hold_return_pct", "excess_return_pct",
    }
    assert expected_keys.issubset(d.keys())


# ---------------------------------------------------------------------------
# 11. _max_consecutive helper
# ---------------------------------------------------------------------------

def test_max_consecutive_wins():
    series = pd.Series([1, 1, 0, 1, 1, 1, 0, 1])
    assert _max_consecutive(series, 1) == 3


def test_max_consecutive_empty():
    assert _max_consecutive(pd.Series([], dtype=int), 1) == 0


# ---------------------------------------------------------------------------
# 12. excess_return_pct = strategy - buy-and-hold
# ---------------------------------------------------------------------------

def test_excess_return_correct():
    equity = _make_equity([0.01] * 10)  # ~10.5% total
    benchmark = pd.Series([100.0, 150.0] + [150.0] * 9)  # 50% B&H
    result = calculate_metrics(equity, pd.DataFrame(), benchmark, 10_000.0)

    expected_excess = result.total_return_pct - result.buy_hold_return_pct
    assert result.excess_return_pct == pytest.approx(expected_excess, abs=0.001)
