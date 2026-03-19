"""Evaluate a trained RL agent vs rule-based trading strategies.

Walk-forward style evaluation on held-out test data.

Usage
-----
    python -m trader.rl.evaluate_agent --model C:/ai-data/trader/models/ppo_trader.zip
    python -m trader.rl.evaluate_agent --model ppo_trader.zip --episodes 5
"""
from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

import numpy as np
import pandas as pd

from stable_baselines3 import PPO, SAC
from stable_baselines3.common.vec_env import DummyVecEnv, VecNormalize

from .trading_env import TradingEnv
from .train_agent import DATA_DIR, MODEL_DIR, build_price_matrix, load_price_data

log = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)

# ---------------------------------------------------------------------------
# Frozen result types
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class EpisodeMetrics:
    """Evaluation metrics for one strategy episode."""
    strategy: str
    total_return_pct: float
    annualised_return_pct: float
    sharpe: float
    sortino: float
    max_drawdown_pct: float
    win_rate_pct: float
    n_trades: int
    final_value: float


@dataclass(frozen=True)
class EvalReport:
    """Full evaluation report."""
    metrics: tuple[EpisodeMetrics, ...]
    n_episodes: int
    test_length_days: int

    def to_dataframe(self) -> pd.DataFrame:
        records = [
            {
                "Strategy": m.strategy,
                "Return %": round(m.total_return_pct, 2),
                "Ann. Return %": round(m.annualised_return_pct, 2),
                "Sharpe": round(m.sharpe, 3),
                "Sortino": round(m.sortino, 3),
                "Max DD %": round(m.max_drawdown_pct, 2),
                "Win Rate %": round(m.win_rate_pct, 1),
                "# Trades": m.n_trades,
                "Final Value": round(m.final_value, 2),
            }
            for m in self.metrics
        ]
        return pd.DataFrame(records).set_index("Strategy")


# ---------------------------------------------------------------------------
# Metric calculation helpers (pure functions)
# ---------------------------------------------------------------------------

def _compute_sharpe(returns: Sequence[float], annual_factor: float = 252.0) -> float:
    arr = np.array(returns, dtype=np.float64)
    if len(arr) < 2:
        return 0.0
    mean_r = arr.mean()
    std_r = arr.std()
    if std_r < 1e-10:
        return 0.0
    return float(mean_r / std_r * np.sqrt(annual_factor))


def _compute_sortino(returns: Sequence[float], annual_factor: float = 252.0) -> float:
    arr = np.array(returns, dtype=np.float64)
    if len(arr) < 2:
        return 0.0
    mean_r = arr.mean()
    downside = arr[arr < 0.0]
    if len(downside) == 0:
        return float(mean_r * annual_factor * 100)
    downside_std = float(np.sqrt(np.mean(downside ** 2)))
    if downside_std < 1e-10:
        return 0.0
    return float(mean_r / downside_std * np.sqrt(annual_factor))


def _compute_max_drawdown(equity_curve: Sequence[float]) -> float:
    """Maximum peak-to-trough drawdown as a positive percentage."""
    arr = np.array(equity_curve, dtype=np.float64)
    if len(arr) < 2:
        return 0.0
    running_max = np.maximum.accumulate(arr)
    drawdowns = (arr - running_max) / np.maximum(running_max, 1e-10)
    return float(-drawdowns.min() * 100.0)


def _compute_win_rate(returns: Sequence[float]) -> float:
    """Fraction of positive-return steps as a percentage."""
    arr = np.array(returns, dtype=np.float64)
    if len(arr) == 0:
        return 0.0
    return float((arr > 0).mean() * 100.0)


def _annualise_return(total_return_frac: float, n_days: int, trading_days: float = 252.0) -> float:
    if n_days <= 0:
        return 0.0
    years = n_days / trading_days
    return float(((1.0 + total_return_frac) ** (1.0 / max(years, 1e-6)) - 1.0) * 100.0)


# ---------------------------------------------------------------------------
# RL agent evaluation
# ---------------------------------------------------------------------------

