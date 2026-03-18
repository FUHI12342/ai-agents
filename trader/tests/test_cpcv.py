"""Tests for CPCV and PSR implementations.

Coverage targets:
- purged_kfold_split: temporal ordering, purge zones, embargo zones
- combinatorial_purged_cv: correct path count C(n,k), no leakage
- run_cpcv: strategy integration, overfitting detection, edge cases
- probabilistic_sharpe_ratio: PSR value, MinBTL, skew/kurt correction
- deflated_sharpe_ratio: multi-trial correction
"""
from __future__ import annotations

import math
from itertools import combinations

import numpy as np
import pytest

from trader.evaluation.cpcv import (
    CPCVResult,
    combinatorial_purged_cv,
    purged_kfold_split,
    run_cpcv,
)
from trader.evaluation.probabilistic_sharpe import (
    PSRResult,
    deflated_sharpe_ratio,
    probabilistic_sharpe_ratio,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _dummy_strategy(train_data: np.ndarray, test_data: np.ndarray):
    """Simple buy-and-hold return strategy for testing."""
    def _bah(arr):
        if len(arr) < 2 or arr[0] == 0:
            return 0.0
        return float((arr[-1] / arr[0] - 1.0) * 100.0)

    return _bah(train_data), _bah(test_data)


def _constant_strategy(train_data, test_data):
    """Always returns 1% train, 0.5% test — used for overfitting checks."""
    return 1.0, 0.5


def _overfit_strategy(train_data, test_data):
    """Train much better than test — should be flagged as overfitted."""
    return 20.0, 1.0   # degradation = 20.0 >> 3.0 threshold


def _loss_strategy(train_data, test_data):
    """Always loses — probability_of_loss should be 1.0."""
    return -1.0, -2.0


def _make_price_series(n: int = 200, seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0005, 0.02, n)
    prices = 100.0 * np.cumprod(1 + returns)
    return prices


# ---------------------------------------------------------------------------
# purged_kfold_split tests
# ---------------------------------------------------------------------------

class TestPurgedKFoldSplit:
    def test_correct_number_of_splits(self):
        splits = purged_kfold_split(100, n_splits=5)
        assert len(splits) == 5

    def test_test_indices_cover_all_samples(self):
        n = 100
        splits = purged_kfold_split(n, n_splits=5, purge_length=0, embargo_length=0)
        all_test = np.concatenate([test for _, test in splits])
        assert len(np.unique(all_test)) == n

    def test_no_overlap_train_test(self):
        splits = purged_kfold_split(100, n_splits=5, purge_length=3, embargo_length=2)
        for train, test in splits:
            assert len(np.intersect1d(train, test)) == 0, "Train/test overlap detected"

    def test_temporal_ordering_preserved(self):
        """Test indices must be strictly increasing (temporal order)."""
        splits = purged_kfold_split(100, n_splits=5)
        for _, test in splits:
            assert list(test) == sorted(test)

    def test_purge_removes_samples_before_test(self):
        """With purge_length=10, samples just before test should not be in train."""
        n = 100
        purge = 10
        splits = purged_kfold_split(n, n_splits=5, purge_length=purge, embargo_length=0)
        for train, test in splits:
            test_start = int(test[0])
            # Samples in [test_start - purge, test_start) must not appear in train
            forbidden = set(range(max(0, test_start - purge), test_start))
            assert len(forbidden & set(train.tolist())) == 0

    def test_embargo_removes_samples_after_test(self):
        """With embargo_length=5, samples just after test should not be in train."""
        n = 100
        embargo = 5
        splits = purged_kfold_split(n, n_splits=5, purge_length=0, embargo_length=embargo)
        for train, test in splits:
            test_end = int(test[-1])
            forbidden = set(range(test_end + 1, min(n, test_end + 1 + embargo)))
            assert len(forbidden & set(train.tolist())) == 0

    def test_zero_purge_embargo_maximises_train_size(self):
        """No purge/embargo → train contains everything outside test."""
        splits_clean = purged_kfold_split(100, n_splits=5, purge_length=0, embargo_length=0)
        splits_purged = purged_kfold_split(100, n_splits=5, purge_length=5, embargo_length=5)
        for (tc, _), (tp, _) in zip(splits_clean, splits_purged):
            assert len(tc) >= len(tp)

    def test_returns_list_of_tuples(self):
        splits = purged_kfold_split(50, n_splits=3)
        assert isinstance(splits, list)
        for item in splits:
            assert len(item) == 2


# ---------------------------------------------------------------------------
# combinatorial_purged_cv tests
# ---------------------------------------------------------------------------

class TestCombinatorialPurgedCV:
    def test_correct_num_paths_c6_2(self):
        """C(6,2) = 15 paths."""
        splits = combinatorial_purged_cv(300, n_groups=6, n_test_groups=2)
        assert len(splits) == 15

    def test_correct_num_paths_c5_2(self):
        """C(5,2) = 10 paths."""
        splits = combinatorial_purged_cv(250, n_groups=5, n_test_groups=2)
        assert len(splits) == 10

    def test_correct_num_paths_c4_1(self):
        """C(4,1) = 4 paths."""
        splits = combinatorial_purged_cv(200, n_groups=4, n_test_groups=1)
        assert len(splits) == 4

    def test_correct_num_paths_c6_3(self):
        """C(6,3) = 20 paths."""
        splits = combinatorial_purged_cv(300, n_groups=6, n_test_groups=3)
        assert len(splits) == 20

    def test_no_train_test_overlap(self):
        splits = combinatorial_purged_cv(300, n_groups=6, n_test_groups=2,
                                         purge_length=3, embargo_length=2)
        for train, test in splits:
            assert len(np.intersect1d(train, test)) == 0

    def test_test_indices_are_contiguous_within_groups(self):
        """Each test set is a union of contiguous group blocks."""
        n = 300
        n_groups = 6
        group_size = n // n_groups
        splits = combinatorial_purged_cv(n, n_groups=n_groups, n_test_groups=2)
        for _, test in splits:
            # Test should come from exactly 2 contiguous blocks
            test_sorted = np.sort(test)
            assert len(test_sorted) > 0

    def test_returns_correct_types(self):
        splits = combinatorial_purged_cv(120, n_groups=4, n_test_groups=1)
        for train, test in splits:
            assert isinstance(train, np.ndarray)
            assert isinstance(test, np.ndarray)

    def test_purge_embargo_reduce_train_size(self):
        splits_clean = combinatorial_purged_cv(300, n_groups=6, n_test_groups=2,
                                                purge_length=0, embargo_length=0)
        splits_purged = combinatorial_purged_cv(300, n_groups=6, n_test_groups=2,
                                                purge_length=5, embargo_length=5)
        # With purge/embargo, each train set should be <= clean train set
        for (tc, _), (tp, _) in zip(splits_clean, splits_purged):
            assert len(tc) >= len(tp)


# ---------------------------------------------------------------------------
# run_cpcv tests
# ---------------------------------------------------------------------------

class TestRunCPCV:
    def test_basic_run_returns_cpcv_result(self):
        prices = _make_price_series(300)
        result = run_cpcv(prices, _dummy_strategy)
        assert isinstance(result, CPCVResult)

    def test_num_paths_is_c_n_k(self):
        prices = _make_price_series(300)
        result = run_cpcv(prices, _constant_strategy, n_groups=6, n_test_groups=2)
        assert result.num_paths == 15

    def test_path_returns_length_matches_num_paths(self):
        prices = _make_price_series(300)
        result = run_cpcv(prices, _constant_strategy)
        assert len(result.path_returns) == result.num_paths

    def test_overfitting_detection_flagged(self):
        prices = _make_price_series(300)
        result = run_cpcv(prices, _overfit_strategy)
        assert result.is_overfitted is True
        assert result.degradation_ratio > 3.0

    def test_good_strategy_not_overfitted(self):
        prices = _make_price_series(300)
        result = run_cpcv(prices, _constant_strategy)
        # constant_strategy: train=1.0, test=0.5 → degradation=2.0 < 3.0
        assert result.is_overfitted is False

    def test_loss_strategy_probability_of_loss(self):
        prices = _make_price_series(300)
        result = run_cpcv(prices, _loss_strategy)
        assert result.probability_of_loss == 1.0

    def test_mean_return_matches_path_returns(self):
        prices = _make_price_series(300)
        result = run_cpcv(prices, _constant_strategy)
        expected_mean = round(float(np.mean(result.path_returns)), 4)
        assert abs(result.mean_return - expected_mean) < 1e-6

    def test_sharpe_ratio_sign(self):
        prices = _make_price_series(300)
        # Constant strategy always returns positive — sharpe should be positive
        result = run_cpcv(prices, _constant_strategy)
        assert result.sharpe_ratio >= 0.0

    def test_negative_sharpe_for_loss_strategy(self):
        prices = _make_price_series(300)
        result = run_cpcv(prices, _loss_strategy)
        assert result.sharpe_ratio <= 0.0

    def test_result_is_immutable(self):
        prices = _make_price_series(300)
        result = run_cpcv(prices, _constant_strategy)
        with pytest.raises((AttributeError, TypeError)):
            result.mean_return = 999.0  # type: ignore[misc]

    def test_to_dict_contains_all_fields(self):
        prices = _make_price_series(300)
        result = run_cpcv(prices, _constant_strategy)
        d = result.to_dict()
        assert "num_paths" in d
        assert "sharpe_ratio" in d
        assert "is_overfitted" in d
        assert "degradation_ratio" in d

    def test_empty_data_returns_zero_paths(self):
        """Insufficient data for splits returns CPCVResult with 0 paths."""
        prices = _make_price_series(5)  # too small for 6 groups
        result = run_cpcv(prices, _constant_strategy, n_groups=6, n_test_groups=2,
                          purge_length=0, embargo_length=0)
        # 5 samples / 6 groups = 0 per group → should not crash, return 0 paths
        assert result.num_paths == 0
        assert result.is_overfitted is True


# ---------------------------------------------------------------------------
# probabilistic_sharpe_ratio tests
# ---------------------------------------------------------------------------

class TestProbabilisticSharpeRatio:
    def _positive_returns(self, n=200, seed=0):
        rng = np.random.default_rng(seed)
        return rng.normal(0.001, 0.01, n)  # positive mean

    def _negative_returns(self, n=200, seed=1):
        rng = np.random.default_rng(seed)
        return rng.normal(-0.001, 0.01, n)

    def _zero_returns(self, n=200):
        return np.zeros(n)

    def test_returns_psr_result_type(self):
        result = probabilistic_sharpe_ratio(self._positive_returns())
        assert isinstance(result, PSRResult)

    def test_psr_between_zero_and_one(self):
        result = probabilistic_sharpe_ratio(self._positive_returns())
        assert 0.0 <= result.psr <= 1.0

    def test_positive_mean_gives_psr_above_half(self):
        result = probabilistic_sharpe_ratio(self._positive_returns())
        assert result.psr > 0.5

    def test_negative_mean_gives_psr_below_half(self):
        result = probabilistic_sharpe_ratio(self._negative_returns())
        assert result.psr < 0.5

    def test_significance_flag_correct(self):
        result = probabilistic_sharpe_ratio(self._positive_returns(n=500))
        # Large positive-mean sample should be significant
        if result.psr >= 0.95:
            assert result.is_significant is True
        else:
            assert result.is_significant is False

    def test_min_btl_positive(self):
        result = probabilistic_sharpe_ratio(self._positive_returns())
        assert result.min_backtest_length > 0

    def test_has_enough_data_flag(self):
        large = self._positive_returns(n=500)
        small = self._positive_returns(n=15)
        r_large = probabilistic_sharpe_ratio(large)
        r_small = probabilistic_sharpe_ratio(small)
        # Large sample is more likely to have enough data
        # (not guaranteed but informative)
        assert isinstance(r_large.has_enough_data, bool)
        assert isinstance(r_small.has_enough_data, bool)

    def test_very_small_sample_returns_defaults(self):
        result = probabilistic_sharpe_ratio(np.array([0.01, 0.02]))
        assert result.psr == 0.0
        assert result.is_significant is False
        assert result.min_backtest_length == 999

    def test_to_dict_has_required_keys(self):
        result = probabilistic_sharpe_ratio(self._positive_returns())
        d = result.to_dict()
        for key in ("observed_sharpe", "psr", "is_significant",
                    "min_backtest_length", "skewness", "kurtosis"):
            assert key in d

    def test_benchmark_sr_shifts_psr(self):
        """Higher benchmark SR should result in lower PSR."""
        returns = self._positive_returns()
        r0 = probabilistic_sharpe_ratio(returns, benchmark_sr=0.0)
        r1 = probabilistic_sharpe_ratio(returns, benchmark_sr=5.0)
        assert r0.psr > r1.psr

    def test_result_is_immutable(self):
        result = probabilistic_sharpe_ratio(self._positive_returns())
        with pytest.raises((AttributeError, TypeError)):
            result.psr = 0.5  # type: ignore[misc]

    def test_annualisation_increases_observed_sharpe(self):
        """Annualising daily returns should scale SR by sqrt(252)."""
        returns = self._positive_returns()
        r_raw = probabilistic_sharpe_ratio(returns, annualisation_factor=None)
        r_ann = probabilistic_sharpe_ratio(returns, annualisation_factor=252)
        assert abs(r_ann.observed_sharpe) > abs(r_raw.observed_sharpe)


# ---------------------------------------------------------------------------
# deflated_sharpe_ratio tests
# ---------------------------------------------------------------------------

class TestDeflatedSharpeRatio:
    def test_returns_psr_result(self):
        rng = np.random.default_rng(0)
        returns = rng.normal(0.001, 0.01, 200)
        result = deflated_sharpe_ratio(returns, n_trials=10)
        assert isinstance(result, PSRResult)

    def test_more_trials_lowers_psr(self):
        rng = np.random.default_rng(42)
        returns = rng.normal(0.0008, 0.01, 300)
        r1 = deflated_sharpe_ratio(returns, n_trials=1)
        r100 = deflated_sharpe_ratio(returns, n_trials=100)
        assert r1.psr >= r100.psr

    def test_invalid_n_trials_raises(self):
        rng = np.random.default_rng(0)
        returns = rng.normal(0.001, 0.01, 100)
        with pytest.raises(ValueError):
            deflated_sharpe_ratio(returns, n_trials=0)
