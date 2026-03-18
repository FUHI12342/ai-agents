"""Portfolio optimization using PyPortfolioOpt.

Provides multiple optimization methods:
1. Maximum Sharpe Ratio (tangent portfolio)
2. Minimum Volatility (most conservative)
3. Risk Parity (equal risk contribution)
4. Maximum Return for given risk level
5. Black-Litterman (with views from strategy signals)
"""
from __future__ import annotations
import numpy as np
import pandas as pd
from dataclasses import dataclass, asdict
from typing import Dict, Any, List, Optional, Tuple


@dataclass(frozen=True)
class PortfolioAllocation:
    """Immutable portfolio allocation result."""

    method: str  # "max_sharpe", "min_volatility", "risk_parity", "black_litterman"
    weights: Dict[str, float]  # symbol -> weight (0.0 to 1.0)
    expected_return: float  # annualized
    expected_volatility: float  # annualized
    sharpe_ratio: float
    cash_weight: float  # portion held in cash (1 - sum(weights))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class PortfolioOptimizer:
    """Multi-method portfolio optimizer."""

    def __init__(self, risk_free_rate: float = 0.0, frequency: int = 365):
        self.risk_free_rate = risk_free_rate
        self.frequency = frequency  # 365 for crypto, 252 for stocks

    def optimize(
        self,
        returns_df: pd.DataFrame,  # columns = symbols, rows = daily returns
        method: str = "max_sharpe",
        target_volatility: Optional[float] = None,
        strategy_views: Optional[Dict[str, float]] = None,  # symbol -> expected return view
        max_weight: float = 0.4,  # max allocation per asset
        min_weight: float = 0.0,
    ) -> PortfolioAllocation:
        """Optimize portfolio allocation.

        Args:
            returns_df: DataFrame of daily returns, columns = asset symbols.
            method: Optimization method — one of "max_sharpe", "min_volatility",
                    "risk_parity", "black_litterman", or "equal_weight".
            target_volatility: Target annualized volatility (used with
                               "efficient_risk" method if implemented).
            strategy_views: Absolute return views for Black-Litterman
                            (symbol -> expected annual return).
            max_weight: Maximum weight per asset (0.0–1.0).
            min_weight: Minimum weight per asset (0.0–1.0).

        Returns:
            PortfolioAllocation with weights, performance metrics, and cash residual.
        """
        from pypfopt import EfficientFrontier, risk_models, expected_returns
        from pypfopt import BlackLittermanModel

        # --- Expected returns and covariance matrix ---
        # pypfopt's mean_historical_return and sample_cov expect a price
        # DataFrame (not returns). Convert once here.
        price_df = (1 + returns_df).cumprod()

        mu = expected_returns.mean_historical_return(
            price_df, compounding=True, frequency=self.frequency
        )
        S = risk_models.sample_cov(price_df, frequency=self.frequency)

        # Guard: if max_weight is too tight for the number of assets (e.g.
        # max_weight=0.4 with 3 assets requires filling ≥1.0 but cap is 1.2),
        # loosen it to 1/n so the solver is always feasible.
        n_assets = len(returns_df.columns)
        effective_max = max(max_weight, 1.0 / n_assets) if n_assets > 0 else max_weight

        # --- Dispatch to optimization method ---
        if method == "max_sharpe":
            # max_sharpe is infeasible when all expected returns are below the
            # risk-free rate (the solver cannot find a positive Sharpe ratio).
            # Fall back gracefully to min_volatility in that scenario.
            from pypfopt.exceptions import OptimizationError as _OE
            ef = EfficientFrontier(mu, S, weight_bounds=(min_weight, effective_max))
            try:
                ef.max_sharpe(risk_free_rate=self.risk_free_rate)
            except _OE:
                # All assets have negative excess returns; minimize volatility instead
                ef = EfficientFrontier(mu, S, weight_bounds=(min_weight, effective_max))
                ef.min_volatility()
                method = "max_sharpe(fallback:min_vol)"
            weights = dict(ef.clean_weights())
            perf = ef.portfolio_performance(risk_free_rate=self.risk_free_rate)

        elif method == "min_volatility":
            ef = EfficientFrontier(mu, S, weight_bounds=(min_weight, effective_max))
            ef.min_volatility()
            weights = dict(ef.clean_weights())
            perf = ef.portfolio_performance(risk_free_rate=self.risk_free_rate)

        elif method == "risk_parity":
            # Equal Risk Contribution: weight inversely proportional to volatility.
            # This is a closed-form approximation; full ERC requires numerical solver.
            vols = returns_df.std() * np.sqrt(self.frequency)
            # Guard against zero volatility (e.g. constant price series)
            vols = vols.replace(0, np.nan).fillna(vols[vols > 0].min())
            inv_vols = 1.0 / vols
            rp_weights_series = inv_vols / inv_vols.sum()
            weights = {
                col: round(float(w), 6)
                for col, w in rp_weights_series.items()
            }

            # Calculate portfolio performance manually
            w_arr = np.array([weights[c] for c in returns_df.columns])
            port_ret = float(mu.values @ w_arr)
            port_vol = float(np.sqrt(w_arr @ S.values @ w_arr))
            port_sharpe = (
                (port_ret - self.risk_free_rate) / port_vol if port_vol > 0 else 0.0
            )
            perf = (port_ret, port_vol, port_sharpe)

        elif method == "black_litterman":
            if not strategy_views:
                raise ValueError(
                    "strategy_views must be provided for black_litterman method"
                )
            # Use strategy signals as absolute return views (investor views).
            bl = BlackLittermanModel(S, pi="equal", absolute_views=strategy_views)
            bl_returns = bl.bl_returns()

            ef = EfficientFrontier(bl_returns, S, weight_bounds=(min_weight, effective_max))
            ef.max_sharpe(risk_free_rate=self.risk_free_rate)
            weights = dict(ef.clean_weights())
            # Re-evaluate performance with original mu for consistency
            perf = ef.portfolio_performance(risk_free_rate=self.risk_free_rate)

        elif method == "efficient_risk" and target_volatility is not None:
            ef = EfficientFrontier(mu, S, weight_bounds=(min_weight, effective_max))
            ef.efficient_risk(target_volatility=target_volatility)
            weights = dict(ef.clean_weights())
            perf = ef.portfolio_performance(risk_free_rate=self.risk_free_rate)

        else:
            # Fallback: equal weight
            n = len(returns_df.columns)
            w = round(1.0 / n, 6)
            weights = {col: w for col in returns_df.columns}
            w_arr = np.array(list(weights.values()))
            port_ret = float(mu.values @ w_arr)
            port_vol = float(np.sqrt(w_arr @ S.values @ w_arr))
            port_sharpe = (
                (port_ret - self.risk_free_rate) / port_vol if port_vol > 0 else 0.0
            )
            perf = (port_ret, port_vol, port_sharpe)
            method = "equal_weight"

        # Cash = uninvested residual (weights may not sum to exactly 1 after clean_weights)
        cash = max(0.0, 1.0 - sum(weights.values()))

        return PortfolioAllocation(
            method=method,
            weights={k: round(v, 6) for k, v in weights.items()},
            expected_return=round(float(perf[0]), 6),
            expected_volatility=round(float(perf[1]), 6),
            sharpe_ratio=round(float(perf[2]), 6),
            cash_weight=round(cash, 6),
        )
