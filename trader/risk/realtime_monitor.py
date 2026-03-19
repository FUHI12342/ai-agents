"""Real-time portfolio risk monitoring.

Computes VaR, CVaR, position-level risk, and triggers alerts.
Runs as a background monitor that checks risk limits continuously.
Uses historical simulation (non-parametric) for VaR/CVaR.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Immutable risk snapshot
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RiskSnapshot:
    timestamp: str
    portfolio_value: float
    daily_var_95: float        # Value at Risk (95% confidence)
    daily_var_99: float        # Value at Risk (99% confidence)
    daily_cvar_95: float       # Conditional VaR (Expected Shortfall)
    max_drawdown_current: float
    position_concentration: float   # max single position as % of portfolio
    correlation_risk: float         # average pairwise correlation
    volatility_regime: str          # "low", "normal", "high", "extreme"
    risk_score: float               # 0-100, higher = riskier
    alerts: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Monitor
# ---------------------------------------------------------------------------

class RealtimeRiskMonitor:
    """Monitor portfolio risk in real-time using historical simulation."""

    def __init__(
        self,
        max_var_pct: float = 5.0,           # max daily VaR as % of portfolio
        max_concentration_pct: float = 50.0, # max single position %
        max_correlation: float = 0.9,        # alert if avg correlation above
        volatility_lookback: int = 20,       # days for vol calculation
    ):
        self.max_var_pct = max_var_pct
        self.max_concentration_pct = max_concentration_pct
        self.max_correlation = max_correlation
        self.volatility_lookback = volatility_lookback
        self.history: List[RiskSnapshot] = []

    # ------------------------------------------------------------------
    # Core risk metrics (historical simulation – non-parametric)
    # ------------------------------------------------------------------

    def compute_var(self, returns: np.ndarray, confidence: float = 0.95) -> float:
        """Historical VaR calculation.

        Args:
            returns: array of daily portfolio returns (as fractions, e.g. 0.02)
            confidence: confidence level (0.95 or 0.99)

        Returns:
            VaR as a positive fraction (e.g. 0.03 = 3% loss).
        """
        arr = np.asarray(returns, dtype=np.float64)
        if len(arr) < 10:
            return 0.0
        quantile = np.percentile(arr, (1.0 - confidence) * 100.0)
        return float(max(-quantile, 0.0))

    def compute_cvar(self, returns: np.ndarray, confidence: float = 0.95) -> float:
        """Conditional VaR (Expected Shortfall) – mean of losses beyond VaR.

        Returns positive fraction.
        """
        arr = np.asarray(returns, dtype=np.float64)
        if len(arr) < 10:
            return 0.0
        var = self.compute_var(arr, confidence)
        tail = arr[arr <= -var]
        if len(tail) == 0:
            return var
        return float(max(-tail.mean(), 0.0))

    def classify_volatility(self, returns: np.ndarray) -> str:
        """Classify current volatility regime.

        Uses annualized realized volatility over the trailing window.
        """
        arr = np.asarray(returns, dtype=np.float64)
        lookback = min(self.volatility_lookback, len(arr))
        if lookback < 5:
            return "unknown"
        vol_ann_pct = np.std(arr[-lookback:]) * np.sqrt(252) * 100.0
        if vol_ann_pct < 15:
            return "low"
        elif vol_ann_pct < 30:
            return "normal"
        elif vol_ann_pct < 50:
            return "high"
        else:
            return "extreme"

    # ------------------------------------------------------------------
    # Composite risk score
    # ------------------------------------------------------------------

    def compute_risk_score(
        self,
        var_pct: float,
        concentration: float,
        correlation: float,
        vol_regime: str,
    ) -> float:
        """Compute composite risk score 0-100 (higher = riskier).

        Weighted combination:
          - VaR component      (40%): var_pct / max_var_pct, capped at 1
          - Concentration      (25%): concentration / max_concentration_pct
          - Correlation        (20%): correlation / max_correlation
          - Volatility regime  (15%): low=0, normal=0.3, high=0.7, extreme=1.0
        """
        vol_map = {"low": 0.0, "normal": 0.3, "high": 0.7, "extreme": 1.0, "unknown": 0.5}

        var_score = min(var_pct / max(self.max_var_pct, 1e-9), 1.0) * 100.0
        conc_score = min(concentration / max(self.max_concentration_pct, 1e-9), 1.0) * 100.0
        corr_score = min(abs(correlation) / max(self.max_correlation, 1e-9), 1.0) * 100.0
        vol_score = vol_map.get(vol_regime, 0.5) * 100.0

        composite = (
            0.40 * var_score
            + 0.25 * conc_score
            + 0.20 * corr_score
            + 0.15 * vol_score
        )
        return float(np.clip(composite, 0.0, 100.0))

    # ------------------------------------------------------------------
    # Portfolio returns construction
    # ------------------------------------------------------------------

    @staticmethod
    def _build_portfolio_returns(
        positions: Dict[str, float],
        returns_history: Dict[str, np.ndarray],
        portfolio_value: float,
    ) -> np.ndarray:
        """Compute value-weighted portfolio daily returns.

        Args:
            positions: symbol -> current position value (in currency)
            returns_history: symbol -> daily return array (oldest first)
            portfolio_value: total portfolio value

        Returns:
            1-D array of portfolio daily returns (as fractions).
        """
        if portfolio_value <= 0 or not positions:
            return np.zeros(1)

        weights: Dict[str, float] = {
            sym: val / portfolio_value for sym, val in positions.items() if val > 0
        }

        # Align lengths to the shortest available series
        valid = {
            sym: returns_history[sym]
            for sym in weights
            if sym in returns_history and len(returns_history[sym]) >= 2
        }
        if not valid:
            return np.zeros(1)

        min_len = min(len(v) for v in valid.values())
        port_ret = np.zeros(min_len, dtype=np.float64)
        for sym, ret in valid.items():
            w = weights.get(sym, 0.0)
            port_ret += w * np.asarray(ret[-min_len:], dtype=np.float64)

        return port_ret

    # ------------------------------------------------------------------
    # Max drawdown
    # ------------------------------------------------------------------

    @staticmethod
    def _max_drawdown(returns: np.ndarray) -> float:
        """Compute maximum drawdown from return series."""
        if len(returns) < 2:
            return 0.0
        cumulative = np.cumprod(1.0 + np.asarray(returns, dtype=np.float64))
        running_max = np.maximum.accumulate(cumulative)
        drawdowns = (cumulative - running_max) / np.where(running_max > 0, running_max, 1.0)
        return float(abs(drawdowns.min()))

    # ------------------------------------------------------------------
    # Pairwise correlation risk
    # ------------------------------------------------------------------

    @staticmethod
    def _avg_pairwise_correlation(
        symbols: List[str],
        returns_history: Dict[str, np.ndarray],
    ) -> float:
        """Compute mean absolute pairwise correlation."""
        syms = [s for s in symbols if s in returns_history and len(returns_history[s]) >= 10]
        if len(syms) < 2:
            return 0.0

        min_len = min(len(returns_history[s]) for s in syms)
        mat = np.column_stack([
            np.asarray(returns_history[s][-min_len:], dtype=np.float64)
            for s in syms
        ])
        corr_mat = np.corrcoef(mat, rowvar=False)
        n = corr_mat.shape[0]
        upper_idx = np.triu_indices(n, k=1)
        values = corr_mat[upper_idx]
        values = values[~np.isnan(values)]
        return float(np.mean(np.abs(values))) if len(values) > 0 else 0.0

    # ------------------------------------------------------------------
    # Alert generation
    # ------------------------------------------------------------------

    def _generate_alerts(
        self,
        var_pct: float,
        concentration: float,
        avg_corr: float,
        vol_regime: str,
        risk_score: float,
    ) -> List[str]:
        alerts: List[str] = []
        if var_pct > self.max_var_pct:
            alerts.append(
                f"VaR ({var_pct:.2f}%) exceeds limit ({self.max_var_pct:.2f}%)"
            )
        if concentration > self.max_concentration_pct:
            alerts.append(
                f"Position concentration ({concentration:.1f}%) exceeds limit "
                f"({self.max_concentration_pct:.1f}%)"
            )
        if avg_corr > self.max_correlation:
            alerts.append(
                f"Average pairwise correlation ({avg_corr:.2f}) exceeds limit "
                f"({self.max_correlation:.2f}) – portfolio lacks diversification"
            )
        if vol_regime in ("high", "extreme"):
            alerts.append(
                f"Volatility regime is '{vol_regime}' – consider reducing exposure"
            )
        if risk_score > 75:
            alerts.append(f"Composite risk score {risk_score:.1f}/100 is critically high")
        elif risk_score > 50:
            alerts.append(f"Composite risk score {risk_score:.1f}/100 is elevated")
        return alerts

    # ------------------------------------------------------------------
    # Main interface
    # ------------------------------------------------------------------

    def take_snapshot(
        self,
        portfolio_value: float,
        positions: Dict[str, float],         # symbol -> current value
        returns_history: Dict[str, np.ndarray],  # symbol -> daily return array
    ) -> RiskSnapshot:
        """Take an immutable risk snapshot of the current portfolio state.

        Steps:
        1. Build value-weighted portfolio returns
        2. Compute VaR/CVaR (historical simulation)
        3. Check concentration limits
        4. Compute pairwise correlation risk
        5. Classify volatility regime
        6. Compute max drawdown
        7. Build composite risk score
        8. Generate alerts
        """
        # 1. Portfolio returns
        port_ret = self._build_portfolio_returns(
            positions, returns_history, portfolio_value
        )

        # 2. VaR / CVaR
        var_95 = self.compute_var(port_ret, confidence=0.95)
        var_99 = self.compute_var(port_ret, confidence=0.99)
        cvar_95 = self.compute_cvar(port_ret, confidence=0.95)

        var_pct_95 = var_95 * 100.0   # convert to %

        # 3. Concentration
        if portfolio_value > 0 and positions:
            max_pos_value = max(positions.values(), default=0.0)
            concentration = (max_pos_value / portfolio_value) * 100.0
        else:
            concentration = 0.0

        # 4. Correlation risk
        avg_corr = self._avg_pairwise_correlation(
            list(positions.keys()), returns_history
        )

        # 5. Volatility regime
        vol_regime = self.classify_volatility(port_ret)

        # 6. Max drawdown
        max_dd = self._max_drawdown(port_ret)

        # 7. Risk score
        risk_score = self.compute_risk_score(
            var_pct=var_pct_95,
            concentration=concentration,
            correlation=avg_corr,
            vol_regime=vol_regime,
        )

        # 8. Alerts
        alerts = self._generate_alerts(
            var_pct=var_pct_95,
            concentration=concentration,
            avg_corr=avg_corr,
            vol_regime=vol_regime,
            risk_score=risk_score,
        )

        snapshot = RiskSnapshot(
            timestamp=datetime.now(timezone.utc).isoformat(),
            portfolio_value=float(portfolio_value),
            daily_var_95=float(var_95),
            daily_var_99=float(var_99),
            daily_cvar_95=float(cvar_95),
            max_drawdown_current=float(max_dd),
            position_concentration=float(concentration),
            correlation_risk=float(avg_corr),
            volatility_regime=vol_regime,
            risk_score=float(risk_score),
            alerts=alerts,
        )
        self.history.append(snapshot)
        return snapshot

    def should_reduce_risk(self) -> bool:
        """Based on recent snapshots, should we reduce risk?

        Returns True if the latest snapshot has a risk score above 75
        or the volatility regime is 'extreme'.
        """
        if not self.history:
            return False
        latest = self.history[-1]
        return latest.risk_score > 75 or latest.volatility_regime == "extreme"

    def get_history(self, days: int = 30) -> List[Dict[str, Any]]:
        """Return the N most recent snapshots as dicts."""
        return [s.to_dict() for s in self.history[-days:]]
