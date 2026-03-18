"""
ATR チャネル・ブレイクアウト戦略

チャネル:
  - 上限: SMA(20) + 2 * ATR(14)
  - 中央: SMA(20)
  - 下限: SMA(20) - 2 * ATR(14)

エントリー:
  - Close > 上限チャネル → BUY

エグジット（いずれか先に成立した方）:
  - Close < SMA（中央線割れ）
  - トレーリングストップ: エントリー以降の高値 - 2 * ATR を下回る
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..paper_engine import OHLCV


# ---------------------------------------------------------------------------
# 内部ユーティリティ
# ---------------------------------------------------------------------------

def _sma(values: Sequence[float], period: int) -> List[Optional[float]]:
    """SMA 系列。warm-up 期間は None。"""
    n = len(values)
    result: List[Optional[float]] = [None] * n
    running = 0.0
    buf: List[float] = []
    for i, v in enumerate(values):
        buf.append(v)
        running += v
        if len(buf) > period:
            running -= buf.pop(0)
        if len(buf) == period:
            result[i] = running / period
    return result


def _atr(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int,
) -> List[Optional[float]]:
    """Wilder ATR 系列。warm-up 期間は None。"""
    n = len(closes)
    if n < period + 1:
        return [None] * n
    result: List[Optional[float]] = [None] * n
    # 初回: 単純平均
    tr_sum = 0.0
    for i in range(1, period + 1):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        tr_sum += tr
    atr_val = tr_sum / period
    result[period] = atr_val
    for i in range(period + 1, n):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        atr_val = (atr_val * (period - 1) + tr) / period
        result[i] = atr_val
    return result


# ---------------------------------------------------------------------------
# パブリック API
# ---------------------------------------------------------------------------

class ATRBreakoutStrategy:
    """ATR チャネル・ブレイクアウト戦略クラス。"""

    name = "atr_breakout"

    @staticmethod
    def get_default_params() -> Dict[str, Any]:
        return {
            "sma_period": 20,
            "atr_period": 14,
            "atr_multiplier": 2.0,
            "trail_atr_multiplier": 2.0,
        }

    @staticmethod
    def calculate_signal(
        ohlcv: Sequence[OHLCV],
        *,
        sma_period: int = 20,
        atr_period: int = 14,
        atr_multiplier: float = 2.0,
        trail_atr_multiplier: float = 2.0,
        prev_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, str, Dict[str, Any]]:
        """
        ATR ブレイクアウト シグナル計算。

        Parameters
        ----------
        ohlcv : Sequence[OHLCV]
        sma_period : int        SMA 期間（チャネル中央線）
        atr_period : int        ATR 期間
        atr_multiplier : float  チャネル幅（ATR 倍率）
        trail_atr_multiplier : float  トレーリングストップの ATR 倍率

        Returns
        -------
        (target_position, reason, new_state)
            target_position: 1=ロング, 0=キャッシュ, -1=シグナルなし
        """
        if sma_period < 2:
            raise ValueError("sma_period must be >= 2")
        if atr_period < 1:
            raise ValueError("atr_period must be >= 1")
        if atr_multiplier <= 0:
            raise ValueError("atr_multiplier must be > 0")

        if not ohlcv:
            return -1, "no_data", prev_state or {}

        highs = [float(h) for (_, _, h, _, _, _) in ohlcv]
        lows = [float(l) for (_, _, _, l, _, _) in ohlcv]
        closes = [float(c) for (_, _, _, _, c, _) in ohlcv]

        sma_line = _sma(closes, sma_period)
        atr_line = _atr(highs, lows, closes, atr_period)

        # prev_state から保有情報を復元（イミュータブルに扱う）
        in_position: bool = bool((prev_state or {}).get("in_position", False))
        entry_price: Optional[float] = (prev_state or {}).get("entry_price")
        trail_high: Optional[float] = (prev_state or {}).get("trail_high")

        latest_target = -1
        latest_reason = "no_signal"
        new_in_position = in_position
        new_entry_price = entry_price
        new_trail_high = trail_high
        new_atr: Optional[float] = None
        new_sma: Optional[float] = None

        for i in range(len(closes)):
            price = closes[i]
            sma = sma_line[i]
            atr = atr_line[i]
            high = highs[i]

            if sma is None or atr is None:
                continue

            upper_channel = sma + atr_multiplier * atr
            new_atr = atr
            new_sma = sma

            if not new_in_position:
                # ブレイクアウト判定
                if price > upper_channel:
                    new_in_position = True
                    new_entry_price = price
                    new_trail_high = high
                    latest_target = 1
                    latest_reason = f"atr_breakout_buy_{price:.4f}_upper_{upper_channel:.4f}"
            else:
                # トレーリングハイ更新
                new_trail_high = max(new_trail_high or price, high)
                trail_stop = (new_trail_high or price) - trail_atr_multiplier * atr

                exit_sma = price < sma
                exit_trail = price < trail_stop

                if exit_sma or exit_trail:
                    new_in_position = False
                    new_entry_price = None
                    new_trail_high = None
                    latest_target = 0
                    if exit_trail:
                        latest_reason = (
                            f"trail_stop_sell_price_{price:.4f}_stop_{trail_stop:.4f}"
                        )
                    else:
                        latest_reason = f"sma_cross_sell_price_{price:.4f}_sma_{sma:.4f}"

        new_state: Dict[str, Any] = {
            "in_position": new_in_position,
            "entry_price": new_entry_price,
            "trail_high": new_trail_high,
            "last_atr": new_atr,
            "last_sma": new_sma,
        }
        return latest_target, latest_reason, new_state


# ---------------------------------------------------------------------------
# 関数スタイル後方互換 API
# ---------------------------------------------------------------------------

def calculate_atr_breakout_signal(
    ohlcv: Sequence[OHLCV],
    sma_period: int = 20,
    atr_period: int = 14,
    atr_multiplier: float = 2.0,
    trail_atr_multiplier: float = 2.0,
    prev_state: Optional[Dict[str, Any]] = None,
) -> Tuple[int, str, Dict[str, Any]]:
    """関数スタイル API（後方互換）。"""
    return ATRBreakoutStrategy.calculate_signal(
        ohlcv,
        sma_period=sma_period,
        atr_period=atr_period,
        atr_multiplier=atr_multiplier,
        trail_atr_multiplier=trail_atr_multiplier,
        prev_state=prev_state,
    )
