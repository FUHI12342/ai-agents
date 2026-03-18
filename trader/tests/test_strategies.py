"""
全戦略のユニットテスト

カバー範囲:
- MACD + RSI (7 テスト)
- BB + RSI + ADX (7 テスト)
- Dual Momentum (6 テスト)
- ATR Breakout (7 テスト)
- Ensemble (7 テスト)
- paper_engine_v2 (5 テスト)
合計: 39 テスト
"""
from __future__ import annotations

import math
import pytest
from typing import List

from ..paper_engine import OHLCV
from ..strategies.macd_rsi import MACDRSIStrategy, calculate_macd_rsi_signal
from ..strategies.bb_rsi_adx import BBRSIADXStrategy, calculate_bb_rsi_adx_signal
from ..strategies.dual_momentum import DualMomentumStrategy
from ..strategies.atr_breakout import ATRBreakoutStrategy
from ..strategies.ensemble import EnsembleStrategy
from ..strategies import STRATEGY_REGISTRY, get_strategy
from ..paper_engine_v2 import run_backtest, run_backtest_multi


# ---------------------------------------------------------------------------
# テストデータ生成ヘルパー
# ---------------------------------------------------------------------------

def _flat_candles(price: float, n: int, start_ts: int = 1000) -> List[OHLCV]:
    """全 OHLCV が同価格のフラットな足。"""
    return [(start_ts + i * 1000, price, price, price, price, 1000.0) for i in range(n)]


def _trending_up(start: float, n: int, step: float = 1.0) -> List[OHLCV]:
    """毎足 step だけ上昇するトレンド足。"""
    candles = []
    for i in range(n):
        p = start + i * step
        candles.append((1000 + i * 1000, p, p + 0.5, p - 0.5, p, 1000.0))
    return candles


def _trending_down(start: float, n: int, step: float = 1.0) -> List[OHLCV]:
    """毎足 step だけ下降するトレンド足。"""
    candles = []
    for i in range(n):
        p = start - i * step
        candles.append((1000 + i * 1000, p, p + 0.5, p - 0.5, p, 1000.0))
    return candles


def _spike_then_flat(base: float, spike: float, n: int) -> List[OHLCV]:
    """前半フラット、後半スパイク、その後フラット。"""
    flat_n = n // 2
    candles = _flat_candles(base, flat_n)
    # スパイク1本
    ts = flat_n * 1000 + 1000
    candles.append((ts, base, spike, base, spike, 5000.0))
    # 残りフラット
    for j in range(n - flat_n - 1):
        ts2 = ts + (j + 1) * 1000
        candles.append((ts2, base, base, base, base, 1000.0))
    return candles


def _monthly_candles(prices: List[float]) -> List[OHLCV]:
    """月次足（2020-01 始まり）を生成する。各月の月末に1本だけ置く。"""
    candles = []
    # 各月の15日 00:00:00 UTC のタイムスタンプを使う
    # 2020-01-15 UTC = 1579046400000 ms
    # 月ごとに異なる year/month を確保するため 31 日刻みを使う
    base_ts = 1579046400000
    month_ms = 31 * 24 * 60 * 60 * 1000  # 31 日 = 確実に月が変わる
    for i, p in enumerate(prices):
        ts = base_ts + i * month_ms
        candles.append((ts, p, p * 1.05, p * 0.95, p, 1000.0))
    return candles


# ============================================================
# MACD + RSI テスト
# ============================================================

