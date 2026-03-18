"""Monte Carlo Simulation for strategy robustness testing."""
from __future__ import annotations

import numpy as np
from dataclasses import dataclass, asdict
from typing import Dict, Any, Sequence


@dataclass(frozen=True)
class MonteCarloResult:
    """Immutable Monte Carlo simulation result."""
    num_simulations: int
    original_return_pct: float
    mean_return_pct: float
    median_return_pct: float
    std_return_pct: float
    percentile_5: float
    percentile_25: float
    percentile_75: float
    percentile_95: float
    probability_of_loss: float     # P(return < 0)
    probability_of_ruin: float     # P(max drawdown > 50%)
    mean_max_drawdown_pct: float
    worst_case_return_pct: float
    best_case_return_pct: float
    confidence_95_lower: float     # 2.5th percentile
    confidence_95_upper: float     # 97.5th percentile

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def monte_carlo_simulation(
    trade_returns: Sequence[float],
    num_simulations: int = 1000,
    initial_capital: float = 10_000.0,
    seed: int = 42,
) -> MonteCarloResult:
    """Monte Carlo simulation by shuffling the trade-return sequence.

    Tests whether strategy performance is robust to the order in which
    trades are executed.  A robust strategy should show positive expected
    return regardless of trade ordering.

    Parameters
    ----------
    trade_returns:
        Sequence of per-trade fractional returns, e.g. ``[0.02, -0.01, ...]``.
        Each value represents (pnl / entry_value) for one trade.
    num_simulations:
        Number of random shuffles to run.
    initial_capital:
        Starting portfolio value used to compute equity curves.
    seed:
        Random seed for reproducibility.

    Returns
    -------
    MonteCarloResult
    """
    returns = np.array(trade_returns, dtype=np.float64)

    if len(returns) == 0:
        return _empty_result()

    rng = np.random.default_rng(seed)

    # Original-sequence performance
    original_equity = initial_capital * np.cumprod(1.0 + returns)
    original_return = float((original_equity[-1] / initial_capital - 1) * 100)

    sim_returns = np.empty(num_simulations, dtype=np.float64)
    sim_max_dds = np.empty(num_simulations, dtype=np.float64)

    for i in range(num_simulations):
        shuffled = rng.permutation(returns)
        equity = initial_capital * np.cumprod(1.0 + shuffled)

        sim_returns[i] = (equity[-1] / initial_capital - 1) * 100

        # Max drawdown for this simulation path
        peak = np.maximum.accumulate(equity)
        drawdown = (equity - peak) / peak * 100
        sim_max_dds[i] = float(drawdown.min())

    return MonteCarloResult(
        num_simulations=num_simulations,
        original_return_pct=round(original_return, 4),
        mean_return_pct=round(float(np.mean(sim_returns)), 4),
        median_return_pct=round(float(np.median(sim_returns)), 4),
        std_return_pct=round(float(np.std(sim_returns)), 4),
        percentile_5=round(float(np.percentile(sim_returns, 5)), 4),
        percentile_25=round(float(np.percentile(sim_returns, 25)), 4),
        percentile_75=round(float(np.percentile(sim_returns, 75)), 4),
        percentile_95=round(float(np.percentile(sim_returns, 95)), 4),
        probability_of_loss=round(float(np.mean(sim_returns < 0)), 4),
        probability_of_ruin=round(float(np.mean(sim_max_dds < -50)), 4),
        mean_max_drawdown_pct=round(float(np.mean(sim_max_dds)), 4),
        worst_case_return_pct=round(float(np.min(sim_returns)), 4),
        best_case_return_pct=round(float(np.max(sim_returns)), 4),
        confidence_95_lower=round(float(np.percentile(sim_returns, 2.5)), 4),
        confidence_95_upper=round(float(np.percentile(sim_returns, 97.5)), 4),
    )


def _empty_result() -> MonteCarloResult:
    return MonteCarloResult(
        num_simulations=0,
        original_return_pct=0.0,
        mean_return_pct=0.0,
        median_return_pct=0.0,
        std_return_pct=0.0,
        percentile_5=0.0,
        percentile_25=0.0,
        percentile_75=0.0,
        percentile_95=0.0,
        probability_of_loss=0.0,
        probability_of_ruin=0.0,
        mean_max_drawdown_pct=0.0,
        worst_case_return_pct=0.0,
        best_case_return_pct=0.0,
        confidence_95_lower=0.0,
        confidence_95_upper=0.0,
    )
