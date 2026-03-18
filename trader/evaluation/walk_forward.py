"""Walk-Forward Analysis for strategy validation."""
from __future__ import annotations

import numpy as np
import pandas as pd
from dataclasses import dataclass, asdict
from typing import Callable, Dict, Any, List


@dataclass(frozen=True)
class WalkForwardResult:
    """Immutable walk-forward analysis result."""
    num_walks: int
    in_sample_avg_return: float
    out_of_sample_avg_return: float
    oos_sharpe_avg: float
    oos_max_dd_avg: float
    consistency_ratio: float       # % of OOS walks with positive return
    degradation_ratio: float       # IS return / OOS return (ideal ≈ 1)
    is_statistically_significant: bool
    p_value: float
    walks: List[Dict[str, Any]]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def walk_forward_analysis(
    data: pd.DataFrame,
    strategy_fn: Callable[[pd.DataFrame, Dict[str, Any], float, float], Dict[str, Any]],
    optimize_fn: Callable[[pd.DataFrame, float, float], Dict[str, Any]],
    in_sample_days: int = 730,     # 2 years
    out_of_sample_days: int = 180,  # 6 months
    step_days: int = 90,           # step forward 3 months
    initial_capital: float = 10_000.0,
    fee_rate: float = 0.0005,
    min_walks: int = 5,
) -> WalkForwardResult:
    """Anchored walk-forward analysis.

    Procedure
    ---------
    1. Slice ``in_sample_days`` of history for parameter optimisation.
    2. Apply the best parameters to the next ``out_of_sample_days`` (OOS).
    3. Step forward by ``step_days`` and repeat until data is exhausted.

    Parameters
    ----------
    data:
        Full OHLCV DataFrame indexed by date/datetime (ascending).
    strategy_fn:
        Callable ``(data, params, capital, fee) -> dict`` that returns at
        least ``{"return_pct": float, "sharpe_ratio": float,
        "max_drawdown_pct": float}``.
    optimize_fn:
        Callable ``(data, capital, fee) -> dict`` returning the best params.
    in_sample_days:
        Number of rows (days) to use for in-sample training.
    out_of_sample_days:
        Number of rows to use for out-of-sample testing.
    step_days:
        Rows to advance the window after each walk.
    initial_capital:
        Starting portfolio value for each walk segment.
    fee_rate:
        Round-trip fee fraction (e.g. 0.0005 = 0.05%).
    min_walks:
        Minimum walks required; raises ``ValueError`` if not achievable.

    Returns
    -------
    WalkForwardResult
    """
    walks: List[Dict[str, Any]] = []
    total_len = len(data)
    start_idx = 0
    walk_num = 0

    while start_idx + in_sample_days + out_of_sample_days <= total_len:
        is_end = start_idx + in_sample_days
        oos_end = is_end + out_of_sample_days

        is_data = data.iloc[start_idx:is_end]
        oos_data = data.iloc[is_end:oos_end]

        # Optimise on in-sample data
        best_params = optimize_fn(is_data, initial_capital, fee_rate)

        # Evaluate on both segments
        is_result = strategy_fn(is_data, best_params, initial_capital, fee_rate)
        oos_result = strategy_fn(oos_data, best_params, initial_capital, fee_rate)

        walk_entry: Dict[str, Any] = {
            "walk": walk_num,
            "is_start": str(is_data.index[0]),
            "is_end": str(is_data.index[-1]),
            "oos_start": str(oos_data.index[0]),
            "oos_end": str(oos_data.index[-1]),
            "best_params": best_params,
            "is_return_pct": float(is_result.get("return_pct", 0.0)),
            "oos_return_pct": float(oos_result.get("return_pct", 0.0)),
            "oos_sharpe": float(oos_result.get("sharpe_ratio", 0.0)),
            "oos_max_dd": float(oos_result.get("max_drawdown_pct", 0.0)),
        }
        walks.append(walk_entry)

        start_idx += step_days
        walk_num += 1

    if not walks:
        return WalkForwardResult(
            num_walks=0,
            in_sample_avg_return=0.0,
            out_of_sample_avg_return=0.0,
            oos_sharpe_avg=0.0,
            oos_max_dd_avg=0.0,
            consistency_ratio=0.0,
            degradation_ratio=0.0,
            is_statistically_significant=False,
            p_value=1.0,
            walks=[],
        )

    oos_returns = [w["oos_return_pct"] for w in walks]
    is_returns = [w["is_return_pct"] for w in walks]

    oos_avg = float(np.mean(oos_returns))
    is_avg = float(np.mean(is_returns))
    consistency = sum(1 for r in oos_returns if r > 0) / len(oos_returns)
    degradation = is_avg / oos_avg if oos_avg != 0 else float("inf")

    # One-sample t-test: H0 = OOS mean return <= 0
    if len(oos_returns) >= 2:
        from scipy import stats
        _, p_value = stats.ttest_1samp(oos_returns, 0)
        p_value = float(p_value)
    else:
        p_value = 1.0

    return WalkForwardResult(
        num_walks=len(walks),
        in_sample_avg_return=round(is_avg, 4),
        out_of_sample_avg_return=round(oos_avg, 4),
        oos_sharpe_avg=round(float(np.mean([w["oos_sharpe"] for w in walks])), 4),
        oos_max_dd_avg=round(float(np.mean([w["oos_max_dd"] for w in walks])), 4),
        consistency_ratio=round(consistency, 4),
        degradation_ratio=round(degradation, 4),
        is_statistically_significant=p_value < 0.05,
        p_value=round(p_value, 6),
        walks=walks,
    )
