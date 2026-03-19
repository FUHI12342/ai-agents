"""Train RL trading agents using PPO or SAC.

Usage
-----
From repo root:
    python -m trader.rl.train_agent --algo ppo --timesteps 50000
    python -m trader.rl.train_agent --algo sac --timesteps 100000 --gpu

Outputs
-------
Model saved to  : C:/ai-data/trader/models/<algo>_trader.zip
TensorBoard logs: C:/ai-data/trader/logs/
"""
from __future__ import annotations

import argparse
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from stable_baselines3 import PPO, SAC
from stable_baselines3.common.callbacks import (
    CheckpointCallback,
    EvalCallback,
    StopTrainingOnNoModelImprovement,
)
from stable_baselines3.common.env_checker import check_env
from stable_baselines3.common.monitor import Monitor
from stable_baselines3.common.vec_env import DummyVecEnv, VecNormalize

from .trading_env import TradingEnv

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

DATA_DIR = Path("C:/ai-data/trader/data")
MODEL_DIR = Path("C:/ai-data/trader/models")
LOG_DIR = Path("C:/ai-data/trader/logs")

# ---------------------------------------------------------------------------
# Configuration dataclass (frozen = immutable)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TrainConfig:
    algo: str = "ppo"
    total_timesteps: int = 50_000
    window_size: int = 60
    initial_cash: float = 10_000.0
    fee_rate: float = 0.001
    reward_type: str = "sharpe"
    use_gpu: bool = False
    n_envs: int = 1
    learning_rate: float = 3e-4
    eval_freq: int = 5_000
    save_freq: int = 10_000
    seed: int = 42
    train_ratio: float = 0.8
    verbose: int = 1


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def load_price_data(symbols: list[str], timeframe: str = "1d") -> dict[str, pd.DataFrame]:
    """Load OHLCV CSVs from DATA_DIR.

    Tries parquet first, then Binance-style CSV (CryptoDataDownload format),
    then simple timestamp/OHLCV CSV.  Returns a dict keyed by symbol.
    """
    frames: dict[str, pd.DataFrame] = {}
    for sym in symbols:
        sym_lower = sym.lower()
        # 1. Parquet
        parquet_path = DATA_DIR / f"{sym_lower}_{timeframe}.parquet"
        if parquet_path.exists():
            df = pd.read_parquet(parquet_path)
            df.columns = [c.lower() for c in df.columns]
            frames[sym] = df[["open", "high", "low", "close", "volume"]].copy()
            log.info("Loaded %s from parquet (%d rows)", sym, len(df))
            continue

        # 2. Binance-style CSV (CryptoDataDownload)
        binance_path = DATA_DIR / f"Binance_{sym}_{timeframe}.csv"
        if binance_path.exists():
            # CryptoDataDownload has a header row then a comment row
            df = pd.read_csv(binance_path, skiprows=1)
            df.columns = [c.lower().strip() for c in df.columns]
            # Rename CDD-specific columns
            rename_map = {}
            for col in df.columns:
                if "volume" in col and sym.replace("USDT", "").lower() in col.lower():
                    rename_map[col] = "volume"
                    break
            if rename_map:
                df = df.rename(columns=rename_map)
            needed = {"open", "high", "low", "close", "volume"}
            available = set(df.columns)
            if needed.issubset(available):
                frames[sym] = df[list(needed)].copy()
                log.info("Loaded %s from Binance CSV (%d rows)", sym, len(df))
                continue

        # 3. Simple timestamp/OHLCV CSV
        simple_path = DATA_DIR / f"{sym}.csv"
        if simple_path.exists():
            df = pd.read_csv(simple_path)
            df.columns = [c.lower().strip() for c in df.columns]
            needed = {"open", "high", "low", "close", "volume"}
            if needed.issubset(set(df.columns)):
                frames[sym] = df[list(needed)].copy()
                log.info("Loaded %s from simple CSV (%d rows)", sym, len(df))
                continue

        log.warning("No data file found for %s — skipping", sym)

    return frames