def _eval_rl_agent(
    model_path: Path,
    close: np.ndarray,
    high: np.ndarray,
    low: np.ndarray,
    volume: np.ndarray,
    window_size: int = 60,
    initial_cash: float = 10_000.0,
    fee_rate: float = 0.001,
    n_episodes: int = 1,
    algo: str = "ppo",
) -> EpisodeMetrics:
    """Run the RL model on test data and collect episode metrics."""
    algo_cls = {"ppo": PPO, "sac": SAC}.get(algo.lower(), PPO)
    model = algo_cls.load(str(model_path), device="cpu")

    # Try loading VecNormalize stats
    vecnorm_path = model_path.parent / (model_path.stem + "_vecnorm.pkl")

    all_returns: list[float] = []
    all_equity: list[float] = []
    total_trades = 0

    for ep in range(n_episodes):
        env = TradingEnv(
            price_data=close,
            high_data=high,
            low_data=low,
            volume_data=volume,
            window_size=window_size,
            initial_cash=initial_cash,
            fee_rate=fee_rate,
            reward_type="sharpe",
        )
        if vecnorm_path.exists():
            vec_env = DummyVecEnv([lambda: env])
            vec_env = VecNormalize.load(str(vecnorm_path), vec_env)
            vec_env.training = False
            obs, _ = env.reset(seed=ep)
            equity = [initial_cash]
            done = False
            episode_returns: list[float] = []
            while not done:
                obs_vec = vec_env.normalize_obs(obs.reshape(1, -1))
                action, _ = model.predict(obs_vec, deterministic=True)
                obs, _, terminated, truncated, info = env.step(action[0])
                episode_returns.append(info["daily_return"])
                equity.append(info["portfolio_value"])
                done = terminated or truncated
            vec_env.close()
        else:
            obs, _ = env.reset(seed=ep)
            equity = [initial_cash]
            done = False
            episode_returns = []
            while not done:
                action, _ = model.predict(obs, deterministic=True)
                obs, _, terminated, truncated, info = env.step(action)
                episode_returns.append(info["daily_return"])
                equity.append(info["portfolio_value"])
                done = terminated or truncated

        all_returns.extend(episode_returns)
        all_equity.extend(equity)
        total_trades += info.get("trade_count", 0)

    final_value = all_equity[-1] if all_equity else initial_cash
    total_ret_frac = final_value / initial_cash - 1.0
    n_days = len(all_returns)

    return EpisodeMetrics(
        strategy=f"rl_{algo}",
        total_return_pct=total_ret_frac * 100.0,
        annualised_return_pct=_annualise_return(total_ret_frac, n_days),
        sharpe=_compute_sharpe(all_returns),
        sortino=_compute_sortino(all_returns),
        max_drawdown_pct=_compute_max_drawdown(all_equity),
        win_rate_pct=_compute_win_rate(all_returns),
        n_trades=total_trades,
        final_value=final_value,
    )


# ---------------------------------------------------------------------------
# Rule-based baselines
# ---------------------------------------------------------------------------

def _eval_buy_and_hold(
    close: np.ndarray,
    initial_cash: float = 10_000.0,
) -> EpisodeMetrics:
    """Equally weighted buy-and-hold across all assets."""
    n_assets = close.shape[1] if close.ndim > 1 else 1
    prices_start = close[0] if close.ndim > 1 else np.array([close[0]])
    prices_end = close[-1] if close.ndim > 1 else np.array([close[-1]])

    alloc = initial_cash / n_assets
    holdings = alloc / np.maximum(prices_start, 1e-10)
    equity_end = float(np.sum(holdings * prices_end))
    total_ret_frac = equity_end / initial_cash - 1.0

    # Daily returns for each asset, then portfolio
    returns_list: list[float] = []
    equity_curve = [initial_cash]
    portfolio_value = initial_cash
    holdings_copy = holdings.copy()
    for t in range(1, len(close)):
        p_prev = close[t - 1] if close.ndim > 1 else np.array([close[t - 1]])
        p_curr = close[t] if close.ndim > 1 else np.array([close[t]])
        pv = float(np.sum(holdings_copy * p_curr))
        daily_ret = pv / portfolio_value - 1.0
        returns_list.append(daily_ret)
        equity_curve.append(pv)
        portfolio_value = pv

    n_days = len(returns_list)
    return EpisodeMetrics(
        strategy="buy_and_hold",
        total_return_pct=total_ret_frac * 100.0,
        annualised_return_pct=_annualise_return(total_ret_frac, n_days),
        sharpe=_compute_sharpe(returns_list),
        sortino=_compute_sortino(returns_list),
        max_drawdown_pct=_compute_max_drawdown(equity_curve),
        win_rate_pct=_compute_win_rate(returns_list),
        n_trades=1,
        final_value=equity_end,
    )