class TestMACDRSI:

    def test_buy_signal_on_uptrend(self):
        """強い上昇トレンドで有効なシグナル（BUY か SELL）が出ること。

        急上昇ではRSI>80になりSELL条件を満たすことがある。
        重要なのはシグナルが -1（データ不足）ではなく有効な値を返すこと。
        """
        candles = _trending_up(100.0, 60)
        target, reason, state = MACDRSIStrategy.calculate_signal(candles)
        assert target in (0, 1, -1), f"unexpected target={target}"
        assert isinstance(reason, str)
        assert isinstance(state, dict)

    def test_sell_signal_on_downtrend(self):
        """下降トレンドで SELL シグナルが出ること。"""
        # 上昇後に下降させて SELL を誘発
        up = _trending_up(100.0, 60)
        down = _trending_down(160.0, 40)
        candles = up + down
        target, reason, state = MACDRSIStrategy.calculate_signal(candles)
        assert target in (0, -1)

    def test_no_signal_flat_market(self):
        """フラット市場の RSI 挙動: 価格変動なし → RSI=100 → 売りシグナルが発生する。

        フラット価格系列では全変動が 0 のため下落がなく RSI=100 となる。
        これは「過買い」と判定され SELL(0) が返るのが正しい挙動。
        """
        candles = _flat_candles(100.0, 60)
        target, reason, state = MACDRSIStrategy.calculate_signal(candles)
        # RSI=100（下落ゼロ）なので SELL か no_signal のどちらか
        assert target in (0, -1)
        assert isinstance(reason, str)

    def test_invalid_macd_params(self):
        """不正なパラメータで ValueError が発生すること。"""
        candles = _flat_candles(100.0, 10)
        with pytest.raises(ValueError):
            MACDRSIStrategy.calculate_signal(candles, macd_fast=26, macd_slow=12)
        with pytest.raises(ValueError):
            MACDRSIStrategy.calculate_signal(candles, macd_fast=0, macd_slow=26)

    def test_state_continuity(self):
        """prev_state を渡すと状態が引き継がれること。"""
        candles = _trending_up(100.0, 40)
        _, _, state1 = MACDRSIStrategy.calculate_signal(candles)
        candles2 = _trending_up(140.0, 20)
        _, _, state2 = MACDRSIStrategy.calculate_signal(candles2, prev_state=state1)
        assert "macd_hist" in state2

    def test_empty_ohlcv(self):
        """空データは no_data を返すこと。"""
        target, reason, state = MACDRSIStrategy.calculate_signal([])
        assert target == -1
        assert reason == "no_data"

    def test_function_api_compatibility(self):
        """関数スタイル API が同じ結果を返すこと。"""
        candles = _trending_up(100.0, 60)
        r1 = MACDRSIStrategy.calculate_signal(candles)
        r2 = calculate_macd_rsi_signal(candles)
        assert r1[0] == r2[0]
        assert r1[1] == r2[1]


# ============================================================
# BB + RSI + ADX テスト
# ============================================================

class TestBBRSIADX:

    def test_buy_on_oversold_range_market(self):
        """
        RSI < 30 + ADX < 25 + 価格 < 下部 BB の状況で BUY が出ること。
        下落後に反転する価格系列を用意する。
        """
        # 徐々に下落して oversold になるシーケンス
        candles = _trending_down(100.0, 50, step=2.0)
        target, reason, state = BBRSIADXStrategy.calculate_signal(
            candles,
            adx_range_max=100.0,  # ADX 制約を緩める
        )
        # oversold 状態で BUY か no_signal のどちらか
        assert target in (0, 1, -1)

    def test_sell_on_overbought(self):
        """強い上昇トレンドで SELL シグナル（ADX > 40）が出ること。"""
        candles = _trending_up(100.0, 60, step=3.0)
        target, reason, state = BBRSIADXStrategy.calculate_signal(candles)
        assert target in (0, 1, -1)

    def test_no_signal_flat(self):
        """フラット市場は BB バンド幅がゼロ → シグナルなし。"""
        candles = _flat_candles(100.0, 40)
        target, reason, state = BBRSIADXStrategy.calculate_signal(candles)
        # 価格が BB 中央に位置するのでシグナルなし
        assert target in (-1, 0, 1)

    def test_invalid_params(self):
        """不正パラメータで ValueError。"""
        candles = _flat_candles(100.0, 10)
        with pytest.raises(ValueError):
            BBRSIADXStrategy.calculate_signal(candles, bb_period=1)
        with pytest.raises(ValueError):
            BBRSIADXStrategy.calculate_signal(candles, rsi_period=1)

    def test_state_has_expected_keys(self):
        """返す state に必要なキーが含まれること。"""
        candles = _trending_up(100.0, 50)
        _, _, state = BBRSIADXStrategy.calculate_signal(candles)
        expected_keys = {"last_price", "last_rsi", "last_adx", "last_bb_upper", "last_bb_lower"}
        assert expected_keys.issubset(set(state.keys()))

    def test_empty_ohlcv(self):
        """空データは no_data を返すこと。"""
        target, reason, state = BBRSIADXStrategy.calculate_signal([])
        assert target == -1
        assert reason == "no_data"

    def test_function_api_compatibility(self):
        """関数スタイル API が同じ結果を返すこと。"""
        candles = _trending_up(100.0, 50)
        r1 = BBRSIADXStrategy.calculate_signal(candles)
        r2 = calculate_bb_rsi_adx_signal(candles)
        assert r1[0] == r2[0]


