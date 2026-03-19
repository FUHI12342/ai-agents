"""Custom Gymnasium trading environment for RL agents.

Observation: OHLCV-derived features + technical indicators + portfolio state
Action: Continuous allocation ratio per asset [0, 1], remainder is cash
Reward: Risk-adjusted return (Sharpe-based, Sortino-based, or raw returns)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

import gymnasium as gym
import numpy as np
from gymnasium import spaces


# ---------------------------------------------------------------------------
# Frozen result types
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StepResult:
    """Immutable step result for logging / evaluation."""
    portfolio_value: float
    cash: float
    daily_return: float
    trade_count: int
    total_return_pct: float


# ---------------------------------------------------------------------------
# Pure indicator functions (no mutation of inputs)
# ---------------------------------------------------------------------------

def _compute_returns(prices: np.ndarray, periods: tuple[int, ...] = (1, 3, 5, 10, 20)) -> np.ndarray:
    """Compute log-returns over multiple look-back periods.

    Returns an array of shape (len(periods),) with values relative to the
    last element of *prices*. Values are clipped to [-3, 3] for stability.
    """
    result = np.zeros(len(periods), dtype=np.float32)
    last = prices[-1]
    if last <= 0.0:
        return result
    for i, p in enumerate(periods):
        if len(prices) > p:
            ref = prices[-p - 1]
            if ref > 0.0:
                result[i] = float(np.clip(np.log(last / ref), -3.0, 3.0))
    return result


def _compute_rsi(prices: np.ndarray, period: int = 14) -> float:
    """Wilder RSI normalised to [-1, 1] (raw 0-100 mapped: 50 → 0)."""
    if len(prices) < period + 1:
        return 0.0
    deltas = np.diff(prices[-(period + 1):])
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = gains.mean()
    avg_loss = losses.mean()
    if avg_loss < 1e-10:
        rsi = 100.0
    else:
        rs = avg_gain / avg_loss
        rsi = 100.0 - 100.0 / (1.0 + rs)
    return float((rsi - 50.0) / 50.0)  # normalise to [-1, 1]


def _compute_macd_hist(prices: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9) -> float:
    """MACD histogram, normalised by current price."""
    if len(prices) < slow + signal:
        return 0.0
    k_fast = 2.0 / (fast + 1)
    k_slow = 2.0 / (slow + 1)
    ema_f = float(prices[0])
    ema_s = float(prices[0])
    for p in prices[1:]:
        ema_f = float(p) * k_fast + ema_f * (1.0 - k_fast)
        ema_s = float(p) * k_slow + ema_s * (1.0 - k_slow)
    macd_line = ema_f - ema_s
    # Approximate signal via EMA of macd on last `signal` deltas — use simple
    # full-series EMA for correctness.
    macd_values: list[float] = []
    ef = float(prices[0])
    es = float(prices[0])
    for p in prices[1:]:
        ef = float(p) * k_fast + ef * (1.0 - k_fast)
        es = float(p) * k_slow + es * (1.0 - k_slow)
        macd_values.append(ef - es)
    if len(macd_values) < signal:
        return 0.0
    k_sig = 2.0 / (signal + 1)
    sig_ema = macd_values[0]
    for v in macd_values[1:]:
        sig_ema = v * k_sig + sig_ema * (1.0 - k_sig)
    hist = macd_line - sig_ema
    ref = float(prices[-1])
    if ref <= 0.0:
        return 0.0
    return float(np.clip(hist / ref, -1.0, 1.0))


def _compute_bb_zscore(prices: np.ndarray, period: int = 20) -> float:
    """Bollinger Band z-score: (price - SMA) / std, clipped to [-3, 3]."""
    if len(prices) < period:
        return 0.0
    window = prices[-period:]
    mu = window.mean()
    sigma = window.std()
    if sigma < 1e-10:
        return 0.0
    return float(np.clip((prices[-1] - mu) / sigma, -3.0, 3.0))


def _compute_atr_normalized(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> float:
    """ATR normalised by close price, representing volatility level."""
    n = len(close)
    if n < period + 1:
        return 0.0
    highs = high[-(period + 1):]
    lows = low[-(period + 1):]
    closes = close[-(period + 1):]
    trs: list[float] = []
    for i in range(1, len(closes)):
        tr = max(
            float(highs[i]) - float(lows[i]),
            abs(float(highs[i]) - float(closes[i - 1])),
            abs(float(lows[i]) - float(closes[i - 1])),
        )
        trs.append(tr)
    atr = float(np.mean(trs))
    ref = float(closes[-1])
    if ref <= 0.0:
        return 0.0
    return float(np.clip(atr / ref, 0.0, 1.0))


def _compute_volume_ratio(volume: np.ndarray, period: int = 20) -> float:
    """Current volume / mean(volume[-period:]), log-scaled and clipped."""
    if len(volume) < period + 1:
        return 0.0
    mean_vol = volume[-(period + 1):-1].mean()
    if mean_vol < 1e-10:
        return 0.0
    ratio = float(volume[-1]) / mean_vol
    return float(np.clip(np.log1p(ratio) - np.log(2.0), -2.0, 2.0))  # log(2)≈0 at ratio=1


# ---------------------------------------------------------------------------
# TradingEnv
# ---------------------------------------------------------------------------

class TradingEnv(gym.Env):
    """Multi-asset portfolio trading environment.

    Parameters
    ----------
    price_data:
        Array of shape (T, n_assets) with *close* prices, or (T,) for
        single-asset mode.  Must not be mutated externally.
    high_data, low_data, volume_data:
        Optional arrays of the same shape as price_data.  When omitted,
        close prices are used as proxies (ATR / volume features become
        approximate but the env remains functional).
    window_size:
        Number of historical bars fed into the observation.
    initial_cash:
        Starting cash in quote currency.
    fee_rate:
        Round-trip commission fraction per trade (0.001 = 0.1 %).
    reward_type:
        "sharpe"   — Sharpe ratio over a rolling window of returns.
        "sortino"  — Sortino ratio (penalises downside volatility only).
        "returns"  — Raw daily return (simple, no volatility adjustment).
    max_steps:
        Hard episode length cap (defaults to all available bars after window).

    Observation vector (per asset × 11 features + 2 global):
        [returns_1d, returns_3d, returns_5d, returns_10d, returns_20d,
         rsi_norm, macd_hist_norm, bb_zscore, atr_norm, vol_ratio,
         position_ratio]  × n_assets
        + [cash_ratio, log_portfolio_growth]

    Action space:
        Continuous [0, 1]^n_assets.  Values are clipped and normalised to
        sum ≤ 1; the remainder is kept as cash.
    """

    metadata = {"render_modes": ["human"]}

    # Features per asset
    _N_ASSET_FEATURES = 11
    # Global features appended after per-asset block
    _N_GLOBAL_FEATURES = 2
    # Rolling window for Sharpe/Sortino reward calculation
    _REWARD_WINDOW = 30
    # Minimum return std to avoid division by zero in Sharpe
    _MIN_STD = 1e-6

    def __init__(
        self,
        price_data: np.ndarray,
        high_data: Optional[np.ndarray] = None,
        low_data: Optional[np.ndarray] = None,
        volume_data: Optional[np.ndarray] = None,
        window_size: int = 60,
        initial_cash: float = 10_000.0,
        fee_rate: float = 0.001,
        reward_type: str = "sharpe",
        max_steps: Optional[int] = None,
    ) -> None:
        super().__init__()

        # Store immutable copies of all input data
        self._close = np.array(price_data, dtype=np.float64)
        if self._close.ndim == 1:
            self._close = self._close[:, np.newaxis]

        n_steps, n_assets = self._close.shape
        self._n_assets: int = n_assets
        self._n_steps: int = n_steps

        self._high = np.array(high_data, dtype=np.float64) if high_data is not None else self._close.copy()
        self._low = np.array(low_data, dtype=np.float64) if low_data is not None else self._close.copy()
        self._volume = np.array(volume_data, dtype=np.float64) if volume_data is not None else np.ones_like(self._close)

        # Reshape 1-D helpers to 2-D
        for attr in ("_high", "_low", "_volume"):
            arr = getattr(self, attr)
            if arr.ndim == 1:
                setattr(self, attr, arr[:, np.newaxis])

        if reward_type not in {"sharpe", "sortino", "returns"}:
            raise ValueError(f"reward_type must be 'sharpe', 'sortino', or 'returns'; got {reward_type!r}")

        self.window_size: int = window_size
        self.initial_cash: float = float(initial_cash)
        self.fee_rate: float = float(fee_rate)
        self.reward_type: str = reward_type
        self.max_steps: int = max_steps or (n_steps - window_size - 1)

        n_obs = self._N_ASSET_FEATURES * n_assets + self._N_GLOBAL_FEATURES
        self.observation_space = spaces.Box(
            low=-np.inf, high=np.inf, shape=(n_obs,), dtype=np.float32
        )
        self.action_space = spaces.Box(
            low=0.0, high=1.0, shape=(n_assets,), dtype=np.float32
        )

        # Mutable state (initialised in reset)
        self._step: int = 0
        self._cash: float = 0.0
        self._holdings: np.ndarray = np.zeros(n_assets)
        self._portfolio_value: float = 0.0
        self._prev_portfolio_value: float = 0.0
        self._returns_history: list[float] = []
        self._trade_count: int = 0

    # ------------------------------------------------------------------
    # Gymnasium API
    # ------------------------------------------------------------------

    def reset(
        self,
        *,
        seed: Optional[int] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> Tuple[np.ndarray, Dict[str, Any]]:
        super().reset(seed=seed)
        self._step = self.window_size
        self._cash = self.initial_cash
        self._holdings = np.zeros(self._n_assets, dtype=np.float64)
        self._portfolio_value = self.initial_cash
        self._prev_portfolio_value = self.initial_cash
        self._returns_history = []
        self._trade_count = 0
        obs = self._get_obs()
        return obs, {}

    def step(
        self, action: np.ndarray
    ) -> Tuple[np.ndarray, float, bool, bool, Dict[str, Any]]:
        # --- Normalise action ---
        action = np.clip(np.asarray(action, dtype=np.float64), 0.0, 1.0)
        total = action.sum()
        if total > 1.0:
            action = action / total

        # --- Current prices ---
        prices = self._get_prices(self._step)

        # --- Target holdings ---
        target_values = action * self._portfolio_value
        target_holdings = target_values / np.maximum(prices, 1e-10)

        # --- Transaction costs ---
        trades = np.abs(target_holdings - self._holdings)
        trade_cost = float(np.sum(trades * prices * self.fee_rate))
        executed_trade = bool(np.any(trades > 1e-10))

        # --- Execute (immutable-style: derive new state without mutating old) ---
        new_holdings = target_holdings.copy()
        equity_in_assets = float(np.sum(new_holdings * prices))
        new_cash = self._portfolio_value - equity_in_assets - trade_cost

        # Clamp to zero if numerical issues push cash slightly negative
        if new_cash < 0.0:
            # Scale back holdings proportionally
            shortfall = -new_cash
            total_asset_val = max(equity_in_assets, 1e-10)
            scale = (total_asset_val - shortfall) / total_asset_val
            new_holdings = new_holdings * max(scale, 0.0)
            new_cash = 0.0

        self._holdings = new_holdings
        self._cash = new_cash
        if executed_trade:
            self._trade_count += 1

        # --- Advance time ---
        self._step += 1
        new_prices = self._get_prices(self._step)

        # --- Update portfolio value ---
        self._prev_portfolio_value = self._portfolio_value
        self._portfolio_value = self._cash + float(np.sum(self._holdings * new_prices))

        # --- Reward ---
        daily_return = (self._portfolio_value / max(self._prev_portfolio_value, 1e-10)) - 1.0
        self._returns_history.append(daily_return)
        reward = float(self._calculate_reward(daily_return))

        # --- Termination ---
        data_exhausted = self._step >= self._n_steps - 1
        steps_used = self._step - self.window_size
        time_limit = steps_used >= self.max_steps
        catastrophic_loss = self._portfolio_value <= self.initial_cash * 0.5

        terminated = data_exhausted or catastrophic_loss
        truncated = time_limit and not terminated

        if catastrophic_loss:
            reward -= 1.0  # penalty for blowing up

        obs = self._get_obs()
        total_return = (self._portfolio_value / self.initial_cash - 1.0) * 100.0
        info: Dict[str, Any] = {
            "portfolio_value": self._portfolio_value,
            "cash": self._cash,
            "daily_return": daily_return,
            "trade_count": self._trade_count,
            "total_return": total_return,
        }
        return obs, reward, terminated, truncated, info

    def render(self, mode: str = "human") -> None:  # type: ignore[override]
        total_return = (self._portfolio_value / self.initial_cash - 1.0) * 100.0
        print(
            f"Step {self._step:4d} | Portfolio: {self._portfolio_value:>12,.2f}"
            f" | Cash: {self._cash:>10,.2f} | Return: {total_return:+.2f}%"
            f" | Trades: {self._trade_count}"
        )

    # ------------------------------------------------------------------
    # Internal helpers (pure functions that don't mutate self)
    # ------------------------------------------------------------------

    def _get_prices(self, step: int) -> np.ndarray:
        """Return close prices at *step* as a 1-D float64 array."""
        return self._close[step].copy()

    def _get_obs(self) -> np.ndarray:
        """Build observation vector from current state."""
        t = self._step
        features: list[float] = []

        for a in range(self._n_assets):
            close_window = self._close[max(0, t - self.window_size): t + 1, a]
            high_window = self._high[max(0, t - self.window_size): t + 1, a]
            low_window = self._low[max(0, t - self.window_size): t + 1, a]
            vol_window = self._volume[max(0, t - self.window_size): t + 1, a]

            # 5 return features
            rets = _compute_returns(close_window)
            features.extend(rets.tolist())

            # RSI normalised
            features.append(_compute_rsi(close_window))

            # MACD histogram
            features.append(_compute_macd_hist(close_window))

            # BB z-score
            features.append(_compute_bb_zscore(close_window))

            # ATR normalised
            features.append(_compute_atr_normalized(high_window, low_window, close_window))

            # Volume ratio
            features.append(_compute_volume_ratio(vol_window))

            # Current position ratio for this asset
            prices = self._get_prices(t)
            asset_value = float(self._holdings[a]) * float(prices[a])
            position_ratio = asset_value / max(self._portfolio_value, 1e-10)
            features.append(float(np.clip(position_ratio, 0.0, 1.0)))

        # Global features
        cash_ratio = self._cash / max(self._portfolio_value, 1e-10)
        features.append(float(np.clip(cash_ratio, 0.0, 1.0)))

        log_growth = float(np.clip(
            np.log(self._portfolio_value / self.initial_cash + 1e-10), -5.0, 5.0
        ))
        features.append(log_growth)

        return np.array(features, dtype=np.float32)

    def _calculate_reward(self, daily_return: float) -> float:
        """Compute scalar reward based on reward_type."""
        if self.reward_type == "returns":
            return daily_return

        window = self._returns_history[-self._REWARD_WINDOW:]
        if len(window) < 2:
            return daily_return

        arr = np.array(window, dtype=np.float64)
        mean_r = arr.mean()

        if self.reward_type == "sharpe":
            std_r = arr.std()
            return float(mean_r / max(std_r, self._MIN_STD))

        # sortino
        downside = arr[arr < 0.0]
        if len(downside) == 0:
            return float(mean_r / self._MIN_STD)
        downside_std = float(np.sqrt(np.mean(downside ** 2)))
        return float(mean_r / max(downside_std, self._MIN_STD))

    # ------------------------------------------------------------------
    # Properties (read-only access to internal state)
    # ------------------------------------------------------------------

    @property
    def n_assets(self) -> int:
        return self._n_assets

    @property
    def portfolio_value(self) -> float:
        return self._portfolio_value

    @property
    def current_step(self) -> int:
        return self._step
