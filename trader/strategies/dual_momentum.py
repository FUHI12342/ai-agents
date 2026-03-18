"""
Dual Momentum 戦略（Antonacci スタイル）

月次リバランス。
- 相対モメンタム: アセットのリターン > ベンチマーク（SPY/BTC）のリターン
- 絶対モメンタム: アセットの 12 ヶ月リターン > リスクフリーレート
- 両方 positive → LONG
- 相対 positive・絶対 negative → CASH
- 相対 negative → 代替アセット or CASH

OHLCV は月次足（または日次足を月次にリサンプルしたもの）を想定。
月次判定は ts_ms のカレンダー月で行う。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..paper_engine import OHLCV

# 月次モメンタム計算に必要な最小ローソク数
LOOKBACK_MONTHS = 12


def _ts_to_ym(ts_ms: int) -> Tuple[int, int]:
    """タイムスタンプ（ミリ秒 UTC）を (year, month) に変換。"""
    dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
    return dt.year, dt.month


def _month_return(price_series: List[float], months_back: int) -> Optional[float]:
    """
    直近終値 vs months_back 本前の終値 からリターンを計算。
    データ不足の場合は None を返す。
    """
    n = len(price_series)
    if n <= months_back:
        return None
    start = price_series[-(months_back + 1)]
    end = price_series[-1]
    if start <= 0:
        return None
    return (end / start) - 1.0


class DualMomentumStrategy:
    """Dual Momentum 戦略クラス（月次リバランス）。"""

    name = "dual_momentum"

    @staticmethod
    def get_default_params() -> Dict[str, Any]:
        return {
            "lookback_months": 12,
            "risk_free_rate": 0.05,   # 年率 5%（月換算は /12）
            "benchmark_monthly_return": 0.0,  # ベンチマーク月次超過リターン
            "rebalance_on_month_change": True,
        }

    @staticmethod
    def calculate_signal(
        ohlcv: Sequence[OHLCV],
        *,
        lookback_months: int = 12,
        risk_free_rate: float = 0.05,
        benchmark_monthly_return: float = 0.0,
        rebalance_on_month_change: bool = True,
        prev_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, str, Dict[str, Any]]:
        """
        Dual Momentum シグナル計算。

        Parameters
        ----------
        ohlcv : Sequence[OHLCV]
            月次足（または日次足の末尾を月次終値として使用）
        lookback_months : int
            モメンタム計算期間（デフォルト 12）
        risk_free_rate : float
            年率リスクフリーレート（デフォルト 5%）
        benchmark_monthly_return : float
            ベンチマーク（SPY/BTC など）の月次超過リターン。
            呼び出し元が外部から注入する想定。
        rebalance_on_month_change : bool
            月が変わったときのみシグナル更新するか

        Returns
        -------
        (target_position, reason, new_state)
            target_position: 1=LONG, 0=CASH, -1=シグナルなし
        """
        if lookback_months < 1:
            raise ValueError("lookback_months must be >= 1")
        if not ohlcv:
            return -1, "no_data", prev_state or {}

        monthly_rfr = risk_free_rate / 12.0

        # 月次終値系列を構築（各月の最後の足を使用）
        month_closes: Dict[Tuple[int, int], float] = {}
        for ts, o, h, l, c, v in ohlcv:
            ym = _ts_to_ym(int(ts))
            month_closes[ym] = float(c)  # 同月は後の足で上書き（月末終値）

        sorted_months = sorted(month_closes.keys())
        monthly_prices = [month_closes[ym] for ym in sorted_months]

        if len(monthly_prices) < lookback_months + 1:
            new_state = {
                "monthly_prices": monthly_prices,
                "last_ym": sorted_months[-1] if sorted_months else None,
            }
            return -1, f"insufficient_data_{len(monthly_prices)}_months", new_state

        # 現在月
        current_ym = sorted_months[-1]
        prev_ym = (prev_state or {}).get("last_ym")

        # 月が変わっていない場合はシグナルを維持（オプション）
        if rebalance_on_month_change and prev_ym == current_ym:
            preserved_target = (prev_state or {}).get("last_target", -1)
            preserved_reason = (prev_state or {}).get("last_reason", "no_rebalance")
            new_state = dict(prev_state or {})
            new_state.update({"last_ym": current_ym})
            return preserved_target, f"hold_{preserved_reason}", new_state

        # 絶対モメンタム計算
        abs_return = _month_return(monthly_prices, lookback_months)
        if abs_return is None:
            new_state = {
                "monthly_prices": monthly_prices,
                "last_ym": current_ym,
                "last_target": -1,
                "last_reason": "insufficient_data",
            }
            return -1, "insufficient_data", new_state

        absolute_momentum_positive = abs_return > monthly_rfr * lookback_months
        relative_momentum_positive = abs_return > benchmark_monthly_return

        if relative_momentum_positive and absolute_momentum_positive:
            target = 1
            reason = (
                f"dual_momentum_long_abs_{abs_return:.3f}_rel_vs_bench_{benchmark_monthly_return:.3f}"
            )
        elif relative_momentum_positive and not absolute_momentum_positive:
            target = 0
            reason = (
                f"abs_momentum_negative_cash_abs_{abs_return:.3f}"
            )
        else:
            target = 0
            reason = (
                f"rel_momentum_negative_cash_abs_{abs_return:.3f}_bench_{benchmark_monthly_return:.3f}"
            )

        new_state = {
            "monthly_prices": monthly_prices,
            "last_ym": current_ym,
            "last_target": target,
            "last_reason": reason,
            "abs_return_12m": abs_return,
            "benchmark_monthly_return": benchmark_monthly_return,
        }
        return target, reason, new_state


# ---------------------------------------------------------------------------
# 関数スタイル後方互換 API
# ---------------------------------------------------------------------------

def calculate_dual_momentum_signal(
    ohlcv: Sequence[OHLCV],
    lookback_months: int = 12,
    risk_free_rate: float = 0.05,
    benchmark_monthly_return: float = 0.0,
    prev_state: Optional[Dict[str, Any]] = None,
) -> Tuple[int, str, Dict[str, Any]]:
    """関数スタイル API（後方互換）。"""
    return DualMomentumStrategy.calculate_signal(
        ohlcv,
        lookback_months=lookback_months,
        risk_free_rate=risk_free_rate,
        benchmark_monthly_return=benchmark_monthly_return,
        prev_state=prev_state,
    )