def _eval_ma_cross(
    close: np.ndarray,
    initial_cash: float = 10_000.0,
    fast: int = 10,
    slow: int = 30,
    fee_rate: float = 0.001,
) -> EpisodeMetrics:
    """Simple MA-cross strategy on the first asset."""
    prices = close[:, 0] if close.ndim > 1 else close
    cash = initial_cash
    holding = 0.0
    returns_list: list[float] = []
    equity_curve = [initial_cash]
    trade_count = 0

    for t in range(slow, len(prices)):
        ma_fast = prices[t - fast: t].mean()
        ma_slow = prices[t - slow: t].mean()
        price = prices[t]
        portfolio_value = cash + holding * price
        prev_value = equity_curve[-1]

        if ma_fast > ma_slow and holding == 0.0:
            # Buy
            buy_val = cash * (1.0 - fee_rate)
            holding = buy_val / price
            cash = 0.0
            trade_count += 1
        elif ma_fast < ma_slow and holding > 0.0:
            # Sell
            sell_val = holding * price * (1.0 - fee_rate)
            cash = sell_val
            holding = 0.0
            trade_count += 1

        portfolio_value = cash + holding * price
        daily_ret = portfolio_value / max(prev_value, 1e-10) - 1.0
        returns_list.append(daily_ret)
        equity_curve.append(portfolio_value)

    final_value = equity_curve[-1]
    total_ret_frac = final_value / initial_cash - 1.0
    n_days = len(returns_list)

    return EpisodeMetrics(
        strategy="ma_cross",
        total_return_pct=total_ret_frac * 100.0,
        annualised_return_pct=_annualise_return(total_ret_frac, n_days),
        sharpe=_compute_sharpe(returns_list),
        sortino=_compute_sortino(returns_list),
        max_drawdown_pct=_compute_max_drawdown(equity_curve),
        win_rate_pct=_compute_win_rate(returns_list),
        n_trades=trade_count,
        final_value=final_value,
    )


def _eval_macd_rsi(
    close: np.ndarray,
    initial_cash: float = 10_000.0,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
    rsi_period: int = 14,
    fee_rate: float = 0.001,
) -> EpisodeMetrics:
    """MACD + RSI strategy on the first asset."""
    prices = close[:, 0] if close.ndim > 1 else close
    cash = initial_cash
    holding = 0.0
    returns_list: list[float] = []
    equity_curve = [initial_cash]
    trade_count = 0
    k_fast = 2.0 / (fast + 1)
    k_slow = 2.0 / (slow + 1)
    k_sig = 2.0 / (signal + 1)

    ema_f = float(prices[0])
    ema_s = float(prices[0])
    macd_hist = 0.0
    sig_ema = 0.0
    avg_gain = 0.0
    avg_loss = 0.0

    warm_up = max(slow + signal, rsi_period + 1)

    for t in range(1, len(prices)):
        p = float(prices[t])
        ema_f = p * k_fast + ema_f * (1.0 - k_fast)
        ema_s = p * k_slow + ema_s * (1.0 - k_slow)
        macd_line = ema_f - ema_s
        sig_ema = macd_line * k_sig + sig_ema * (1.0 - k_sig)
        prev_hist = macd_hist
        macd_hist = macd_line - sig_ema

        delta = p - float(prices[t - 1])
        gain = max(delta, 0.0)
        loss = max(-delta, 0.0)
        if t <= rsi_period:
            avg_gain = (avg_gain * (t - 1) + gain) / t
            avg_loss = (avg_loss * (t - 1) + loss) / t
        else:
            avg_gain = (avg_gain * (rsi_period - 1) + gain) / rsi_period
            avg_loss = (avg_loss * (rsi_period - 1) + loss) / rsi_period

        rsi = 100.0 - 100.0 / (1.0 + avg_gain / max(avg_loss, 1e-10))
        portfolio_value = cash + holding * p
        prev_value = equity_curve[-1]

        if t >= warm_up:
            if prev_hist <= 0.0 < macd_hist and rsi < 70.0 and holding == 0.0:
                buy_val = cash * (1.0 - fee_rate)
                holding = buy_val / p
                cash = 0.0
                trade_count += 1
            elif (prev_hist >= 0.0 > macd_hist or rsi > 80.0) and holding > 0.0:
                cash = holding * p * (1.0 - fee_rate)
                holding = 0.0
                trade_count += 1

        portfolio_value = cash + holding * p
        daily_ret = portfolio_value / max(prev_value, 1e-10) - 1.0
        returns_list.append(daily_ret)
        equity_curve.append(portfolio_value)

    final_value = equity_curve[-1]
    total_ret_frac = final_value / initial_cash - 1.0
    n_days = len(returns_list)

    return EpisodeMetrics(
        strategy="macd_rsi",
        total_return_pct=total_ret_frac * 100.0,
        annualised_return_pct=_annualise_return(total_ret_frac, n_days),
        sharpe=_compute_sharpe(returns_list),
        sortino=_compute_sortino(returns_list),
        max_drawdown_pct=_compute_max_drawdown(equity_curve),
        win_rate_pct=_compute_win_rate(returns_list),
        n_trades=trade_count,
        final_value=final_value,
    )


