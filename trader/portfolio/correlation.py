"""Asset correlation analysis for portfolio risk management."""
from __future__ import annotations
import numpy as np
import pandas as pd
from dataclasses import dataclass, field, asdict
from typing import Dict, Any, Tuple


@dataclass(frozen=True)
class CorrelationAnalysis:
    """Immutable correlation analysis result."""

    correlation_matrix: Dict[str, Dict[str, float]]
    avg_correlation: float
    max_correlation_pair: Tuple[str, str, float]  # (symbol1, symbol2, corr)
    min_correlation_pair: Tuple[str, str, float]
    is_crisis_mode: bool  # True if correlations are abnormally high
    rolling_window: int

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def analyze_correlation(
    returns_df: pd.DataFrame,
    window: int = 60,
    crisis_threshold: float = 0.8,
) -> CorrelationAnalysis:
    """Analyze rolling correlation between assets.

    Uses the most-recent rolling window to compute pairwise correlations.
    Crisis mode is triggered when the average off-diagonal correlation
    exceeds *crisis_threshold*, indicating assets are moving in lockstep
    (a common signature of market stress or crash events).

    Args:
        returns_df: DataFrame of daily returns, columns = asset symbols.
        window: Number of trading days for the rolling window.
        crisis_threshold: Average correlation above which crisis mode activates.

    Returns:
        CorrelationAnalysis with full matrix, extreme pairs, and crisis flag.

    Raises:
        ValueError: If fewer than 2 assets or window exceeds available data.
    """
    if returns_df.shape[1] < 2:
        raise ValueError(
            f"At least 2 assets required for correlation analysis, "
            f"got {returns_df.shape[1]}"
        )
    if len(returns_df) < window:
        raise ValueError(
            f"window={window} exceeds available rows ({len(returns_df)}). "
            "Reduce the window or provide more data."
        )

    # Use the most recent `window` observations
    recent = returns_df.iloc[-window:]
    corr_matrix = recent.corr()

    # Convert to nested dict with rounded values
    corr_dict: Dict[str, Dict[str, float]] = {
        col: {
            row: round(float(corr_matrix.loc[row, col]), 6)
            for row in corr_matrix.index
        }
        for col in corr_matrix.columns
    }

    # Extract unique pairs (upper triangle, excluding diagonal)
    symbols = list(returns_df.columns)
    pairs: list[Tuple[str, str, float]] = []
    for i in range(len(symbols)):
        for j in range(i + 1, len(symbols)):
            s1, s2 = symbols[i], symbols[j]
            pairs.append((s1, s2, float(corr_matrix.loc[s1, s2])))

    if not pairs:
        # Only two assets — single pair
        pairs = [(symbols[0], symbols[1], float(corr_matrix.loc[symbols[0], symbols[1]]))]

    avg_corr = float(np.mean([p[2] for p in pairs]))
    max_pair = max(pairs, key=lambda x: x[2])
    min_pair = min(pairs, key=lambda x: x[2])

    is_crisis = avg_corr > crisis_threshold

    return CorrelationAnalysis(
        correlation_matrix=corr_dict,
        avg_correlation=round(avg_corr, 6),
        max_correlation_pair=max_pair,
        min_correlation_pair=min_pair,
        is_crisis_mode=is_crisis,
        rolling_window=window,
    )
