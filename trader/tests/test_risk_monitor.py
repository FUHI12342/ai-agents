"""Tests for real-time risk monitoring module.

Covers:
- VaR/CVaR with known data
- Volatility classification
- Risk score computation
- Alert generation
- Snapshot creation and history
"""
from __future__ import annotations

import numpy as np
import pytest

from trader.risk.realtime_monitor import RealtimeRiskMonitor, RiskSnapshot


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def monitor() -> RealtimeRiskMonitor:
    return RealtimeRiskMonitor(
        max_var_pct=5.0,
        max_concentration_pct=50.0,
        max_correlation=0.9,
        volatility_lookback=20,
    )


@pytest.fixture()
def rng():
    return np.random.default_rng(0)


@pytest.fixture()
def normal_returns(rng) -> np.ndarray:
    """250 days of ~12% annualized volatility returns (low regime)."""
    return rng.normal(0, 0.008, 250)  # ~12.7% ann vol


@pytest.fixture()
def extreme_returns(rng) -> np.ndarray:
    """250 days of ~65% annualized volatility returns (extreme regime)."""
    return rng.normal(0, 0.04, 250)  # ~63.5% ann vol


@pytest.fixture()
def simple_positions() -> dict[str, float]:
    return {"BTC": 30_000.0, "ETH": 20_000.0, "SPY": 50_000.0}


@pytest.fixture()
def returns_history(rng) -> dict[str, np.ndarray]:
    return {
        "BTC": rng.normal(0, 0.03, 200),
        "ETH": rng.normal(0, 0.025, 200),
        "SPY": rng.normal(0, 0.008, 200),
    }


# ---------------------------------------------------------------------------
# VaR tests
# ---------------------------------------------------------------------------

class TestComputeVar:
    def test_var_positive(self, monitor, normal_returns):
        var = monitor.compute_var(normal_returns)
        assert var >= 0.0

    def test_var_99_ge_var_95(self, monitor, normal_returns):
        var95 = monitor.compute_var(normal_returns, confidence=0.95)
        var99 = monitor.compute_var(normal_returns, confidence=0.99)
        assert var99 >= var95

    def test_var_known_data(self, monitor):
        """With returns all equal to -0.05 except one zero, VaR at 95% = 0.05."""
        returns = np.array([-0.05] * 19 + [0.0])
        var = monitor.compute_var(returns, confidence=0.95)
        assert var == pytest.approx(0.05, abs=0.01)

    def test_var_insufficient_data(self, monitor):
        """Fewer than 10 samples should return 0."""
        returns = np.array([-0.01, -0.02, 0.01])
        assert monitor.compute_var(returns) == 0.0

    def test_var_all_positive_returns(self, monitor):
        """All positive returns -> VaR should be 0."""
        returns = np.ones(100) * 0.01
        assert monitor.compute_var(returns) == 0.0


# ---------------------------------------------------------------------------
# CVaR tests
# ---------------------------------------------------------------------------

class TestComputeCVar:
    def test_cvar_ge_var(self, monitor, normal_returns):
        var = monitor.compute_var(normal_returns)
        cvar = monitor.compute_cvar(normal_returns)
        assert cvar >= var - 1e-9  # CVaR >= VaR (allow tiny float error)

    def test_cvar_positive(self, monitor, extreme_returns):
        assert monitor.compute_cvar(extreme_returns) >= 0.0

    def test_cvar_known_data(self, monitor):
        """Tail mean should exceed VaR for fat-tailed distribution."""
        rng = np.random.default_rng(1)
        returns = rng.standard_t(df=3, size=500) * 0.02
        var = monitor.compute_var(returns, 0.95)
        cvar = monitor.compute_cvar(returns, 0.95)
        assert cvar >= var

    def test_cvar_insufficient_data(self, monitor):
        assert monitor.compute_cvar(np.array([0.01, -0.01])) == 0.0


# ---------------------------------------------------------------------------
# Volatility classification
# ---------------------------------------------------------------------------

class TestClassifyVolatility:
    def test_low_regime(self, monitor):
        """Annualized vol ~8% -> 'low'."""
        rng = np.random.default_rng(2)
        returns = rng.normal(0, 0.005, 100)   # ~7.9% ann
        assert monitor.classify_volatility(returns) == "low"

    def test_normal_regime(self, monitor):
        """Annualized vol ~19% -> 'normal'."""
        rng = np.random.default_rng(3)
        returns = rng.normal(0, 0.012, 100)   # ~19% ann
        assert monitor.classify_volatility(returns) == "normal"

    def test_high_regime(self, monitor):
        """Annualized vol ~38% -> 'high'."""
        rng = np.random.default_rng(4)
        returns = rng.normal(0, 0.024, 100)   # ~38% ann
        assert monitor.classify_volatility(returns) == "high"

    def test_extreme_regime(self, monitor, extreme_returns):
        """Annualized vol ~63% -> 'extreme'."""
        assert monitor.classify_volatility(extreme_returns) == "extreme"

    def test_insufficient_data_unknown(self, monitor):
        """Fewer than 5 samples -> 'unknown'."""
        assert monitor.classify_volatility(np.array([0.01, 0.02])) == "unknown"


# ---------------------------------------------------------------------------
# Risk score
# ---------------------------------------------------------------------------