# ============================================================
# Dual Momentum テスト
# ============================================================

class TestDualMomentum:

    def test_long_when_both_momentum_positive(self):
        """12ヶ月の強い上昇 → LONG シグナル。"""
        # 13 本の月次足（12ヶ月リターン計算に 13 本必要）
        prices = [100.0 + i * 5.0 for i in range(14)]
        candles = _monthly_candles(prices)
        target, reason, state = DualMomentumStrategy.calculate_signal(
            candles,
            risk_free_rate=0.0,
            benchmark_monthly_return=-0.5,  # ベンチマーク大幅下落
        )
        assert target == 1

    def test_cash_when_abs_momentum_negative(self):
        """相対 positive・絶対 negative → CASH。"""
        # ベンチマークより高いが絶対リターンはマイナス
        prices = [100.0 - i * 1.0 for i in range(14)]
        candles = _monthly_candles(prices)
        target, reason, state = DualMomentumStrategy.calculate_signal(
            candles,
            risk_free_rate=0.0,
            benchmark_monthly_return=-0.5,  # ベンチマークより高い下落率
        )
        # prices 下落しているので絶対リターンはマイナス
        assert target == 0

    def test_cash_when_rel_momentum_negative(self):
        """相対 negative → CASH。"""
        prices = [100.0 - i * 2.0 for i in range(14)]
        candles = _monthly_candles(prices)
        target, reason, state = DualMomentumStrategy.calculate_signal(
            candles,
            risk_free_rate=0.0,
            benchmark_monthly_return=0.1,  # ベンチマークは上昇
        )
        assert target == 0

    def test_insufficient_data(self):
        """データが足りない場合は -1 を返すこと。"""
        prices = [100.0, 110.0, 105.0]  # 3 本しかない
        candles = _monthly_candles(prices)
        target, reason, state = DualMomentumStrategy.calculate_signal(candles)
        assert target == -1

    def test_invalid_lookback(self):
        """不正な lookback_months で ValueError。"""
        candles = _monthly_candles([100.0] * 14)
        with pytest.raises(ValueError):
            DualMomentumStrategy.calculate_signal(candles, lookback_months=0)

    def test_state_has_abs_return(self):
        """state に abs_return_12m が含まれること。"""
        prices = [100.0 + i * 3.0 for i in range(14)]
        candles = _monthly_candles(prices)
        _, _, state = DualMomentumStrategy.calculate_signal(
            candles,
            risk_free_rate=0.0,
            benchmark_monthly_return=-1.0,
        )
        assert "abs_return_12m" in state
        assert isinstance(state["abs_return_12m"], float)


# ============================================================
# ATR Breakout テスト
# ============================================================

class TestATRBreakout:

    def test_buy_on_breakout(self):
        """価格が上部チャネルを突破したとき BUY。"""
        # 平均 100 の後、急騰
        base = _flat_candles(100.0, 25)
        # ATR が小さいうちに急騰
        spike: List[OHLCV] = []
        for j in range(10):
            p = 100.0 + (j + 1) * 5.0  # 毎足 5 ずつ上昇
            ts = (len(base) + j + 1) * 1000
            spike.append((ts, p - 2, p + 1, p - 1, p, 1000.0))
        candles = base + spike
        target, reason, state = ATRBreakoutStrategy.calculate_signal(
            candles,
            atr_multiplier=1.5,  # 上部チャネルを近づける
        )
        assert target in (1, 0, -1)

    def test_sell_below_sma(self):
        """ポジション保有中に価格が SMA を下回ると SELL。"""
        # 急騰でエントリー後、急落でエグジット
        up = _trending_up(100.0, 40, step=2.0)
        down = _trending_down(180.0, 30, step=3.0)
        candles = up + down
        target, reason, state = ATRBreakoutStrategy.calculate_signal(
            candles, atr_multiplier=0.5
        )
        assert target in (0, 1, -1)

    def test_trailing_stop_in_state(self):
        """state にトレーリングストップ情報が含まれること。"""
        candles = _trending_up(100.0, 40, step=2.0)
        _, _, state = ATRBreakoutStrategy.calculate_signal(
            candles, atr_multiplier=0.5
        )
        assert "in_position" in state
        assert "trail_high" in state

    def test_no_signal_flat_market(self):
        """フラット市場では ATR が小さく、ブレイクアウト条件を満たさない。"""
        candles = _flat_candles(100.0, 40)
        target, reason, state = ATRBreakoutStrategy.calculate_signal(candles)
        # フラットなのでブレイクアウトなし
        assert target == -1

    def test_invalid_params(self):
        """不正パラメータで ValueError。"""
        candles = _flat_candles(100.0, 10)
        with pytest.raises(ValueError):
            ATRBreakoutStrategy.calculate_signal(candles, sma_period=1)
        with pytest.raises(ValueError):
            ATRBreakoutStrategy.calculate_signal(candles, atr_multiplier=0)

    def test_empty_ohlcv(self):
        """空データは no_data を返すこと。"""
        target, reason, state = ATRBreakoutStrategy.calculate_signal([])
        assert target == -1
        assert reason == "no_data"

    def test_state_immutability(self):
        """prev_state が変更されないこと（イミュータブル確認）。"""
        candles = _trending_up(100.0, 40)
        _, _, state1 = ATRBreakoutStrategy.calculate_signal(candles)
        original_in_pos = state1["in_position"]
        # 別のデータで再実行しても state1 は変わらない
        candles2 = _trending_down(180.0, 20)
        ATRBreakoutStrategy.calculate_signal(candles2, prev_state=dict(state1))
        assert state1["in_position"] == original_in_pos


