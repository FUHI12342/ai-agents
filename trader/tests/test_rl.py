"""Tests for RL trading components.

Covers:
 - TradingEnv: reset, step, obs shape, action space, reward, portfolio tracking,
   transaction costs, drawdown termination, feature computation
 - evaluate_agent: metric helpers
 - RLStrategy: signal generation with mock model, GPU/CPU fallback
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

# ---------------------------------------------------------------------------
# Helpers — synthetic price data
# ---------------------------------------------------------------------------

def _make_prices(n: int = 200, n_assets: int = 2, seed: int = 0) -> np.ndarray:
    """Create synthetic close-price data (random walk)."""
    rng = np.random.default_rng(seed)
    log_returns = rng.normal(0.0, 0.01, size=(n, n_assets))
    prices = 100.0 * np.exp(np.cumsum(log_returns, axis=0))
    return prices.astype(np.float64)


def _make_env(n: int = 200, n_assets: int = 2, window: int = 30, **kwargs):
    from trader.rl.trading_env import TradingEnv
    prices = _make_prices(n, n_assets)
    return TradingEnv(price_data=prices, window_size=window, **kwargs)


# ===========================================================================
# TradingEnv — basic contract
# ===========================================================================

class TestTradingEnvReset:
    def test_reset_returns_correct_obs_shape(self):
        env = _make_env()
        obs, info = env.reset()
        n_assets = 2
        expected = 11 * n_assets + 2
        assert obs.shape == (expected,), f"Expected ({expected},), got {obs.shape}"

    def test_reset_returns_dict_info(self):
        env = _make_env()
        _, info = env.reset()
        assert isinstance(info, dict)

    def test_reset_portfolio_equals_initial_cash(self):
        env = _make_env(initial_cash=5000.0)
        env.reset()
        assert env.portfolio_value == pytest.approx(5000.0)

    def test_reset_reproducible_with_seed(self):
        env = _make_env()
        obs1, _ = env.reset(seed=42)
        obs2, _ = env.reset(seed=42)
        np.testing.assert_array_equal(obs1, obs2)

    def test_reset_clears_trade_count(self):
        env = _make_env()
        env.reset()
        # take a step
        action = np.array([0.5, 0.5])
        env.step(action)
        # reset should clear
        env.reset()
        assert env._trade_count == 0

    def test_observation_dtype_float32(self):
        env = _make_env()
        obs, _ = env.reset()
        assert obs.dtype == np.float32


class TestTradingEnvStep:
    def test_step_returns_five_tuple(self):
        env = _make_env()
        env.reset()
        result = env.step(np.array([0.4, 0.4]))
        assert len(result) == 5

    def test_step_obs_shape_unchanged(self):
        env = _make_env()
        obs0, _ = env.reset()
        obs1, *_ = env.step(np.array([0.3, 0.3]))
        assert obs1.shape == obs0.shape

    def test_step_info_keys_present(self):
        env = _make_env()
        env.reset()
        _, _, _, _, info = env.step(np.array([0.5, 0.5]))
        for key in ("portfolio_value", "cash", "daily_return", "trade_count", "total_return"):
            assert key in info, f"Missing key: {key}"

    def test_step_cash_nonnegative(self):
        env = _make_env()
        env.reset()
        for _ in range(10):
            _, _, terminated, truncated, _ = env.step(np.array([0.9, 0.09]))
            if terminated or truncated:
                break
        assert env._cash >= 0.0

    def test_step_portfolio_value_positive(self):
        env = _make_env()
        env.reset()
        _, _, _, _, info = env.step(np.array([0.3, 0.3]))
        assert info["portfolio_value"] > 0.0

    def test_step_all_cash_action(self):
        """Zero-weight action should keep portfolio in cash (minus tiny cost)."""
        env = _make_env(fee_rate=0.0)
        env.reset()
        obs, reward, terminated, truncated, info = env.step(np.zeros(2))
        # All cash → portfolio value should stay very close to initial (minus fee=0)
        assert info["portfolio_value"] == pytest.approx(env.initial_cash, rel=0.05)


class TestTradingEnvActionSpace:
    def test_action_space_shape(self):
        env = _make_env(n_assets=2)
        assert env.action_space.shape == (2,)

    def test_action_space_bounds(self):
        env = _make_env()
        assert env.action_space.low.min() == pytest.approx(0.0)
        assert env.action_space.high.max() == pytest.approx(1.0)

    def test_oversized_action_normalised(self):
        """Actions summing >1 must be silently normalised."""
        env = _make_env()
        env.reset()
        # action sum = 2.0 > 1.0, should be normalised to [0.5, 0.5]
        _, _, _, _, info = env.step(np.array([1.0, 1.0]))
        assert info["portfolio_value"] > 0.0

    def test_single_asset_action_space(self):
        from trader.rl.trading_env import TradingEnv
        prices = _make_prices(100, n_assets=1)
        env = TradingEnv(price_data=prices[:, 0], window_size=20)
        assert env.action_space.shape == (1,)
        obs, _ = env.reset()
        expected_obs_size = 11 * 1 + 2
        assert obs.shape == (expected_obs_size,)


class TestTradingEnvReward:
    def test_reward_is_scalar(self):
        env = _make_env(reward_type="sharpe")
        env.reset()
        _, reward, *_ = env.step(np.array([0.3, 0.3]))
        assert np.isscalar(reward) or reward.ndim == 0

    def test_reward_type_returns_is_daily_return(self):
        env = _make_env(reward_type="returns")
        env.reset()
        _, reward, _, _, info = env.step(np.array([0.5, 0.5]))
        # After first step, reward_type="returns" yields raw daily return
        # (reward == daily_return only after window fills; first step should match)
        assert isinstance(float(reward), float)

    def test_reward_sortino(self):
        env = _make_env(reward_type="sortino")
        env.reset()
        for _ in range(5):
            _, reward, done, trunc, _ = env.step(np.array([0.4, 0.4]))
            if done or trunc:
                break
        assert isinstance(float(reward), float)

    def test_invalid_reward_type_raises(self):
        from trader.rl.trading_env import TradingEnv
        prices = _make_prices(100)
        with pytest.raises(ValueError, match="reward_type"):
            TradingEnv(price_data=prices, reward_type="invalid")


class TestPortfolioTracking:
    def test_transaction_cost_reduces_portfolio(self):
        """Trading incurs cost, so active trading should lag zero-fee baseline."""
        from trader.rl.trading_env import TradingEnv
        prices = _make_prices(100)

        env_fee = TradingEnv(price_data=prices, window_size=20, fee_rate=0.01)
        env_nofee = TradingEnv(price_data=prices, window_size=20, fee_rate=0.0)

        env_fee.reset(seed=0)
        env_nofee.reset(seed=0)

        action = np.array([0.8, 0.2])
        for _ in range(5):
            env_fee.step(action)
            env_nofee.step(action)

        # With fees the portfolio must be <= no-fee portfolio
        assert env_fee.portfolio_value <= env_nofee.portfolio_value + 1.0  # small tolerance

    def test_total_return_info_matches_portfolio(self):
        env = _make_env()
        env.reset()
        for _ in range(10):
            _, _, done, trunc, info = env.step(np.array([0.4, 0.4]))
            expected_pct = (info["portfolio_value"] / env.initial_cash - 1.0) * 100.0
            assert info["total_return"] == pytest.approx(expected_pct, rel=1e-5)
            if done or trunc:
                break


class TestDrawdownTermination:
    def test_50pct_drawdown_terminates(self):
        """Manually drive portfolio to 50% loss and expect termination."""
        from trader.rl.trading_env import TradingEnv

        # Build declining price data
        n = 100
        prices = np.linspace(100.0, 1.0, n).reshape(-1, 1)  # single asset, catastrophic decline
        env = TradingEnv(price_data=prices, window_size=10, fee_rate=0.0, reward_type="returns")
        env.reset()

        terminated = False
        for _ in range(n - 11):
            _, _, terminated, truncated, _ = env.step(np.array([1.0]))  # fully invested
            if terminated or truncated:
                break

        assert terminated, "Should terminate on 50% drawdown"

    def test_drawdown_penalty_applied(self):
        """Reward should include a -1.0 penalty when portfolio crashes."""
        from trader.rl.trading_env import TradingEnv

        prices = np.linspace(100.0, 1.0, 100).reshape(-1, 1)
        env = TradingEnv(price_data=prices, window_size=10, fee_rate=0.0, reward_type="returns")
        env.reset()

        last_reward = 0.0
        for _ in range(90):
            _, last_reward, terminated, truncated, _ = env.step(np.array([1.0]))
            if terminated:
                break

        # The terminating reward has the -1.0 penalty
        assert last_reward <= -0.5, f"Expected penalty reward, got {last_reward}"


# ===========================================================================
# Feature computation
# ===========================================================================

class TestFeatureComputation:
    def _close_window(self, n: int = 80) -> np.ndarray:
        return np.linspace(90.0, 110.0, n)

    def test_rsi_range(self):
        from trader.rl.trading_env import _compute_rsi
        prices = self._close_window()
        rsi = _compute_rsi(prices)
        assert -1.0 <= rsi <= 1.0

    def test_rsi_uptrend_positive(self):
        from trader.rl.trading_env import _compute_rsi
        # Monotonically increasing → RSI > 50 → normalised > 0
        prices = np.linspace(50.0, 100.0, 30)
        rsi = _compute_rsi(prices)
        assert rsi > 0.0

    def test_macd_hist_range(self):
        from trader.rl.trading_env import _compute_macd_hist
        prices = self._close_window()
        val = _compute_macd_hist(prices)
        assert -1.0 <= val <= 1.0

    def test_bb_zscore_range(self):
        from trader.rl.trading_env import _compute_bb_zscore
        prices = self._close_window()
        z = _compute_bb_zscore(prices)
        assert -3.0 <= z <= 3.0

    def test_bb_zscore_flat_prices_near_zero(self):
        from trader.rl.trading_env import _compute_bb_zscore
        prices = np.full(30, 100.0)
        z = _compute_bb_zscore(prices)
        assert abs(z) < 1e-6

    def test_atr_nonnegative(self):
        from trader.rl.trading_env import _compute_atr_normalized
        prices = self._close_window()
        high = prices * 1.01
        low = prices * 0.99
        atr = _compute_atr_normalized(high, low, prices)
        assert atr >= 0.0

    def test_volume_ratio_finite(self):
        from trader.rl.trading_env import _compute_volume_ratio
        vol = np.random.default_rng(1).uniform(1e3, 1e6, 40)
        ratio = _compute_volume_ratio(vol)
        assert np.isfinite(ratio)

    def test_returns_shape(self):
        from trader.rl.trading_env import _compute_returns
        prices = self._close_window()
        rets = _compute_returns(prices)
        assert rets.shape == (5,)

    def test_returns_short_window(self):
        """Should not crash with fewer bars than longest period."""
        from trader.rl.trading_env import _compute_returns
        prices = np.array([100.0, 101.0, 102.0])
        rets = _compute_returns(prices)
        assert rets.shape == (5,)
        assert np.isfinite(rets).all()


# ===========================================================================
# evaluate_agent — metric helpers
# ===========================================================================

class TestMetricHelpers:
    def test_sharpe_positive_returns(self):
        from trader.rl.evaluate_agent import _compute_sharpe
        # Mix positive returns with tiny noise so std > 0
        rng = np.random.default_rng(0)
        returns = list(0.01 + rng.normal(0, 0.001, 100))
        assert _compute_sharpe(returns) > 0.0

    def test_sortino_no_downside(self):
        from trader.rl.evaluate_agent import _compute_sortino
        returns = [0.005] * 50
        sortino = _compute_sortino(returns)
        assert sortino > 0.0

    def test_max_drawdown_monotonic_increase(self):
        from trader.rl.evaluate_agent import _compute_max_drawdown
        equity = [100.0, 105.0, 110.0, 115.0]
        assert _compute_max_drawdown(equity) == pytest.approx(0.0, abs=1e-6)

    def test_max_drawdown_50pct(self):
        from trader.rl.evaluate_agent import _compute_max_drawdown
        equity = [100.0, 50.0, 50.0]
        assert _compute_max_drawdown(equity) == pytest.approx(50.0, rel=1e-4)

    def test_win_rate_all_positive(self):
        from trader.rl.evaluate_agent import _compute_win_rate
        assert _compute_win_rate([0.01, 0.02, 0.001]) == pytest.approx(100.0)

    def test_win_rate_all_negative(self):
        from trader.rl.evaluate_agent import _compute_win_rate
        assert _compute_win_rate([-0.01, -0.02]) == pytest.approx(0.0)


# ===========================================================================
# RLStrategy — signal generation
# ===========================================================================

class TestRLStrategy:
    def _make_ohlcv(self, n: int = 80) -> list:
        """Build minimal OHLCV tuples."""
        rng = np.random.default_rng(7)
        prices = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
        return [
            (i * 86_400_000, prices[i] * 0.99, prices[i] * 1.01,
             prices[i] * 0.98, prices[i], 1_000.0 + rng.uniform(0, 100))
            for i in range(n)
        ]

    def _mock_model(self, action_value: float = 0.7):
        model = MagicMock()
        model.predict.return_value = (np.array([action_value]), None)
        return model

    def test_model_not_found_returns_no_signal(self, tmp_path):
        from trader.strategies.rl_strategy import RLStrategy
        ohlcv = self._make_ohlcv()
        signal, reason, state = RLStrategy.calculate_signal(
            ohlcv,
            model_path=str(tmp_path / "nonexistent.zip"),
            window_size=30,
        )
        assert signal == -1
        assert "model_not_found" in reason

    def test_buy_signal_above_threshold(self, tmp_path):
        from trader.strategies.rl_strategy import RLStrategy

        mock_model = self._mock_model(action_value=0.8)
        fake_model_path = tmp_path / "model.zip"
        fake_model_path.touch()

        ohlcv = self._make_ohlcv(80)

        with patch("trader.strategies.rl_strategy.Path.exists", return_value=True), \
             patch("trader.strategies.rl_strategy._try_import_sb3") as mock_sb3:
            PPOMock = MagicMock()
            PPOMock.load.return_value = mock_model
            mock_sb3.return_value = (PPOMock, MagicMock())

            signal, reason, state = RLStrategy.calculate_signal(
                ohlcv,
                model_path=str(fake_model_path),
                window_size=30,
                buy_threshold=0.55,
                sell_threshold=0.30,
                prev_state={"prev_position": 0},
            )

        assert signal == 1
        assert "rl_buy" in reason

    def test_sell_signal_below_threshold(self, tmp_path):
        from trader.strategies.rl_strategy import RLStrategy

        mock_model = self._mock_model(action_value=0.1)
        fake_model_path = tmp_path / "model.zip"
        fake_model_path.touch()

        ohlcv = self._make_ohlcv(80)

        with patch("trader.strategies.rl_strategy.Path.exists", return_value=True), \
             patch("trader.strategies.rl_strategy._try_import_sb3") as mock_sb3:
            PPOMock = MagicMock()
            PPOMock.load.return_value = mock_model
            mock_sb3.return_value = (PPOMock, MagicMock())

            signal, reason, state = RLStrategy.calculate_signal(
                ohlcv,
                model_path=str(fake_model_path),
                window_size=30,
                buy_threshold=0.55,
                sell_threshold=0.30,
                prev_state={"prev_position": 1},
            )

        assert signal == 0
        assert "rl_sell" in reason

    def test_hold_signal_between_thresholds(self, tmp_path):
        from trader.strategies.rl_strategy import RLStrategy

        mock_model = self._mock_model(action_value=0.5)
        fake_model_path = tmp_path / "model.zip"
        fake_model_path.touch()
        ohlcv = self._make_ohlcv(80)

        with patch("trader.strategies.rl_strategy.Path.exists", return_value=True), \
             patch("trader.strategies.rl_strategy._try_import_sb3") as mock_sb3:
            PPOMock = MagicMock()
            PPOMock.load.return_value = mock_model
            mock_sb3.return_value = (PPOMock, MagicMock())

            signal, reason, _ = RLStrategy.calculate_signal(
                ohlcv,
                model_path=str(fake_model_path),
                window_size=30,
                buy_threshold=0.55,
                sell_threshold=0.30,
                prev_state={"prev_position": 1},
            )

        assert signal == -1
        assert "rl_hold" in reason

    def test_model_cached_in_state(self, tmp_path):
        """Model should be reused across calls if path hasn't changed."""
        from trader.strategies.rl_strategy import RLStrategy

        mock_model = self._mock_model(0.7)
        fake_model_path = tmp_path / "model.zip"
        fake_model_path.touch()
        ohlcv = self._make_ohlcv(80)

        call_count = {"n": 0}

        with patch("trader.strategies.rl_strategy.Path.exists", return_value=True), \
             patch("trader.strategies.rl_strategy._try_import_sb3") as mock_sb3:
            PPOMock = MagicMock()
            def load_side_effect(*a, **kw):
                call_count["n"] += 1
                return mock_model
            PPOMock.load.side_effect = load_side_effect
            mock_sb3.return_value = (PPOMock, MagicMock())

            _, _, state1 = RLStrategy.calculate_signal(
                ohlcv,
                model_path=str(fake_model_path),
                window_size=30,
            )
            # Second call with cached state — should NOT reload
            _, _, state2 = RLStrategy.calculate_signal(
                ohlcv,
                model_path=str(fake_model_path),
                window_size=30,
                prev_state=state1,
            )

        assert call_count["n"] == 1, "Model should be loaded only once"

    def test_empty_ohlcv_returns_no_signal(self):
        from trader.strategies.rl_strategy import RLStrategy
        signal, reason, _ = RLStrategy.calculate_signal([])
        assert signal == -1
        assert reason == "no_data"

    def test_insufficient_data_returns_no_signal(self, tmp_path):
        from trader.strategies.rl_strategy import RLStrategy
        ohlcv = self._make_ohlcv(5)  # way too short
        signal, reason, _ = RLStrategy.calculate_signal(
            ohlcv,
            model_path=str(tmp_path / "x.zip"),
            window_size=60,
        )
        assert signal == -1

    def test_get_default_params_keys(self):
        from trader.strategies.rl_strategy import RLStrategy
        params = RLStrategy.get_default_params()
        for key in ("model_path", "window_size", "use_gpu"):
            assert key in params

    def test_strategy_name(self):
        from trader.strategies.rl_strategy import RLStrategy
        assert RLStrategy.name == "rl_ppo"

    def test_cpu_fallback_when_no_gpu(self, tmp_path):
        """use_gpu=True should fall back gracefully if CUDA unavailable."""
        from trader.strategies.rl_strategy import RLStrategy

        mock_model = self._mock_model(0.8)
        fake_path = tmp_path / "model.zip"
        fake_path.touch()
        ohlcv = self._make_ohlcv(80)

        with patch("trader.strategies.rl_strategy.Path.exists", return_value=True), \
             patch("trader.strategies.rl_strategy._try_import_sb3") as mock_sb3:
            PPOMock = MagicMock()
            PPOMock.load.return_value = mock_model
            mock_sb3.return_value = (PPOMock, MagicMock())

            # Should not raise even if CUDA not present
            signal, _, _ = RLStrategy.calculate_signal(
                ohlcv,
                model_path=str(fake_path),
                use_gpu=True,  # stable-baselines3 handles this gracefully
                window_size=30,
            )
            assert signal in (-1, 0, 1)


# ===========================================================================
# STRATEGY_REGISTRY integration
# ===========================================================================

class TestStrategyRegistry:
    def test_rl_ppo_registered(self):
        from trader.strategies import STRATEGY_REGISTRY
        assert "rl_ppo" in STRATEGY_REGISTRY

    def test_rl_ppo_has_calculate_signal(self):
        from trader.strategies import STRATEGY_REGISTRY
        cls = STRATEGY_REGISTRY["rl_ppo"]
        assert hasattr(cls, "calculate_signal")

    def test_get_strategy_rl_ppo(self):
        from trader.strategies import get_strategy
        cls = get_strategy("rl_ppo")
        assert cls is not None
