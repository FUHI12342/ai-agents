"""Combinatorial Purged Cross-Validation (CPCV) for financial time series.

Implements the methodology from Lopez de Prado (2018) to prevent data leakage
and provide an unbiased estimate of strategy performance.

Key concepts:
- Purging: Remove samples near train/test boundary to prevent leakage
- Embargo: Additional buffer after test set to prevent leakage from lookahead
- Combinatorial: Test ALL possible train/test combinations, not just sequential
"""
from __future__ import annotations

import numpy as np
from dataclasses import dataclass, asdict
from typing import List, Tuple, Dict, Any, Callable, Optional
from itertools import combinations


@dataclass(frozen=True)
class CPCVResult:
    """Immutable CPCV result."""
    num_paths: int
    num_groups: int
    num_test_groups: int
    purge_length: int
    embargo_length: int
    path_returns: List[float]    # Return for each combinatorial path
    mean_return: float
    std_return: float
    sharpe_ratio: float
    probability_of_loss: float
    is_overfitted: bool          # True if train >> test performance
    train_mean_return: float
    test_mean_return: float
    degradation_ratio: float     # train/test ratio (high = overfitting)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def purged_kfold_split(
    n_samples: int,
    n_splits: int = 5,
    purge_length: int = 0,
    embargo_length: int = 0,
) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Generate purged K-fold splits for time series data.

    Unlike standard KFold, this:
    1. Maintains temporal ordering (no shuffling)
    2. Purges samples near the train/test boundary
    3. Adds an embargo period after each test fold

    Args:
        n_samples: Total number of samples
        n_splits: Number of folds
        purge_length: Number of samples to purge before test set
        embargo_length: Number of samples to embargo after test set

    Returns:
        List of (train_indices, test_indices) tuples
    """
    indices = np.arange(n_samples)
    fold_size = n_samples // n_splits
    splits = []

    for i in range(n_splits):
        test_start = i * fold_size
        test_end = min((i + 1) * fold_size, n_samples)

        test_idx = indices[test_start:test_end]

        # Purge: remove samples too close before test set
        purge_start = max(0, test_start - purge_length)
        # Embargo: remove samples right after test set
        embargo_end = min(n_samples, test_end + embargo_length)

        # Train = everything except test + purge + embargo
        train_mask = np.ones(n_samples, dtype=bool)
        train_mask[purge_start:embargo_end] = False
        train_idx = indices[train_mask]

        if len(train_idx) > 0 and len(test_idx) > 0:
            splits.append((train_idx, test_idx))

    return splits


def combinatorial_purged_cv(
    n_samples: int,
    n_groups: int = 6,
    n_test_groups: int = 2,
    purge_length: int = 0,
    embargo_length: int = 0,
) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Generate all combinatorial purged CV splits.

    Divides data into n_groups equal groups, then creates ALL possible
    combinations where n_test_groups are used for testing.

    Total paths = C(n_groups, n_test_groups)
    For n_groups=6, n_test_groups=2: C(6,2) = 15 paths

    Args:
        n_samples: Total number of samples
        n_groups: Number of equal-sized groups to divide the data into
        n_test_groups: Number of groups used as test set in each combination
        purge_length: Samples to purge before each test group boundary
        embargo_length: Samples to embargo after each test group boundary

    Returns:
        List of (train_indices, test_indices) tuples, one per combination
    """
    indices = np.arange(n_samples)
    group_size = n_samples // n_groups

    # Guard: if we cannot form n_groups non-empty groups, return empty
    if group_size == 0:
        return []

    # Create groups — last group absorbs any remainder
    groups = []
    for i in range(n_groups):
        start = i * group_size
        end = (i + 1) * group_size if i < n_groups - 1 else n_samples
        g = indices[start:end]
        if len(g) == 0:
            return []  # degenerate — bail out early
        groups.append(g)

    # All combinations of test groups
    splits = []
    for test_group_indices in combinations(range(n_groups), n_test_groups):
        test_idx = np.concatenate([groups[i] for i in test_group_indices])

        # Build purge+embargo mask: mask out test + boundaries
        purge_embargo_mask = np.zeros(n_samples, dtype=bool)
        purge_embargo_mask[test_idx] = True  # test samples themselves

        for tgi in test_group_indices:
            group_start = int(groups[tgi][0])
            group_end = int(groups[tgi][-1])
            # Purge: samples immediately before this test group
            p_start = max(0, group_start - purge_length)
            purge_embargo_mask[p_start:group_start] = True
            # Embargo: samples immediately after this test group
            e_end = min(n_samples, group_end + 1 + embargo_length)
            purge_embargo_mask[group_end + 1:e_end] = True

        train_idx = indices[~purge_embargo_mask]

        if len(train_idx) > 0 and len(test_idx) > 0:
            splits.append((train_idx, test_idx))

    return splits