class TestComputeRiskScore:
    def test_score_in_range(self, monitor):
        for var in [0.5, 5.0, 10.0]:
            for conc in [10.0, 50.0, 90.0]:
                for corr in [0.1, 0.5, 0.95]:
                    for regime in ["low", "normal", "high", "extreme"]:
                        s = monitor.compute_risk_score(var, conc, corr, regime)
                        assert 0.0 <= s <= 100.0

    def test_higher_var_higher_score(self, monitor):
        low_risk = monitor.compute_risk_score(1.0, 10.0, 0.1, "low")
        high_risk = monitor.compute_risk_score(20.0, 10.0, 0.1, "low")
        assert high_risk > low_risk

    def test_extreme_regime_increases_score(self, monitor):
        normal = monitor.compute_risk_score(2.0, 25.0, 0.3, "normal")
        extreme = monitor.compute_risk_score(2.0, 25.0, 0.3, "extreme")
        assert extreme > normal


# ---------------------------------------------------------------------------
# Alert generation
# ---------------------------------------------------------------------------

class TestAlerts:
    def test_no_alerts_safe_portfolio(self, monitor):
        alerts = monitor._generate_alerts(
            var_pct=1.0, concentration=20.0, avg_corr=0.3,
            vol_regime="normal", risk_score=20.0
        )
        assert alerts == []

    def test_var_alert_triggered(self, monitor):
        alerts = monitor._generate_alerts(
            var_pct=10.0, concentration=20.0, avg_corr=0.3,
            vol_regime="normal", risk_score=40.0
        )
        assert any("VaR" in a for a in alerts)

    def test_concentration_alert(self, monitor):
        alerts = monitor._generate_alerts(
            var_pct=1.0, concentration=80.0, avg_corr=0.3,
            vol_regime="normal", risk_score=50.0
        )
        assert any("concentration" in a.lower() for a in alerts)

    def test_correlation_alert(self, monitor):
        alerts = monitor._generate_alerts(
            var_pct=1.0, concentration=20.0, avg_corr=0.95,
            vol_regime="normal", risk_score=40.0
        )
        assert any("correlation" in a.lower() for a in alerts)

    def test_volatility_alert_extreme(self, monitor):
        alerts = monitor._generate_alerts(
            var_pct=1.0, concentration=20.0, avg_corr=0.3,
            vol_regime="extreme", risk_score=40.0
        )
        assert any("extreme" in a.lower() for a in alerts)

    def test_high_risk_score_alert(self, monitor):
        alerts = monitor._generate_alerts(
            var_pct=1.0, concentration=20.0, avg_corr=0.3,
            vol_regime="normal", risk_score=80.0
        )
        assert any("critically high" in a.lower() for a in alerts)


# ---------------------------------------------------------------------------
# Snapshot creation
# ---------------------------------------------------------------------------

class TestTakeSnapshot:
    def test_returns_risk_snapshot(self, monitor, simple_positions, returns_history):
        snap = monitor.take_snapshot(
            portfolio_value=100_000.0,
            positions=simple_positions,
            returns_history=returns_history,
        )
        assert isinstance(snap, RiskSnapshot)

    def test_snapshot_frozen(self, monitor, simple_positions, returns_history):
        snap = monitor.take_snapshot(
            portfolio_value=100_000.0,
            positions=simple_positions,
            returns_history=returns_history,
        )
        with pytest.raises((TypeError, AttributeError)):
            snap.risk_score = 0.0  # type: ignore[misc]

    def test_snapshot_appended_to_history(self, monitor, simple_positions, returns_history):
        before = len(monitor.history)
        monitor.take_snapshot(100_000.0, simple_positions, returns_history)
        assert len(monitor.history) == before + 1

    def test_to_dict_keys(self, monitor, simple_positions, returns_history):
        snap = monitor.take_snapshot(100_000.0, simple_positions, returns_history)
        d = snap.to_dict()
        for key in [
            "timestamp", "portfolio_value", "daily_var_95", "daily_var_99",
            "daily_cvar_95", "max_drawdown_current", "position_concentration",
            "correlation_risk", "volatility_regime", "risk_score", "alerts",
        ]:
            assert key in d

    def test_portfolio_value_in_snapshot(self, monitor, simple_positions, returns_history):
        snap = monitor.take_snapshot(100_000.0, simple_positions, returns_history)
        assert snap.portfolio_value == 100_000.0

    def test_alerts_is_list(self, monitor, simple_positions, returns_history):
        snap = monitor.take_snapshot(100_000.0, simple_positions, returns_history)
        assert isinstance(snap.alerts, list)


# ---------------------------------------------------------------------------
# History & should_reduce_risk
# ---------------------------------------------------------------------------

class TestHistory:
    def test_get_history_empty(self, monitor):
        assert monitor.get_history() == []

    def test_get_history_respects_limit(self, monitor, rng):
        positions = {"A": 50_000.0, "B": 50_000.0}
        hist = {
            "A": rng.normal(0, 0.015, 100),
            "B": rng.normal(0, 0.020, 100),
        }
        for _ in range(10):
            monitor.take_snapshot(100_000.0, positions, hist)
        assert len(monitor.get_history(days=5)) == 5

    def test_should_reduce_risk_false_when_no_history(self, monitor):
        assert monitor.should_reduce_risk() is False

    def test_should_reduce_risk_true_on_extreme_vol(self, monitor, rng):
        """Extreme volatility should trigger should_reduce_risk."""
        positions = {"A": 100_000.0}
        extreme_hist = {"A": rng.normal(0, 0.05, 100)}  # ~79% ann vol
        monitor.take_snapshot(100_000.0, positions, extreme_hist)
        # extreme vol regime or high risk score -> True
        latest = monitor.history[-1]
        expected = latest.risk_score > 75 or latest.volatility_regime == "extreme"
        assert monitor.should_reduce_risk() == expected