# ---------------------------------------------------------------------------
# Main evaluation runner
# ---------------------------------------------------------------------------

def evaluate(
    model_path: Path,
    symbols: Optional[list[str]] = None,
    initial_cash: float = 10_000.0,
    fee_rate: float = 0.001,
    window_size: int = 60,
    test_ratio: float = 0.2,
    n_episodes: int = 1,
    algo: str = "ppo",
) -> EvalReport:
    """Run full evaluation: RL agent vs rule-based baselines.

    Uses the last *test_ratio* fraction of data as the test split.
    """
    if symbols is None:
        symbols = ["BTCUSDT", "ETHUSDT"]

    frames = load_price_data(symbols)
    if not frames:
        raise FileNotFoundError(f"No data found for {symbols} in {DATA_DIR}")

    close, high, low, volume, found = build_price_matrix(frames)

    # Test split
    n = close.shape[0]
    split = int(n * (1.0 - test_ratio))
    test_close = close[split:]
    test_high = high[split:]
    test_low = low[split:]
    test_vol = volume[split:]
    n_test_days = len(test_close)

    log.info(
        "Evaluating on %d test bars (%d assets): %s",
        n_test_days, close.shape[1], found,
    )

    all_metrics: list[EpisodeMetrics] = []

    # RL agent
    if model_path.exists():
        log.info("Evaluating RL agent: %s", model_path.name)
        rl_metrics = _eval_rl_agent(
            model_path,
            test_close, test_high, test_low, test_vol,
            window_size=window_size,
            initial_cash=initial_cash,
            fee_rate=fee_rate,
            n_episodes=n_episodes,
            algo=algo,
        )
        all_metrics.append(rl_metrics)
    else:
        log.warning("Model not found at %s — skipping RL evaluation", model_path)

    # Baselines
    all_metrics.append(_eval_buy_and_hold(test_close, initial_cash))
    all_metrics.append(_eval_ma_cross(test_close, initial_cash, fee_rate=fee_rate))
    all_metrics.append(_eval_macd_rsi(test_close, initial_cash, fee_rate=fee_rate))

    report = EvalReport(
        metrics=tuple(all_metrics),
        n_episodes=n_episodes,
        test_length_days=n_test_days,
    )
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Evaluate RL trading agent vs baselines")
    p.add_argument("--model", type=Path, default=MODEL_DIR / "ppo_trader.zip")
    p.add_argument("--algo", default="ppo", choices=["ppo", "sac"])
    p.add_argument("--symbols", nargs="+", default=["BTCUSDT", "ETHUSDT"])
    p.add_argument("--episodes", type=int, default=1)
    p.add_argument("--test-ratio", type=float, default=0.2)
    p.add_argument("--cash", type=float, default=10_000.0)
    return p.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    report = evaluate(
        model_path=args.model,
        symbols=args.symbols,
        initial_cash=args.cash,
        n_episodes=args.episodes,
        test_ratio=args.test_ratio,
        algo=args.algo,
    )
    df = report.to_dataframe()
    print("\n" + "=" * 70)
    print(f"Evaluation Report — {report.test_length_days} test days")
    print("=" * 70)
    print(df.to_string())
    print("=" * 70)