def build_price_matrix(
    frames: dict[str, pd.DataFrame],
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, list[str]]:
    """Align multiple symbol DataFrames by length and extract OHLCV arrays.

    Returns (close, high, low, volume, symbols) where arrays are (T, n_assets).
    Alignment: use the minimum length across all symbols.
    """
    symbols = list(frames.keys())
    min_len = min(len(df) for df in frames.values())

    close_cols, high_cols, low_cols, vol_cols = [], [], [], []
    for sym in symbols:
        df = frames[sym].tail(min_len).reset_index(drop=True)
        # Fill forward any NaNs
        df = df.ffill().bfill()
        close_cols.append(df["close"].values.astype(np.float64))
        high_cols.append(df["high"].values.astype(np.float64))
        low_cols.append(df["low"].values.astype(np.float64))
        vol_cols.append(df["volume"].values.astype(np.float64))

    close = np.stack(close_cols, axis=1)
    high = np.stack(high_cols, axis=1)
    low = np.stack(low_cols, axis=1)
    volume = np.stack(vol_cols, axis=1)
    return close, high, low, volume, symbols


# ---------------------------------------------------------------------------
# Environment factory
# ---------------------------------------------------------------------------

def make_env(
    close: np.ndarray,
    high: np.ndarray,
    low: np.ndarray,
    volume: np.ndarray,
    cfg: TrainConfig,
    seed: int = 0,
):
    """Return a factory closure for DummyVecEnv."""
    def _init():
        env = TradingEnv(
            price_data=close,
            high_data=high,
            low_data=low,
            volume_data=volume,
            window_size=cfg.window_size,
            initial_cash=cfg.initial_cash,
            fee_rate=cfg.fee_rate,
            reward_type=cfg.reward_type,
        )
        env = Monitor(env)
        env.reset(seed=seed)
        return env
    return _init


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------

