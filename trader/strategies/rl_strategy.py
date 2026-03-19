"""RL-based trading strategy wrapper.

Wraps a trained stable-baselines3 model as a strategy compatible with
the existing STRATEGY_REGISTRY interface.

Signal semantics (matching other strategies):
    +1  — go long / buy
     0  — exit to cash / sell
    -1  — no new signal (hold current position unchanged)

The RL model outputs a continuous allocation weight vector; we convert
the primary asset weight into a discrete signal for compatibility with
the single-asset paper engine.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

import numpy as np

from ..paper_engine import OHLCV

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy import guard for stable-baselines3
# ---------------------------------------------------------------------------

def _try_import_sb3():
    try:
        from stable_baselines3 import PPO, SAC
        return PPO, SAC
    except ImportError as exc:
        raise ImportError(
            "stable-baselines3 is required for RLStrategy. "
            "Install it with: pip install stable-baselines3"
        ) from exc


# ---------------------------------------------------------------------------
# Frozen state dataclass
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RLStrategyState:
    """Immutable per-step state carried between signal calls."""
    # Ring buffer of recent close prices for observation building
    close_buffer: tuple[float, ...]
    high_buffer: tuple[float, ...]
    low_buffer: tuple[float, ...]
    volume_buffer: tuple[float, ...]
    prev_position: int  # last emitted signal (0 or 1)
    step_count: int


# ---------------------------------------------------------------------------
# Feature helpers (same implementations as trading_env, kept independent)
# ---------------------------------------------------------------------------

def _returns(prices: np.ndarray, periods: tuple[int, ...] = (1, 3, 5, 10, 20)) -> np.ndarray:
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


def _rsi_norm(prices: np.ndarray, period: int = 14) -> float:
    if len(prices) < period + 1:
        return 0.0
    deltas = np.diff(prices[-(period + 1):])
    gains = np.where(deltas > 0, deltas, 0.0).mean()
    losses = np.where(deltas < 0, -deltas, 0.0).mean()
    if losses < 1e-10:
        return 1.0
    rs = gains / losses
    rsi = 100.0 - 100.0 / (1.0 + rs)
    return float((rsi - 50.0) / 50.0)


def _macd_hist(prices: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9) -> float:
    if len(prices) < slow + signal:
        return 0.0
    k_f, k_s, k_g = 2.0 / (fast + 1), 2.0 / (slow + 1), 2.0 / (signal + 1)
    ef = es = float(prices[0])
    macd_vals: list[float] = []
    for p in prices[1:]:
        ef = float(p) * k_f + ef * (1.0 - k_f)
        es = float(p) * k_s + es * (1.0 - k_s)
        macd_vals.append(ef - es)
    if len(macd_vals) < signal:
        return 0.0
    sig_e = macd_vals[0]
    for v in macd_vals[1:]:
        sig_e = v * k_g + sig_e * (1.0 - k_g)
    hist = macd_vals[-1] - sig_e
    ref = float(prices[-1])
    return float(np.clip(hist / max(ref, 1e-10), -1.0, 1.0))


def _bb_z(prices: np.ndarray, period: int = 20) -> float:
    if len(prices) < period:
        return 0.0
    w = prices[-period:]
    mu, sigma = w.mean(), w.std()
    if sigma < 1e-10:
        return 0.0
    return float(np.clip((prices[-1] - mu) / sigma, -3.0, 3.0))


def _atr_norm(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> float:
    if len(close) < period + 1:
        return 0.0
    trs = []
    for i in range(-period, 0):
        tr = max(
            float(high[i]) - float(low[i]),
            abs(float(high[i]) - float(close[i - 1])),
            abs(float(low[i]) - float(close[i - 1])),
        )
        trs.append(tr)
    ref = float(close[-1])
    return float(np.clip(float(np.mean(trs)) / max(ref, 1e-10), 0.0, 1.0))


def _vol_ratio(volume: np.ndarray, period: int = 20) -> float:
    if len(volume) < period + 1:
        return 0.0
    mean_v = volume[-(period + 1):-1].mean()
    if mean_v < 1e-10:
        return 0.0
    ratio = float(volume[-1]) / mean_v
    return float(np.clip(np.log1p(ratio) - np.log(2.0), -2.0, 2.0))


def _build_observation(
    close: np.ndarray,
    high: np.ndarray,
    low: np.ndarray,
    volume: np.ndarray,
    position_ratio: float,
    cash_ratio: float,
    portfolio_growth: float,
) -> np.ndarray:
    """Build a single-asset observation matching TradingEnv's feature layout."""
    features: list[float] = []
    # 5 returns
    features.extend(_returns(close).tolist())
    # RSI
    features.append(_rsi_norm(close))
    # MACD
    features.append(_macd_hist(close))
    # BB z-score
    features.append(_bb_z(close))
    # ATR
    features.append(_atr_norm(high, low, close))
    # Volume ratio
    features.append(_vol_ratio(volume))
    # Position ratio
    features.append(float(np.clip(position_ratio, 0.0, 1.0)))
    # Global: cash_ratio, log_portfolio_growth
    features.append(float(np.clip(cash_ratio, 0.0, 1.0)))
    features.append(float(np.clip(portfolio_growth, -5.0, 5.0)))
    return np.array(features, dtype=np.float32)


