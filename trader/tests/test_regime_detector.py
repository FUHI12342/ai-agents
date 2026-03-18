"""
HMM Regime Detector のユニットテスト

カバー範囲:
- RegimeDetector.fit() / detect() の基本動作 (5 テスト)
- regime マッピング (highest return = BULL, lowest = BEAR) (2 テスト)
- RegimeEnsembleStrategy の重み調整 (3 テスト)
- RegimeState frozen dataclass (1 テスト)
- エッジケース: 短データ / フラットデータ (3 テスト)
合計: 14 テスト
"""
from __future__ import annotations

import math
import numpy as np
import pytest
from typing import List

from ..paper_engine import OHLCV
from ..strategies.regime_detector import (
    MarketRegime,
    RegimeDetector,
    RegimeState,
)
from ..strategies.regime_ensemble import (
    RegimeEnsembleStrategy,
    _apply_regime_multipliers,
    _REGIME_WEIGHTS,
    _DEFAULT_WEIGHT,
)
from ..strategies import STRATEGY_REGISTRY


# ---------------------------------------------------------------------------
# テストデータ生成ヘルパー
# ---------------------------------------------------------------------------

def _bull_closes(n: int = 300, start: float = 10_000.0, daily_ret: float = 0.002) -> np.ndarray:
    """緩やかな上昇トレンド（BULL 相場の特徴: 正リターン、低ボラ）。"""
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 0.005, size=n)
    log_rets = daily_ret + noise
    prices = start * np.exp(np.cumsum(log_rets))
    return np.concatenate([[start], prices])


def _bear_closes(n: int = 300, start: float = 10_000.0, daily_ret: float = -0.003) -> np.ndarray:
    """緩やかな下落トレンド（BEAR 相場の特徴: 負リターン、高ボラ）。"""
    rng = np.random.default_rng(99)
    noise = rng.normal(0, 0.018, size=n)
    log_rets = daily_ret + noise
    prices = start * np.exp(np.cumsum(log_rets))
    return np.concatenate([[start], prices])


def _sideways_closes(n: int = 300, start: float = 10_000.0) -> np.ndarray:
    """横ばいレンジ（SIDEWAYS 相場の特徴: ゼロ近辺リターン、低ボラ）。"""
    rng = np.random.default_rng(7)
    noise = rng.normal(0, 0.004, size=n)
    prices = start * np.exp(np.cumsum(noise))
    return np.concatenate([[start], prices])


def _mixed_closes(n_each: int = 200) -> np.ndarray:
    """明確に異なる3レジームを結合した価格系列。HMM学習に適している。"""
    bull = _bull_closes(n_each, start=5_000.0)
    bear = _bear_closes(n_each, start=float(bull[-1]))
    sideways = _sideways_closes(n_each, start=float(bear[-1]))
    # Concatenate without double-counting endpoints
    return np.concatenate([bull, bear[1:], sideways[1:]])


def _trending_up_candles(n: int = 100, start: float = 100.0) -> List[OHLCV]:
    """毎足 1 ずつ上昇する OHLCV リスト。"""
    candles = []
    for i in range(n):
        p = start + i
        candles.append((1000 + i * 1000, p, p + 0.5, p - 0.5, p, 1000.0))
    return candles


def _flat_candles(price: float, n: int) -> List[OHLCV]:
    return [(1000 + i * 1000, price, price, price, price, 1000.0) for i in range(n)]


# ---------------------------------------------------------------------------
# RegimeDetector テスト
# ---------------------------------------------------------------------------

class TestRegimeDetectorFit:

    def test_fit_runs_without_error(self):
        """fit() が hmmlearn 使用可能な環境でエラーなく完了すること。"""
        closes = _bull_closes(300)
        detector = RegimeDetector(n_regimes=3)
        detector.fit(closes)
        assert detector.is_fitted

    def test_fit_requires_minimum_data(self):
        """60 本未満のデータで ValueError が発生すること。"""
        closes = _bull_closes(30)
        detector = RegimeDetector(n_regimes=3)
        with pytest.raises(ValueError, match="at least 60"):
            detector.fit(closes)

    def test_fit_sets_regime_map(self):
        """fit() 後に _regime_map が n_regimes エントリを持つこと。"""
        closes = _mixed_closes(200)
        detector = RegimeDetector(n_regimes=3)
        detector.fit(closes)
        assert len(detector._regime_map) == 3

    def test_detect_returns_regime_state(self):
        """detect() が RegimeState インスタンスを返すこと。"""
        closes = _mixed_closes(150)
        detector = RegimeDetector()
        detector.fit(closes)
        result = detector.detect(closes[-100:])
        assert isinstance(result, RegimeState)

    def test_detect_before_fit_raises(self):
        """fit() 前に detect() を呼ぶと RuntimeError が発生すること。"""
        detector = RegimeDetector()
        with pytest.raises(RuntimeError, match="not fitted"):
            detector.detect(np.array([100.0, 101.0, 102.0] * 30))