def run_cpcv(
    data: np.ndarray,
    strategy_fn: Callable,
    n_groups: int = 6,
    n_test_groups: int = 2,
    purge_length: int = 5,
    embargo_length: int = 3,
) -> CPCVResult:
    """Run full CPCV analysis on a strategy.

    Args:
        data: Price or feature data (1D for prices, 2D for features+prices).
              Must be a numpy array with samples along axis 0.
        strategy_fn: Callable that takes (train_data, test_data) and returns
                     (train_return_pct, test_return_pct) as floats.
        n_groups: Number of groups to divide data into (default 6)
        n_test_groups: Number of groups to use as test in each combination
        purge_length: Samples to purge before test boundary
        embargo_length: Samples to embargo after test boundary

    Returns:
        CPCVResult with comprehensive statistics
    """
    data = np.asarray(data)
    n_samples = len(data)
    splits = combinatorial_purged_cv(
        n_samples, n_groups, n_test_groups, purge_length, embargo_length
    )

    if not splits:
        return CPCVResult(
            num_paths=0,
            num_groups=n_groups,
            num_test_groups=n_test_groups,
            purge_length=purge_length,
            embargo_length=embargo_length,
            path_returns=[],
            mean_return=0.0,
            std_return=0.0,
            sharpe_ratio=0.0,
            probability_of_loss=0.0,
            is_overfitted=True,
            train_mean_return=0.0,
            test_mean_return=0.0,
            degradation_ratio=float("inf"),
        )

    train_returns: List[float] = []
    test_returns: List[float] = []

    for train_idx, test_idx in splits:
        train_data = data[train_idx]
        test_data = data[test_idx]

        train_ret, test_ret = strategy_fn(train_data, test_data)
        train_returns.append(float(train_ret))
        test_returns.append(float(test_ret))

    test_arr = np.array(test_returns)
    train_arr = np.array(train_returns)

    mean_test = float(np.mean(test_arr))
    std_test = float(np.std(test_arr, ddof=1)) if len(test_arr) > 1 else 0.0
    mean_train = float(np.mean(train_arr))

    # Annualised Sharpe over cross-val path returns (not daily, so no sqrt(252))
    sharpe = mean_test / std_test if std_test > 0 else 0.0

    prob_loss = float(np.mean(test_arr < 0))

    # Degradation ratio: how much worse is OOS vs IS
    if mean_test != 0:
        degradation = mean_train / mean_test
    else:
        degradation = float("inf")

    is_overfitted = degradation > 3.0 or prob_loss > 0.5

    return CPCVResult(
        num_paths=len(splits),
        num_groups=n_groups,
        num_test_groups=n_test_groups,
        purge_length=purge_length,
        embargo_length=embargo_length,
        path_returns=test_returns,
        mean_return=round(mean_test, 4),
        std_return=round(std_test, 4),
        sharpe_ratio=round(sharpe, 4),
        probability_of_loss=round(prob_loss, 4),
        is_overfitted=is_overfitted,
        train_mean_return=round(mean_train, 4),
        test_mean_return=round(mean_test, 4),
        degradation_ratio=round(degradation, 4),
    )