# ---------------------------------------------------------------------------
# Strategy class
# ---------------------------------------------------------------------------

class RLStrategy:
    """RL-based trading strategy wrapping a stable-baselines3 model.

    Compatible with STRATEGY_REGISTRY interface:
        signal, reason, new_state = RLStrategy.calculate_signal(ohlcv, **params)

    The loaded model is cached inside *prev_state* to avoid repeated disk I/O.
    """

    name = "rl_ppo"

    @staticmethod
    def get_default_params() -> Dict[str, Any]:
        return {
            "model_path": "C:/ai-data/trader/models/ppo_trader.zip",
            "algo": "ppo",
            "window_size": 60,
            "use_gpu": False,
            "buy_threshold": 0.55,   # weight above this → BUY
            "sell_threshold": 0.30,  # weight below this → SELL
            "initial_cash": 10_000.0,
        }

    @staticmethod
    def calculate_signal(
        ohlcv: Sequence[OHLCV],
        *,
        model_path: str = "C:/ai-data/trader/models/ppo_trader.zip",
        algo: str = "ppo",
        window_size: int = 60,
        use_gpu: bool = False,
        buy_threshold: float = 0.55,
        sell_threshold: float = 0.30,
        initial_cash: float = 10_000.0,
        prev_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, str, Dict[str, Any]]:
        """Generate trading signal from trained RL model.

        Returns
        -------
        (target_position, reason, new_state)
            target_position: 1=long, 0=cash, -1=no new signal
        """
        if not ohlcv:
            return -1, "no_data", prev_state or {}

        prev = prev_state or {}

        # --- Load or reuse cached model ---
        cached_model = prev.get("_model")
        cached_path = prev.get("_model_path")
        if cached_model is None or cached_path != model_path:
            mp = Path(model_path)
            if not mp.exists():
                log.warning("RL model not found at %s — returning no_signal", mp)
                return -1, "model_not_found", {**prev, "_model": None, "_model_path": model_path}
            PPO, SAC = _try_import_sb3()
            algo_cls = {"ppo": PPO, "sac": SAC}.get(algo.lower(), PPO)
            device = "cuda" if use_gpu else "cpu"
            try:
                cached_model = algo_cls.load(str(mp), device=device)
                log.info("Loaded RL model from %s (device=%s)", mp, device)
            except Exception as exc:  # noqa: BLE001
                log.error("Failed to load RL model: %s", exc)
                return -1, f"model_load_error:{exc}", {**prev, "_model": None}

        # --- Build price buffers ---
        closes = np.array([float(c[4]) for c in ohlcv], dtype=np.float64)
        highs = np.array([float(c[2]) for c in ohlcv], dtype=np.float64)
        lows = np.array([float(c[3]) for c in ohlcv], dtype=np.float64)
        volumes = np.array([float(c[5]) for c in ohlcv], dtype=np.float64)

        # Use last window_size bars
        buf = window_size + 25  # extra for indicator warmup
        closes = closes[-buf:]
        highs = highs[-buf:]
        lows = lows[-buf:]
        volumes = volumes[-buf:]

        if len(closes) < window_size:
            return -1, f"insufficient_data({len(closes)}<{window_size})", {
                **prev,
                "_model": cached_model,
                "_model_path": model_path,
            }

        # --- Portfolio state from prev_state ---
        portfolio_value = float(prev.get("portfolio_value", initial_cash))
        prev_position = int(prev.get("prev_position", 0))
        position_ratio = float(prev.get("position_ratio", 0.0))
        cash_ratio = 1.0 - position_ratio
        log_growth = float(np.log(portfolio_value / max(initial_cash, 1e-10) + 1e-10))

        obs = _build_observation(closes, highs, lows, volumes, position_ratio, cash_ratio, log_growth)

        # --- Predict ---
        try:
            action, _ = cached_model.predict(obs, deterministic=True)
        except Exception as exc:  # noqa: BLE001
            log.error("RL model prediction failed: %s", exc)
            return -1, f"predict_error:{exc}", {**prev, "_model": cached_model}

        # action is allocation weight for the single asset
        weight = float(np.clip(action if np.isscalar(action) else action[0], 0.0, 1.0))

        # Convert weight to discrete signal
        if weight >= buy_threshold and prev_position != 1:
            target = 1
            reason = f"rl_buy(w={weight:.3f})"
        elif weight <= sell_threshold and prev_position != 0:
            target = 0
            reason = f"rl_sell(w={weight:.3f})"
        else:
            target = -1
            reason = f"rl_hold(w={weight:.3f})"

        new_state: Dict[str, Any] = {
            **prev,
            "_model": cached_model,
            "_model_path": model_path,
            "prev_position": target if target != -1 else prev_position,
            "position_ratio": weight if target == 1 else (0.0 if target == 0 else position_ratio),
            "portfolio_value": portfolio_value,
            "last_weight": weight,
        }
        return target, reason, new_state