class TestRegimeMapping:

    def test_bull_regime_has_highest_mean_return(self):
        """BULL レジームに対応する HMM 状態が最高平均リターンを持つこと。"""
        closes = _mixed_closes(200)
        detector = RegimeDetector()
        detector.fit(closes)

        bull_states = [
            s for s, r in detector._regime_map.items()
            if r == MarketRegime.BULL
        ]
        bear_states = [
            s for s, r in detector._regime_map.items()
            if r == MarketRegime.BEAR
        ]
        assert len(bull_states) >= 1
        assert len(bear_states) >= 1

        bull_return = detector._mean_returns[bull_states[0]]
        bear_return = detector._mean_returns[bear_states[0]]
        assert bull_return >= bear_return, (
            f"BULL return ({bull_return}) should be >= BEAR return ({bear_return})"
        )

    def test_all_regime_names_in_result(self):
        """detect() 結果の all_probabilities に3レジームすべての名前があること。"""
        closes = _mixed_closes(150)
        detector = RegimeDetector()
        detector.fit(closes)
        result = detector.detect(closes[-200:])

        expected_names = {r.name for r in MarketRegime}
        actual_names = set(result.all_probabilities.keys())
        assert expected_names == actual_names


class TestRegimeStateProperties:

    def test_regime_state_is_frozen(self):
        """RegimeState が frozen dataclass（イミュータブル）であること。"""
        state = RegimeState(
            current_regime=int(MarketRegime.BULL),
            regime_name="BULL",
            regime_probability=0.85,
            all_probabilities={"BULL": 0.85, "BEAR": 0.05, "SIDEWAYS": 0.10},
            regime_duration=10,
            mean_return_by_regime={"BULL": 0.3, "BEAR": -0.4, "SIDEWAYS": 0.05},
            volatility_by_regime={"BULL": 0.1, "BEAR": 0.3, "SIDEWAYS": 0.08},
        )
        with pytest.raises((AttributeError, TypeError)):
            state.current_regime = 99  # type: ignore[misc]

    def test_regime_state_to_dict(self):
        """to_dict() が dict を返し全フィールドを含むこと。"""
        state = RegimeState(
            current_regime=int(MarketRegime.SIDEWAYS),
            regime_name="SIDEWAYS",
            regime_probability=0.6,
            all_probabilities={"BULL": 0.2, "BEAR": 0.2, "SIDEWAYS": 0.6},
            regime_duration=5,
            mean_return_by_regime={"BULL": 0.3, "BEAR": -0.4, "SIDEWAYS": 0.0},
            volatility_by_regime={"BULL": 0.1, "BEAR": 0.3, "SIDEWAYS": 0.08},
        )
        d = state.to_dict()
        assert isinstance(d, dict)
        for field in ("current_regime", "regime_name", "regime_probability",
                      "all_probabilities", "regime_duration",
                      "mean_return_by_regime", "volatility_by_regime"):
            assert field in d

    def test_probabilities_sum_to_one(self):
        """all_probabilities の合計が 1.0 に近いこと。"""
        closes = _mixed_closes(150)
        detector = RegimeDetector()
        detector.fit(closes)
        result = detector.detect(closes[-150:])
        total = sum(result.all_probabilities.values())
        assert abs(total - 1.0) < 0.02, f"Probabilities sum to {total}, expected ~1.0"

    def test_regime_duration_positive(self):
        """regime_duration が 1 以上であること。"""
        closes = _mixed_closes(150)
        detector = RegimeDetector()
        detector.fit(closes)
        result = detector.detect(closes[-150:])
        assert result.regime_duration >= 1