def train(cfg: TrainConfig, symbols: Optional[list[str]] = None) -> Path:
    """Train a PPO or SAC agent and save the model.

    Parameters
    ----------
    cfg:
        Frozen training configuration.
    symbols:
        List of trading symbols to load.  Defaults to ["BTCUSDT", "ETHUSDT"].

    Returns
    -------
    Path to the saved model zip file.
    """
    if symbols is None:
        symbols = ["BTCUSDT", "ETHUSDT"]

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    # --- Load data ---
    frames = load_price_data(symbols)
    if not frames:
        raise FileNotFoundError(
            f"No data loaded for symbols {symbols}. "
            f"Check that CSV/parquet files exist in {DATA_DIR}"
        )
    # Use only symbols for which data was found
    found_symbols = list(frames.keys())

    close, high, low, volume, found_symbols = build_price_matrix(frames)
    log.info(
        "Price matrix: %d timesteps × %d assets — %s",
        close.shape[0], close.shape[1], found_symbols,
    )

    # --- Train / eval split ---
    n = close.shape[0]
    split = int(n * cfg.train_ratio)
    train_close, eval_close = close[:split], close[split:]
    train_high, eval_high = high[:split], high[split:]
    train_low, eval_low = low[:split], low[split:]
    train_vol, eval_vol = volume[:split], volume[split:]

    min_required = cfg.window_size + 10
    if train_close.shape[0] < min_required or eval_close.shape[0] < min_required:
        raise ValueError(
            f"Insufficient data: need at least {min_required} rows per split, "
            f"got train={train_close.shape[0]}, eval={eval_close.shape[0]}"
        )

    # --- Build vectorised envs ---
    train_env = DummyVecEnv([make_env(train_close, train_high, train_low, train_vol, cfg, seed=cfg.seed)])
    train_env = VecNormalize(train_env, norm_obs=True, norm_reward=True, clip_obs=10.0)

    eval_env = DummyVecEnv([make_env(eval_close, eval_high, eval_low, eval_vol, cfg, seed=cfg.seed + 1)])
    eval_env = VecNormalize(eval_env, norm_obs=True, norm_reward=False, clip_obs=10.0, training=False)

    # --- Validate env before training ---
    raw_env = make_env(train_close, train_high, train_low, train_vol, cfg)()
    check_env(raw_env, warn=True)
    raw_env.close()

    # --- Device ---
    device = "cuda" if cfg.use_gpu else "cpu"
    log.info("Training %s on device=%s for %d timesteps", cfg.algo.upper(), device, cfg.total_timesteps)

    # --- Model ---
    algo_cls = {"ppo": PPO, "sac": SAC}.get(cfg.algo.lower())
    if algo_cls is None:
        raise ValueError(f"Unsupported algo '{cfg.algo}'. Use 'ppo' or 'sac'.")

    # Check if tensorboard is available
    try:
        import tensorboard  # noqa: F401
        tb_log: str | None = str(LOG_DIR / "tb")
    except ImportError:
        log.warning("tensorboard not installed — skipping TensorBoard logging")
        tb_log = None

    model_kwargs: dict = {
        "policy": "MlpPolicy",
        "env": train_env,
        "learning_rate": cfg.learning_rate,
        "verbose": cfg.verbose,
        "seed": cfg.seed,
        "device": device,
        "tensorboard_log": tb_log,
    }
    if cfg.algo.lower() == "ppo":
        model_kwargs.update({"n_steps": 2048, "batch_size": 64, "n_epochs": 10})
    elif cfg.algo.lower() == "sac":
        model_kwargs.update({"buffer_size": 100_000, "batch_size": 256})

    model = algo_cls(**model_kwargs)

    # --- Callbacks ---
    model_name = f"{cfg.algo}_trader"
    checkpoint_cb = CheckpointCallback(
        save_freq=cfg.save_freq,
        save_path=str(MODEL_DIR / "checkpoints"),
        name_prefix=model_name,
        verbose=1,
    )
    stop_cb = StopTrainingOnNoModelImprovement(
        max_no_improvement_evals=10,
        min_evals=5,
        verbose=1,
    )
    eval_cb = EvalCallback(
        eval_env,
        best_model_save_path=str(MODEL_DIR),
        log_path=str(LOG_DIR / "eval"),
        eval_freq=cfg.eval_freq,
        n_eval_episodes=3,
        callback_after_eval=stop_cb,
        verbose=1,
    )

    # --- Train ---
    model.learn(
        total_timesteps=cfg.total_timesteps,
        callback=[checkpoint_cb, eval_cb],
        tb_log_name=model_name,
        reset_num_timesteps=True,
    )

    # --- Save final model ---
    model_path = MODEL_DIR / f"{model_name}.zip"
    model.save(str(model_path))

    # Save VecNormalize stats alongside the model
    vecnorm_path = MODEL_DIR / f"{model_name}_vecnorm.pkl"
    train_env.save(str(vecnorm_path))

    log.info("Model saved to %s", model_path)
    log.info("VecNormalize stats saved to %s", vecnorm_path)

    train_env.close()
    eval_env.close()

    return model_path


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Train RL trading agent")
    p.add_argument("--algo", default="ppo", choices=["ppo", "sac"])
    p.add_argument("--timesteps", type=int, default=50_000)
    p.add_argument("--window", type=int, default=60)
    p.add_argument("--reward", default="sharpe", choices=["sharpe", "sortino", "returns"])
    p.add_argument("--fee", type=float, default=0.001)
    p.add_argument("--gpu", action="store_true")
    p.add_argument("--symbols", nargs="+", default=["BTCUSDT", "ETHUSDT"])
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--lr", type=float, default=3e-4)
    return p.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    config = TrainConfig(
        algo=args.algo,
        total_timesteps=args.timesteps,
        window_size=args.window,
        reward_type=args.reward,
        fee_rate=args.fee,
        use_gpu=args.gpu,
        learning_rate=args.lr,
        seed=args.seed,
    )
    saved_path = train(config, symbols=args.symbols)
    print(f"\nTraining complete. Model: {saved_path}")
