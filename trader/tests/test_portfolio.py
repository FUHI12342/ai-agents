"""Tests for portfolio optimization and correlation analysis."""
from __future__ import annotations
import dataclasses
import numpy as np
import pandas as pd
import pytest

from trader.portfolio.optimizer import PortfolioAllocation, PortfolioOptimizer
from trader.portfolio.correlation import CorrelationAnalysis, analyze_correlation


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_returns(
    n_days: int = 500,
    symbols: list[str] | None = None,
    seed: int = 42,
    vols: list[float] | None = None,
    drift: float = 0.003,
) -> pd.DataFrame:
    """Generate synthetic daily returns for testing.

    Uses a meaningful positive drift (0.3 % / day) so that all assets show
    positive expected returns, keeping EfficientFrontier solvers feasible.
    """
    rng = np.random.default_rng(seed)
    symbols = symbols or ["BTC", "ETH", "SOL"]
    vols = vols or [0.04, 0.05, 0.06]  # daily vol per asset
    data = {s: rng.normal(drift, v, n_days) for s, v in zip(symbols, vols)}
    return pd.DataFrame(data)


@pytest.fixture
def three_asset_returns() -> pd.DataFrame:
    return _make_returns()


@pytest.fixture
def two_asset_returns() -> pd.DataFrame:
    return _make_returns(symbols=["BTC", "ETH"], vols=[0.03, 0.05])


@pytest.fixture
def optimizer() -> PortfolioOptimizer:
    return PortfolioOptimizer(risk_free_rate=0.0, frequency=365)


# ---------------------------------------------------------------------------
# PortfolioAllocation dataclass tests
# ---------------------------------------------------------------------------

class TestPortfolioAllocation:
    def test_frozen_instance_raises_on_mutation(self):
        """PortfolioAllocation must be immutable (frozen dataclass)."""
        alloc = PortfolioAllocation(
            method="max_sharpe",
            weights={"BTC": 0.6, "ETH": 0.4},
            expected_return=0.5,
            expected_volatility=0.3,
            sharpe_ratio=1.67,
            cash_weight=0.0,
        )
        with pytest.raises((dataclasses.FrozenInstanceError, AttributeError)):
            alloc.method = "min_volatility"  # type: ignore[misc]

    def test_to_dict_returns_plain_dict(self):
        alloc = PortfolioAllocation(
            method="risk_parity",
            weights={"BTC": 0.5, "ETH": 0.5},
            expected_return=0.3,
            expected_volatility=0.25,
            sharpe_ratio=1.2,
            cash_weight=0.0,
        )
        d = alloc.to_dict()
        assert isinstance(d, dict)
        assert d["method"] == "risk_parity"
        assert d["weights"] == {"BTC": 0.5, "ETH": 0.5}


# ---------------------------------------------------------------------------
# Optimizer method tests
# ---------------------------------------------------------------------------

class TestMaxSharpe:
    def test_weights_sum_to_one(self, optimizer, three_asset_returns):
        alloc = optimizer.optimize(three_asset_returns, method="max_sharpe")
        assert abs(sum(alloc.weights.values()) - 1.0) < 1e-4

    def test_weights_within_bounds(self, optimizer, three_asset_returns):
        # max_weight=0.6 is comfortably above 1/3 so the solver stays feasible
        alloc = optimizer.optimize(three_asset_returns, method="max_sharpe", max_weight=0.6)
        for w in alloc.weights.values():
            assert 0.0 <= w <= 0.6 + 1e-6

    def test_returns_portfolio_allocation_type(self, optimizer, two_asset_returns):
        alloc = optimizer.optimize(two_asset_returns, method="max_sharpe")
        assert isinstance(alloc, PortfolioAllocation)
        assert alloc.method == "max_sharpe"

    def test_sharpe_ratio_positive(self, optimizer, three_asset_returns):
        """With positive expected returns the Sharpe ratio should be positive."""
        alloc = optimizer.optimize(three_asset_returns, method="max_sharpe")
        assert alloc.sharpe_ratio >= 0.0

    def test_all_symbols_present_in_weights(self, optimizer, three_asset_returns):
        alloc = optimizer.optimize(three_asset_returns, method="max_sharpe")
        assert set(alloc.weights.keys()) == set(three_asset_returns.columns)


class TestMinVolatility:
    def test_weights_sum_to_one(self, optimizer, three_asset_returns):
        alloc = optimizer.optimize(three_asset_returns, method="min_volatility")
        assert abs(sum(alloc.weights.values()) - 1.0) < 1e-4

    def test_lower_vol_than_max_sharpe(self, optimizer, three_asset_returns):
        """Min-vol portfolio should have volatility <= max-Sharpe portfolio."""
        min_vol = optimizer.optimize(three_asset_returns, method="min_volatility")
        max_sharpe = optimizer.optimize(three_asset_returns, method="max_sharpe")
        assert min_vol.expected_volatility <= max_sharpe.expected_volatility + 1e-4

    def test_method_field_correct(self, optimizer, two_asset_returns):
        alloc = optimizer.optimize(two_asset_returns, method="min_volatility")
        assert alloc.method == "min_volatility"