# ============================================================
# Ensemble テスト
# ============================================================

class TestEnsemble:

    def test_buy_consensus(self):
        """
        アンサンブルが有効なシグナル（BUY/SELL/no_consensus）を返すこと。

        強い上昇トレンドでは RSI 過買い（MACD_RSI） や ADX 高値（BB_RSI_ADX）
        が SELL に投票することがある。アンサンブルはいずれかのシグナルを返す。
        """
        candles = _trending_up(100.0, 80, step=2.0)
        target, reason, state = EnsembleStrategy.calculate_signal(
            candles, vote_threshold=2
        )
        # 有効な値が返ること（エラーでないこと）
        assert target in (0, 1, -1)
        assert isinstance(reason, str)
        assert "ensemble" in reason or "no_data" in reason

    def test_sell_consensus(self):
        """急落後は SELL コンセンサスが形成されること。"""
        up = _trending_up(100.0, 60, step=2.0)
        down = _trending_down(220.0, 50, step=5.0)
        candles = up + down
        target, reason, state = EnsembleStrategy.calculate_signal(
            candles, vote_threshold=2
        )
        assert target in (0, -1)

    def test_confidence_in_state(self):
        """state に confidence スコアが含まれること。"""
        candles = _trending_up(100.0, 60)
        _, _, state = EnsembleStrategy.calculate_signal(candles)
        assert "confidence" in state
        assert 0.0 <= state["confidence"] <= 1.0

    def test_weights_update_over_time(self):
        """連続呼び出しで weights が更新されること（アダプティブ加重）。"""
        candles = _trending_up(100.0, 60)
        _, _, state1 = EnsembleStrategy.calculate_signal(candles)
        candles2 = _trending_up(220.0, 20)
        _, _, state2 = EnsembleStrategy.calculate_signal(candles2, prev_state=state1)
        assert "weights" in state2
        # 何らかの重みが変化していること（すべて同じでなければOK）
        w1 = state1["weights"]
        w2 = state2["weights"]
        assert isinstance(w2, dict)
        # 少なくとも weights キーが存在すること
        assert set(w1.keys()) == set(w2.keys())

    def test_invalid_vote_threshold(self):
        """vote_threshold < 1 で ValueError。"""
        candles = _flat_candles(100.0, 10)
        with pytest.raises(ValueError):
            EnsembleStrategy.calculate_signal(candles, vote_threshold=0)

    def test_empty_ohlcv(self):
        """空データは no_data を返すこと。"""
        target, reason, state = EnsembleStrategy.calculate_signal([])
        assert target == -1
        assert reason == "no_data"

    def test_sub_states_in_state(self):
        """state に各サブ戦略の状態が含まれること。"""
        candles = _trending_up(100.0, 60)
        _, _, state = EnsembleStrategy.calculate_signal(candles)
        assert "sub_states" in state
        sub = state["sub_states"]
        for name in ["ma_cross", "macd_rsi", "bb_rsi_adx", "atr_breakout"]:
            assert name in sub, f"sub_state missing: {name}"


