"""Comprehensive trading strategy evaluation metrics."""
from __future__ import annotations

import numpy as np
import pandas as pd
from dataclasses import dataclass, asdict
from typing import Optional, Dict, Any


@dataclass(frozen=True)
class EvaluationResult:
    """Immutable evaluation result."""
    total_return_pct: float
    annualized_return_pct: float
    max_drawdown_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    calmar_ratio: float
    win_rate: float
    profit_factor: float
    avg_win: float
    avg_loss: float
    max_consecutive_wins: int
    max_consecutive_losses: int
    total_trades: int
    avg_trade_duration_days: float
    exposure_pct: float          # % of time in market
    buy_hold_return_pct: float
    excess_return_pct: float     # strategy - buy&hold

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def calculate_metrics(
    equity_curve: pd.Series,
    trades: pd.DataFrame,
    benchmark_prices: pd.Series,
    initial_capital: float,
    risk_free_rate: float = 0.0,
    periods_per_year: int = 365,
) -> EvaluationResult:
    """Calculate comprehensive trading metrics.

    Parameters
    ----------
    equity_curve:
        Portfolio value at each time step (indexed by time).
    trades:
        DataFrame with at least a 'pnl' column. Optional columns:
        'entry_time', 'exit_time', 'position' (non-zero when in market).
    benchmark_prices:
        Buy-and-hold benchmark price series (same length as equity_curve).
    initial_capital:
        Starting portfolio value.
    risk_free_rate:
        Annual risk-free rate (e.g. 0.02 for 2%).
    periods_per_year:
        Number of periods per year (365 for daily crypto, 252 for equity).
    """
    if equity_curve.empty or initial_capital <= 0:
        return _zero_result()

    returns = equity_curve.pct_change().dropna()

    # ------------------------------------------------------------------
    # Total & annualized return
    # ------------------------------------------------------------------
    total_return = (equity_curve.iloc[-1] / initial_capital - 1) * 100
    n_periods = len(equity_curve)
    ann_factor = periods_per_year / max(n_periods - 1, 1)
    ann_return = ((1 + total_return / 100) ** ann_factor - 1) * 100

    # ------------------------------------------------------------------
    # Max drawdown
    # ------------------------------------------------------------------
    peak = equity_curve.cummax()
    drawdown = (equity_curve - peak) / peak * 100
    max_dd = float(drawdown.min())

    # ------------------------------------------------------------------
    # Sharpe ratio
    # ------------------------------------------------------------------
    daily_rf = risk_free_rate / periods_per_year
    excess = returns - daily_rf
    sharpe = (
        float(excess.mean() / excess.std() * np.sqrt(periods_per_year))
        if excess.std() > 0
        else 0.0
    )

    # ------------------------------------------------------------------
    # Sortino ratio (downside deviation only)
    # ------------------------------------------------------------------
    downside = returns[returns < daily_rf]
    downside_std = float(downside.std()) if len(downside) > 0 else 0.0
    sortino = (
        float(returns.mean() / downside_std * np.sqrt(periods_per_year))
        if downside_std > 0
        else 0.0
    )

    # ------------------------------------------------------------------
    # Calmar ratio
    # ------------------------------------------------------------------
    calmar = ann_return / abs(max_dd) if max_dd != 0 else 0.0

    # ------------------------------------------------------------------
    # Trade-based metrics
    # ------------------------------------------------------------------
    if trades is not None and len(trades) > 0 and "pnl" in trades.columns:
        wins = trades[trades["pnl"] > 0]
        losses = trades[trades["pnl"] <= 0]

        win_rate = len(wins) / len(trades) * 100
        avg_win = float(wins["pnl"].mean()) if len(wins) > 0 else 0.0
        avg_loss = float(abs(losses["pnl"].mean())) if len(losses) > 0 else 0.0

        gross_profit = float(wins["pnl"].sum()) if len(wins) > 0 else 0.0
        gross_loss = float(abs(losses["pnl"].sum())) if len(losses) > 0 else 0.0
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")

        pnl_signs = (trades["pnl"] > 0).astype(int)
        max_consec_wins = _max_consecutive(pnl_signs, 1)
        max_consec_losses = _max_consecutive(pnl_signs, 0)
        total_trades = len(trades)

        if "entry_time" in trades.columns and "exit_time" in trades.columns:
            durations = (
                pd.to_datetime(trades["exit_time"])
                - pd.to_datetime(trades["entry_time"])
            ).dt.days
            avg_duration = float(durations.mean())
        else:
            avg_duration = 0.0
    else:
        win_rate = avg_win = avg_loss = profit_factor = 0.0
        max_consec_wins = max_consec_losses = total_trades = 0
        avg_duration = 0.0

    # ------------------------------------------------------------------
    # Market exposure
    # ------------------------------------------------------------------
    if trades is not None and len(trades) > 0 and "entry_time" in trades.columns and "exit_time" in trades.columns:
        exposure = _calc_exposure(trades, equity_curve)
    elif trades is not None and len(trades) > 0 and "position" in trades.columns:
        exposure = float((trades["position"] != 0).mean() * 100)
    else:
        exposure = 50.0  # default placeholder

    # ------------------------------------------------------------------
    # Buy-and-hold benchmark
    # ------------------------------------------------------------------
    bh_return = (
        (benchmark_prices.iloc[-1] / benchmark_prices.iloc[0] - 1) * 100
        if len(benchmark_prices) > 1 and benchmark_prices.iloc[0] != 0
        else 0.0
    )

    return EvaluationResult(
        total_return_pct=round(total_return, 4),
        annualized_return_pct=round(ann_return, 4),
        max_drawdown_pct=round(max_dd, 4),
        sharpe_ratio=round(sharpe, 4),
        sortino_ratio=round(sortino, 4),
        calmar_ratio=round(calmar, 4),
        win_rate=round(win_rate, 2),
        profit_factor=round(profit_factor, 4),
        avg_win=round(avg_win, 4),
        avg_loss=round(avg_loss, 4),
        max_consecutive_wins=max_consec_wins,
        max_consecutive_losses=max_consec_losses,
        total_trades=total_trades,
        avg_trade_duration_days=round(avg_duration, 1),
        exposure_pct=round(exposure, 2),
        buy_hold_return_pct=round(bh_return, 4),
        excess_return_pct=round(total_return - bh_return, 4),
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _max_consecutive(series: pd.Series, value: int) -> int:
    """Count the longest run of `value` in a binary integer Series."""
    if series.empty:
        return 0
    groups = (series != value).cumsum()
    filtered = series[series == value]
    if filtered.empty:
        return 0
    counts = filtered.groupby(groups[series == value]).count()
    return int(counts.max()) if len(counts) > 0 else 0


def _calc_exposure(trades: pd.DataFrame, equity_curve: pd.Series) -> float:
    """Estimate % of time in market from trade entry/exit timestamps."""
    if equity_curve.index.empty:
        return 0.0
    total_seconds = (equity_curve.index[-1] - equity_curve.index[0]).total_seconds()
    if total_seconds <= 0:
        return 0.0
    in_market = 0.0
    for _, row in trades.iterrows():
        try:
            entry = pd.to_datetime(row["entry_time"])
            exit_ = pd.to_datetime(row["exit_time"])
            in_market += max(0, (exit_ - entry).total_seconds())
        except Exception:
            pass
    return round(min(in_market / total_seconds * 100, 100.0), 2)


def _zero_result() -> EvaluationResult:
    return EvaluationResult(
        total_return_pct=0.0,
        annualized_return_pct=0.0,
        max_drawdown_pct=0.0,
        sharpe_ratio=0.0,
        sortino_ratio=0.0,
        calmar_ratio=0.0,
        win_rate=0.0,
        profit_factor=0.0,
        avg_win=0.0,
        avg_loss=0.0,
        max_consecutive_wins=0,
        max_consecutive_losses=0,
        total_trades=0,
        avg_trade_duration_days=0.0,
        exposure_pct=0.0,
        buy_hold_return_pct=0.0,
        excess_return_pct=0.0,
    )