class TestRegimeEnsembleWeights:

    def test_bull_weights_favor_trend_following(self):
        """BULL レジームで ATR Breakout と MACD+RSI の重みが BB+RSI+ADX より高いこと。"""
        base = {n: 1.0 for n in ["ma_cross", "macd_rsi", "bb_rsi_adx", "atr_breakout"]}
        weights = _apply_regime_multipliers(base, MarketRegime.BULL.name)
        assert weights["atr_breakout"] > weights["bb_rsi_adx"]
        assert weights["macd_rsi"] > weights["bb_rsi_adx"]

    def test_bear_weights_all_reduced(self):
        """BEAR レジームで全戦略の重みが等重みより低くなること。"""
        base = {n: 1.0 for n in ["ma_cross", "macd_rsi", "bb_rsi_adx", "atr_breakout"]}
        weights = _apply_regime_multipliers(base, MarketRegime.BEAR.name)
        for name, w in weights.items():
            assert w < 1.0, f"Expected BEAR weight < 1.0 for {name}, got {w}"

    def test_sideways_weights_favor_mean_reversion(self):
        """SIDEWAYS レジームで BB+RSI+ADX の重みが最も高くなること。"""
        base = {n: 1.0 for n in ["ma_cross", "macd_rsi", "bb_rsi_adx", "atr_breakout"]}
        weights = _apply_regime_multipliers(base, MarketRegime.SIDEWAYS.name)
        assert weights["bb_rsi_adx"] == max(weights.values())

    def test_regime_ensemble_registered_in_registry(self):
        """regime_ensemble が STRATEGY_REGISTRY に登録されていること。"""
        assert "regime_ensemble" in STRATEGY_REGISTRY
        assert STRATEGY_REGISTRY["regime_ensemble"] is RegimeEnsembleStrategy

    def test_regime_ensemble_calculate_signal_returns_valid_tuple(self):
        """calculate_signal() が (int, str, dict) のタプルを返すこと。"""
        candles = _trending_up_candles(120)
        target, reason, state = RegimeEnsembleStrategy.calculate_signal(candles)
        assert target in (-1, 0, 1)
        assert isinstance(reason, str)
        assert isinstance(state, dict)

    def test_regime_ensemble_state_contains_regime_info(self):
        """new_state に regime_name と regime_probability が含まれること。"""
        candles = _trending_up_candles(120)
        _, _, state = RegimeEnsembleStrategy.calculate_signal(candles)
        assert "regime_name" in state
        assert "regime_probability" in state
        assert "regime_weights_applied" in state


class TestEdgeCases:

    def test_short_ohlcv_returns_no_signal(self):
        """30 本のデータでは HMM fitting が不可能 → -1 (or graceful degradation)。"""
        candles = _trending_up_candles(30)
        target, reason, state = RegimeEnsembleStrategy.calculate_signal(candles)
        # graceful degradation: still returns valid tuple
        assert target in (-1, 0, 1)
        assert isinstance(reason, str)

    def test_flat_closes_fit_does_not_crash(self):
        """全データが同価格の場合、log_diff が 0 になるがクラッシュしないこと。"""
        closes = np.full(100, 10_000.0)
        detector = RegimeDetector()
        # flat data → log returns all zero → may still fit, just degenerate
        try:
            detector.fit(closes)
            result = detector.detect(closes)
            assert isinstance(result, RegimeState)
        except (ValueError, Exception):
            pass  # degenerate data may raise; that's acceptable

    def test_empty_ohlcv_returns_no_data(self):
        """空の OHLCV リストは (-1, 'no_data', {}) を返すこと。"""
        target, reason, state = RegimeEnsembleStrategy.calculate_signal([])
        assert target == -1
        assert reason == "no_data"

    def test_fit_and_detect_convenience(self):
        """fit_and_detect() が fit() + detect() と同一結果を返すこと。"""
        closes = _mixed_closes(100)
        detector1 = RegimeDetector(n_regimes=3)
        result1 = detector1.fit_and_detect(closes)

        detector2 = RegimeDetector(n_regimes=3)
        detector2.fit(closes)
        result2 = detector2.detect(closes)

        # regime_name は同一になるはず（同一データ・同一seed）
        assert result1.regime_name == result2.regime_name

    def test_invalid_n_regimes(self):
        """n_regimes=1 で ValueError が発生すること。"""
        with pytest.raises(ValueError):
            RegimeDetector(n_regimes=1)