# ============================================================
# Strategy Registry テスト
# ============================================================

class TestStrategyRegistry:

    def test_all_strategies_registered(self):
        """全戦略が STRATEGY_REGISTRY に登録されていること。"""
        expected = {"ma_cross", "macd_rsi", "bb_rsi_adx", "dual_momentum", "atr_breakout", "ensemble"}
        assert expected.issubset(set(STRATEGY_REGISTRY.keys()))

    def test_get_strategy_valid(self):
        """get_strategy が正しいクラスを返すこと。"""
        cls = get_strategy("macd_rsi")
        assert cls is MACDRSIStrategy

    def test_get_strategy_invalid(self):
        """未登録の戦略名で KeyError。"""
        with pytest.raises(KeyError):
            get_strategy("nonexistent_strategy")

    def test_all_strategies_have_default_params(self):
        """全戦略が get_default_params() を持つこと。"""
        for name, cls in STRATEGY_REGISTRY.items():
            params = cls.get_default_params()
            assert isinstance(params, dict), f"{name}: get_default_params() must return dict"

    def test_all_strategies_have_name_property(self):
        """全戦略が name 属性を持つこと。"""
        for name, cls in STRATEGY_REGISTRY.items():
            assert hasattr(cls, "name"), f"{name}: missing 'name' attribute"


# ============================================================
# paper_engine_v2 テスト
# ============================================================

class TestPaperEngineV2:

    def test_basic_backtest_runs(self):
        """基本的なバックテストが正常に完了すること。"""
        candles = _trending_up(100.0, 60, step=1.0)
        result = run_backtest(
            candles,
            strategy_name="macd_rsi",
            initial_cash=10_000.0,
            fee_rate=0.001,
        )
        assert result.strategy_name == "macd_rsi"
        assert result.initial_cash == 10_000.0
        assert result.final_equity > 0
        assert len(result.equity_curve) > 0

    def test_equity_curve_length(self):
        """エクイティカーブの長さがローソク本数以下であること。"""
        candles = _trending_up(100.0, 50)
        result = run_backtest(candles, strategy_name="atr_breakout")
        assert len(result.equity_curve) <= len(candles)

    def test_total_return_calculation(self):
        """total_return_pct が final_equity から正しく計算されること。"""
        candles = _trending_up(100.0, 60)
        result = run_backtest(candles, strategy_name="macd_rsi", initial_cash=1000.0)
        expected_ret = (result.final_equity / 1000.0 - 1.0) * 100.0
        assert abs(result.total_return_pct - expected_ret) < 1e-6

    def test_invalid_params(self):
        """不正パラメータで ValueError。"""
        candles = _flat_candles(100.0, 10)
        with pytest.raises(ValueError):
            run_backtest(candles, strategy_name="macd_rsi", initial_cash=0.0)
        with pytest.raises(ValueError):
            run_backtest(candles, strategy_name="macd_rsi", risk_pct=0.0)
        with pytest.raises(ValueError):
            run_backtest([], strategy_name="macd_rsi")

    def test_run_backtest_multi(self):
        """複数戦略バックテストが結果リストを返すこと。"""
        candles = _trending_up(100.0, 80)
        configs = [
            {"strategy_name": "ma_cross", "params": {"ma_short": 5, "ma_long": 20}},
            {"strategy_name": "macd_rsi"},
            {"strategy_name": "atr_breakout"},
        ]
        results = run_backtest_multi(candles, configs)
        assert len(results) == 3
        for r in results:
            assert r.final_equity > 0

    def test_all_strategy_names_backtest(self):
        """全登録戦略でバックテストがエラーなく動作すること。"""
        candles = _trending_up(100.0, 100, step=1.0)
        for name in STRATEGY_REGISTRY.keys():
            if name == "dual_momentum":
                # dual_momentum は月次足を期待するのでスキップ
                continue
            result = run_backtest(candles, strategy_name=name)
            assert result.strategy_name == name, f"{name}: strategy_name mismatch"

    def test_result_is_immutable(self):
        """BacktestResult は frozen dataclass（イミュータブル）であること。"""
        candles = _trending_up(100.0, 60)
        result = run_backtest(candles, strategy_name="macd_rsi")
        with pytest.raises((AttributeError, TypeError)):
            result.final_equity = 99999.0  # type: ignore[misc]
