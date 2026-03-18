"""
Bollinger Band + RSI + ADX 平均回帰戦略

BUY:  価格 < 下部 BB AND RSI < 30 AND ADX < 25（レンジ相場）
SELL: 価格 > 上部 BB OR RSI > 70 OR ADX > 40（トレンド出現）
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..paper_engine import OHLCV


# ---------------------------------------------------------------------------
# 内部ユーティリティ
# ---------------------------------------------------------------------------

def _rsi(prices: Sequence[float], period: int) -> List[Optional[float]]:
    """Wilder RSI 系列。warm-up 期間は None。"""
    n = len(prices)
    if n < period + 1:
        return [None] * n
    result: List[Optional[float]] = [None] * n
    gains, losses = [], []
    for i in range(1, period + 1):
        d = prices[i] - prices[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_g = sum(gains) / period
    avg_l = sum(losses) / period
    result[period] = 100.0 if avg_l == 0.0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(period + 1, n):
        d = prices[i] - prices[i - 1]
        avg_g = (avg_g * (period - 1) + max(d, 0.0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0.0)) / period
        result[i] = 100.0 if avg_l == 0.0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return result


def _bollinger(
    closes: Sequence[float], period: int, num_std: float
) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    """(upper, mid, lower) 各バンドの系列。warm-up 期間は None。"""
    n = len(closes)
    upper: List[Optional[float]] = [None] * n
    mid: List[Optional[float]] = [None] * n
    lower: List[Optional[float]] = [None] * n
    for i in range(period - 1, n):
        window = closes[i - period + 1 : i + 1]
        m = sum(window) / period
        var = sum((x - m) ** 2 for x in window) / period
        std = math.sqrt(var)
        mid[i] = m
        upper[i] = m + num_std * std
        lower[i] = m - num_std * std
    return upper, mid, lower


def _adx(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int,
) -> List[Optional[float]]:
    """
    14 期間 ADX 系列（Wilder 平滑化）。
    warm-up に 2*period-1 本必要。それ以前は None。
    """
    n = len(closes)
    if n < 2 * period:
        return [None] * n

    # True Range / DM 計算
    tr_list: List[float] = []
    dm_plus: List[float] = []
    dm_minus: List[float] = []
    for i in range(1, n):
        high, low, prev_close = highs[i], lows[i], closes[i - 1]
        prev_high, prev_low = highs[i - 1], lows[i - 1]
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        tr_list.append(tr)
        up_move = high - prev_high
        down_move = prev_low - low
        dmp = up_move if up_move > down_move and up_move > 0 else 0.0
        dmm = down_move if down_move > up_move and down_move > 0 else 0.0
        dm_plus.append(dmp)
        dm_minus.append(dmm)

    # Wilder 平滑化（初回は単純合計）
    atr_w = sum(tr_list[:period])
    dmp_w = sum(dm_plus[:period])
    dmm_w = sum(dm_minus[:period])

    adx_result: List[Optional[float]] = [None] * n
    dx_list: List[float] = []

    def _dx(a, b, c) -> float:
        if a == 0:
            return 0.0
        di_plus = 100.0 * b / a
        di_minus = 100.0 * c / a
        s = di_plus + di_minus
        return 100.0 * abs(di_plus - di_minus) / s if s != 0 else 0.0

    # 最初の DX（インデックス period 相当 = closes[period]）
    dx_list.append(_dx(atr_w, dmp_w, dmm_w))

    for i in range(period, len(tr_list)):
        atr_w = atr_w - atr_w / period + tr_list[i]
        dmp_w = dmp_w - dmp_w / period + dm_plus[i]
        dmm_w = dmm_w - dmm_w / period + dm_minus[i]
        dx_list.append(_dx(atr_w, dmp_w, dmm_w))

    # ADX = Wilder SMA(DX, period)（DX が period 本揃ってから）
    if len(dx_list) < period:
        return [None] * n

    adx_val = sum(dx_list[:period]) / period
    # closes インデックスで 2*period-1 に対応
    close_offset = 2 * period - 1
    adx_result[close_offset] = adx_val
    for j in range(period, len(dx_list)):
        adx_val = (adx_val * (period - 1) + dx_list[j]) / period
        adx_result[close_offset + (j - period) + 1] = adx_val

    return adx_result


# ---------------------------------------------------------------------------
# パブリック API
# ---------------------------------------------------------------------------

class BBRSIADXStrategy:
    """Bollinger Band + RSI + ADX 平均回帰戦略クラス。"""

    name = "bb_rsi_adx"

    @staticmethod
    def get_default_params() -> Dict[str, Any]:
        return {
            "bb_period": 20,
            "bb_std": 2.0,
            "rsi_period": 14,
            "adx_period": 14,
            "rsi_oversold": 30.0,
            "rsi_overbought": 70.0,
            "adx_range_max": 25.0,
            "adx_trend_min": 40.0,
        }

    @staticmethod
    def calculate_signal(
        ohlcv: Sequence[OHLCV],
        *,
        bb_period: int = 20,
        bb_std: float = 2.0,
        rsi_period: int = 14,
        adx_period: int = 14,
        rsi_oversold: float = 30.0,
        rsi_overbought: float = 70.0,
        adx_range_max: float = 25.0,
        adx_trend_min: float = 40.0,
        prev_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, str, Dict[str, Any]]:
        """
        BB + RSI + ADX シグナル計算。

        Returns:
            (target_position, reason, new_state)
        """
        if bb_period < 2:
            raise ValueError("bb_period must be >= 2")
        if rsi_period <= 1:
            raise ValueError("rsi_period must be > 1")
        if adx_period < 2:
            raise ValueError("adx_period must be >= 2")

        if not ohlcv:
            return -1, "no_data", prev_state or {}

        highs = [float(h) for (_, _, h, _, _, _) in ohlcv]
        lows = [float(l) for (_, _, _, l, _, _) in ohlcv]
        closes = [float(c) for (_, _, _, _, c, _) in ohlcv]

        bb_upper, bb_mid, bb_lower = _bollinger(closes, bb_period, bb_std)
        rsi_line = _rsi(closes, rsi_period)
        adx_line = _adx(highs, lows, closes, adx_period)

        latest_target = -1
        latest_reason = "no_signal"
        new_state: Dict[str, Any] = {}

        for i in range(len(closes)):
            price = closes[i]
            bu = bb_upper[i]
            bl = bb_lower[i]
            rsi = rsi_line[i]
            adx = adx_line[i]

            if bu is None or bl is None or rsi is None or adx is None:
                continue

            buy_condition = price < bl and rsi < rsi_oversold and adx < adx_range_max
            sell_condition = price > bu or rsi > rsi_overbought or adx > adx_trend_min

            if buy_condition:
                latest_target = 1
                latest_reason = (
                    f"bb_oversold_buy_rsi_{rsi:.1f}_adx_{adx:.1f}"
                )
            elif sell_condition:
                latest_target = 0
                if price > bu:
                    latest_reason = f"bb_upper_sell_price_{price:.2f}"
                elif rsi > rsi_overbought:
                    latest_reason = f"rsi_overbought_sell_{rsi:.1f}"
                else:
                    latest_reason = f"adx_trend_sell_{adx:.1f}"

            new_state = {
                "last_price": price,
                "last_rsi": rsi,
                "last_adx": adx,
                "last_bb_upper": bu,
                "last_bb_lower": bl,
            }

        return latest_target, latest_reason, new_state


# ---------------------------------------------------------------------------
# 関数スタイル後方互換 API
# ---------------------------------------------------------------------------

def calculate_bb_rsi_adx_signal(
    ohlcv: Sequence[OHLCV],
    bb_period: int = 20,
    bb_std: float = 2.0,
    rsi_period: int = 14,
    adx_period: int = 14,
    rsi_oversold: float = 30.0,
    rsi_overbought: float = 70.0,
    adx_range_max: float = 25.0,
    adx_trend_min: float = 40.0,
    prev_state: Optional[Dict[str, Any]] = None,
) -> Tuple[int, str, Dict[str, Any]]:
    """関数スタイル API（後方互換）。"""
    return BBRSIADXStrategy.calculate_signal(
        ohlcv,
        bb_period=bb_period,
        bb_std=bb_std,
        rsi_period=rsi_period,
        adx_period=adx_period,
        rsi_oversold=rsi_oversold,
        rsi_overbought=rsi_overbought,
        adx_range_max=adx_range_max,
        adx_trend_min=adx_trend_min,
        prev_state=prev_state,
    )
