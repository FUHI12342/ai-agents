"""センチメントベースのシグナルフィルター戦略。

既存戦略のシグナルをニュースセンチメントで修飾する。
- very_bearish: BUYシグナルを抑制（-1=シグナルなしに変換）
- bearish: BUYシグナルを弱める（-1に変換）
- very_bullish: SELLシグナルを抑制（-1に変換）

STRATEGY_REGISTRY に "sentiment_filter" として登録。

使用例
------
from trader.strategies import STRATEGY_REGISTRY

strategy_cls = STRATEGY_REGISTRY["sentiment_filter"]
signal, reason, state = strategy_cls.calculate_signal(
    ohlcv,
    base_signal=1,
    base_reason="macd_cross_up",
    sentiment_score=0.7,
)
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Sequence, Tuple

from ..paper_engine import OHLCV

logger = logging.getLogger(__name__)

# センチメントしきい値
_VERY_BEARISH_THRESHOLD = -0.6   # BUY を完全抑制
_BEARISH_THRESHOLD = -0.2        # BUY を抑制
_VERY_BULLISH_THRESHOLD = 0.6    # SELL を抑制


class SentimentFilterStrategy:
    """センチメントフィルター戦略。

    他の戦略が生成したシグナルを、ニュースセンチメントに基づいて
    フィルタリング・修飾する。単体でも使用可能。

    Parameters (calculate_signal kwargs)
    -------------------------------------
    base_signal : int
        フィルタリング前のシグナル（1=BUY, 0=SELL, -1=HOLD）。
        Noneの場合はOHLCVのモメンタムからシンプルなシグナルを生成する。
    base_reason : str
        ベースシグナルの理由文字列。
    sentiment_score : float
        外部から渡すセンチメントスコア（-1.0 ~ +1.0）。
        省略時はprev_stateのキャッシュ値を使用、それもなければ0.0。
    suppress_buy_threshold : float
        この値以下のセンチメントでBUYを抑制する（デフォルト: -0.2）。
    suppress_sell_threshold : float
        この値以上のセンチメントでSELLを抑制する（デフォルト: +0.6）。
    """

    name = "sentiment_filter"

    @staticmethod
    def get_default_params() -> Dict[str, Any]:
        return {
            "suppress_buy_threshold": _BEARISH_THRESHOLD,
            "suppress_sell_threshold": _VERY_BULLISH_THRESHOLD,
            "sentiment_score": 0.0,
            "base_signal": None,
            "base_reason": "",
        }

    @staticmethod
    def calculate_signal(
        ohlcv: Sequence[OHLCV],
        *,
        base_signal: Optional[int] = None,
        base_reason: str = "",
        sentiment_score: Optional[float] = None,
        suppress_buy_threshold: float = _BEARISH_THRESHOLD,
        suppress_sell_threshold: float = _VERY_BULLISH_THRESHOLD,
        prev_state: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, str, Dict[str, Any]]:
        """センチメントフィルターを適用してシグナルを返す。

        Parameters
        ----------
        ohlcv : Sequence[OHLCV]
            OHLCV時系列データ（base_signalがNoneの場合のみ使用）。
        base_signal : int, optional
            フィルタリング前シグナル。Noneならモメンタムで生成。
        base_reason : str
            ベースシグナルの理由文字列。
        sentiment_score : float, optional
            センチメントスコア（-1.0 ~ +1.0）。
            Noneなら prev_state["sentiment_score"] → 0.0 の順で参照。
        suppress_buy_threshold : float
            BUY抑制センチメント閾値（この値以下でBUYを抑制）。
        suppress_sell_threshold : float
            SELL抑制センチメント閾値（この値以上でSELLを抑制）。
        prev_state : dict, optional
            前回状態。
        params : dict, optional
            パラメータ辞書（get_default_params()形式、キーワード引数より優先されない）。

        Returns
        -------
        (target_position, reason, new_state)
        """
        # paramsによる上書き（キーワード引数が明示的に渡された場合は除く）
        if params:
            if sentiment_score is None and "sentiment_score" in params:
                sentiment_score = params["sentiment_score"]
            if base_signal is None and "base_signal" in params:
                base_signal = params["base_signal"]
            suppress_buy_threshold = params.get(
                "suppress_buy_threshold", suppress_buy_threshold
            )
            suppress_sell_threshold = params.get(
                "suppress_sell_threshold", suppress_sell_threshold
            )

        state = dict(prev_state) if prev_state else {}

        # センチメントスコアの解決
        if sentiment_score is None:
            sentiment_score = float(state.get("sentiment_score", 0.0))
        else:
            sentiment_score = float(sentiment_score)
        sentiment_score = max(-1.0, min(1.0, sentiment_score))

        # ベースシグナルの解決
        if base_signal is None:
            base_signal, base_reason = _simple_momentum_signal(ohlcv)

        # センチメントフィルタリング
        target, reason = _apply_sentiment_filter(
            signal=base_signal,
            base_reason=base_reason,
            sentiment_score=sentiment_score,
            suppress_buy_threshold=suppress_buy_threshold,
            suppress_sell_threshold=suppress_sell_threshold,
        )

        new_state: Dict[str, Any] = {
            "sentiment_score": sentiment_score,
            "last_base_signal": base_signal,
            "last_filtered_signal": target,
        }
        return target, reason, new_state


# ---------------------------------------------------------------------------
# 内部関数（純粋関数）
# ---------------------------------------------------------------------------

def _apply_sentiment_filter(
    signal: int,
    base_reason: str,
    sentiment_score: float,
    suppress_buy_threshold: float,
    suppress_sell_threshold: float,
) -> Tuple[int, str]:
    """センチメントフィルターを適用する純粋関数。

    Returns
    -------
    (filtered_signal, reason)
    """
    if signal == 1:  # BUY
        if sentiment_score <= _VERY_BEARISH_THRESHOLD:
            return -1, (
                f"sentiment_suppressed_buy|sentiment={sentiment_score:.3f}|very_bearish|"
                f"original={base_reason}"
            )
        elif sentiment_score <= suppress_buy_threshold:
            return -1, (
                f"sentiment_suppressed_buy|sentiment={sentiment_score:.3f}|bearish|"
                f"original={base_reason}"
            )
        else:
            label = _sentiment_label(sentiment_score)
            return 1, f"buy_passed_filter|sentiment={sentiment_score:.3f}|{label}|{base_reason}"

    elif signal == 0:  # SELL
        if sentiment_score >= suppress_sell_threshold:
            return -1, (
                f"sentiment_suppressed_sell|sentiment={sentiment_score:.3f}|very_bullish|"
                f"original={base_reason}"
            )
        else:
            label = _sentiment_label(sentiment_score)
            return 0, f"sell_passed_filter|sentiment={sentiment_score:.3f}|{label}|{base_reason}"

    else:  # HOLD (-1)
        return -1, f"hold|sentiment={sentiment_score:.3f}|{base_reason}"


def _sentiment_label(score: float) -> str:
    """スコアからラベルを返す（ロギング用）。"""
    if score <= -0.6:
        return "very_bearish"
    elif score <= -0.2:
        return "bearish"
    elif score < 0.2:
        return "neutral"
    elif score < 0.6:
        return "bullish"
    else:
        return "very_bullish"


def _simple_momentum_signal(ohlcv: Sequence[OHLCV]) -> Tuple[int, str]:
    """シンプルなモメンタムシグナル（ベースシグナル未指定時のフォールバック）。"""
    import numpy as np

    if not ohlcv or len(ohlcv) < 20:
        return -1, "sentiment_filter_insufficient_data"

    closes = [float(c[4]) for c in ohlcv]
    short_ma = float(sum(closes[-5:]) / 5)
    long_ma = float(sum(closes[-20:]) / 20)

    if short_ma > long_ma * 1.005:
        return 1, f"momentum_buy_ma_ratio_{short_ma / long_ma:.4f}"
    elif short_ma < long_ma * 0.995:
        return 0, f"momentum_sell_ma_ratio_{short_ma / long_ma:.4f}"
    else:
        return -1, f"momentum_hold_ma_ratio_{short_ma / long_ma:.4f}"