class TestRiskParity:
    def test_weights_sum_to_one(self, optimizer, three_asset_returns):
        alloc = optimizer.optimize(three_asset_returns, method="risk_parity")
        assert abs(sum(alloc.weights.values()) - 1.0) < 1e-4

    def test_lower_vol_asset_gets_higher_weight(self, optimizer):
        """Asset with lower volatility should get a larger risk-parity weight."""
        # BTC has vol 0.03, ETH has vol 0.05 → BTC should get more weight
        returns = _make_returns(symbols=["BTC", "ETH"], vols=[0.03, 0.05], seed=7, drift=0.003)
        alloc = optimizer.optimize(returns, method="risk_parity")
        assert alloc.weights["BTC"] > alloc.weights["ETH"]

    def test_method_field_correct(self, optimizer, two_asset_returns):
        alloc = optimizer.optimize(two_asset_returns, method="risk_parity")
        assert alloc.method == "risk_parity"


class TestBlackLitterman:
    def test_bl_with_views_returns_allocation(self, optimizer, two_asset_returns):
        views = {"BTC": 0.50, "ETH": 0.30}
        alloc = optimizer.optimize(
            two_asset_returns, method="black_litterman", strategy_views=views
        )
        assert isinstance(alloc, PortfolioAllocation)
        assert alloc.method == "black_litterman"
        assert abs(sum(alloc.weights.values()) - 1.0) < 1e-4

    def test_bl_without_views_raises(self, optimizer, two_asset_returns):
        with pytest.raises(ValueError, match="strategy_views"):
            optimizer.optimize(two_asset_returns, method="black_litterman")


# ---------------------------------------------------------------------------
# Edge case tests
# ---------------------------------------------------------------------------

class TestEdgeCases:
    def test_equal_weight_fallback_for_unknown_method(self, optimizer, two_asset_returns):
        alloc = optimizer.optimize(two_asset_returns, method="unknown_method_xyz")
        assert alloc.method == "equal_weight"
        assert abs(sum(alloc.weights.values()) - 1.0) < 1e-4
        # Equal weights → each weight ≈ 0.5
        for w in alloc.weights.values():
            assert abs(w - 0.5) < 1e-4

    def test_cash_weight_non_negative(self, optimizer, three_asset_returns):
        """cash_weight must never be negative."""
        for method in ["max_sharpe", "min_volatility", "risk_parity"]:
            alloc = optimizer.optimize(three_asset_returns, method=method)
            assert alloc.cash_weight >= 0.0

    def test_single_asset_risk_parity(self, optimizer):
        """Risk parity with a single asset should assign weight=1.0."""
        returns = _make_returns(symbols=["BTC"], vols=[0.04], seed=1, drift=0.003)
        alloc = optimizer.optimize(returns, method="risk_parity")
        assert abs(alloc.weights["BTC"] - 1.0) < 1e-4


# ---------------------------------------------------------------------------
# Correlation analysis tests
# ---------------------------------------------------------------------------

class TestCorrelationAnalysis:
    def test_returns_correct_type(self, two_asset_returns):
        result = analyze_correlation(two_asset_returns, window=60)
        assert isinstance(result, CorrelationAnalysis)

    def test_matrix_contains_all_symbols(self, two_asset_returns):
        result = analyze_correlation(two_asset_returns, window=60)
        assert set(result.correlation_matrix.keys()) == {"BTC", "ETH"}

    def test_diagonal_is_one(self, two_asset_returns):
        """Self-correlation must equal 1.0."""
        result = analyze_correlation(two_asset_returns, window=60)
        for sym in ["BTC", "ETH"]:
            assert abs(result.correlation_matrix[sym][sym] - 1.0) < 1e-4

    def test_crisis_mode_triggered_when_high_correlation(self):
        """Perfectly correlated assets should trigger crisis mode."""
        n = 100
        rng = np.random.default_rng(0)
        series = rng.normal(0.001, 0.03, n)
        # Both assets have identical returns → corr = 1.0
        df = pd.DataFrame({"A": series, "B": series})
        result = analyze_correlation(df, window=60, crisis_threshold=0.8)
        assert result.is_crisis_mode is True

    def test_crisis_mode_not_triggered_for_uncorrelated(self):
        """Independent assets should not trigger crisis mode."""
        rng = np.random.default_rng(99)
        df = pd.DataFrame({
            "A": rng.normal(0.001, 0.03, 200),
            "B": rng.normal(-0.001, 0.03, 200),
        })
        result = analyze_correlation(df, window=60, crisis_threshold=0.8)
        assert result.is_crisis_mode is False

    def test_too_few_assets_raises(self):
        df = pd.DataFrame({"BTC": np.random.randn(100)})
        with pytest.raises(ValueError, match="2 assets"):
            analyze_correlation(df)

    def test_window_exceeds_data_raises(self, two_asset_returns):
        with pytest.raises(ValueError, match="window"):
            analyze_correlation(two_asset_returns, window=10000)

    def test_frozen_dataclass(self, two_asset_returns):
        result = analyze_correlation(two_asset_returns, window=60)
        with pytest.raises((dataclasses.FrozenInstanceError, AttributeError)):
            result.is_crisis_mode = True  # type: ignore[misc]
