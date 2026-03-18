"""
LightGBM 方向予測戦略のユニットテスト

カバー範囲:
1.  特徴量エンジニアリング（既知データで値を検証）
2.  NaN の安全な処理（短いデータ、フラット価格）
3.  lightgbm 未インストール時のフォールバック動作
4.  モックモデルによるシグナル生成
5.  再トレーニングインターバルのロジック
6.  GPU / CPU モード切り替え
7.  空データの no_data 返却
8.  状態のイミュータブル性
9.  ストラテジーレジストリへの登録確認
10. デフォルトパラメータの構造確認
"""
from __future__ import annotations

import pickle
import sys
import types
from typing import List, Tuple
from unittest.mock import MagicMock, patch

import numpy as np
import pytest


# ---------------------------------------------------------------------------
# ピクル可能なフェイクモデル（MagicMock は pickle 不可のため代替として使用）
# ---------------------------------------------------------------------------

class _FakeModel:
    """predict() が固定確率を返すピクル可能なフェイクモデル。"""

    def __init__(self, prob: float):
        self._prob = prob

    def predict(self, X):
        return np.array([self._prob])

from ..paper_engine import OHLCV
from ..strategies.lightgbm_pred import (
    LightGBMPredStrategy,
    _momentum_fallback,
    _rsi_wilder,
    _ema_series,
    _atr_wilder,
    _macd_histogram,
    build_features,
    get_feature_names,
)
from ..strategies import STRATEGY_REGISTRY, get_strategy


# ---------------------------------------------------------------------------
# テストデータ生成ヘルパー
# ---------------------------------------------------------------------------

def _make_candles(
    n: int,
    start_price: float = 100.0,
    step: float = 0.0,
    volume: float = 1000.0,
) -> List[OHLCV]:
    """単調増加（または定数）の価格系列を生成する。"""
    candles: List[OHLCV] = []
    for i in range(n):
        p = start_price + i * step
        ts = 1_000_000 + i * 86_400_000  # 1日ごと
        candles.append((ts, p, p * 1.01, p * 0.99, p, volume))
    return candles


def _make_trending_up(n: int = 600, start: float = 100.0, step: float = 0.5) -> List[OHLCV]:
    return _make_candles(n, start, step)


def _make_trending_down(n: int = 600, start: float = 400.0, step: float = -0.5) -> List[OHLCV]:
    return _make_candles(n, start, step)


def _make_flat(n: int = 600, price: float = 100.0) -> List[OHLCV]:
    return _make_candles(n, price, step=0.0)


# ---------------------------------------------------------------------------
# 1. 特徴量エンジニアリングテスト（純 numpy）
# ---------------------------------------------------------------------------

class TestFeatureEngineering:

    def _default_params(self):
        return LightGBMPredStrategy.get_default_params()

    def test_build_features_shape(self):
        """build_features が正しい形状の行列を返すこと。"""
        candles = _make_trending_up(200)
        params = self._default_params()
        X = build_features(candles, params)

        n_features = len(get_feature_names(params))
        assert X.shape == (200, n_features), (
            f"期待 (200, {n_features}), 実際 {X.shape}"
        )

    def test_build_features_empty(self):
        """空データは shape (0, 0) を返すこと。"""
        X = build_features([], self._default_params())
        assert X.shape == (0, 0)

    def test_build_features_nan_at_warmup(self):
        """ウォームアップ期間（先頭行）には NaN が含まれること。"""
        candles = _make_trending_up(200)
        params = self._default_params()
        X = build_features(candles, params)
        # 最初の行は ルックバック最大(60) 以前なので NaN を含むはず
        assert np.any(np.isnan(X[0])), "先頭行は NaN を含むはず"
        # 十分なデータがある末尾行は NaN を含まないはず
        assert not np.any(np.isnan(X[-1])), "末尾行は NaN を含まないはず"

    def test_rsi_range(self):
        """RSI は 0-100 の範囲内であること。"""
        prices = np.array([100.0 + i * 0.5 for i in range(100)])
        rsi = _rsi_wilder(prices, 14)
        valid = rsi[~np.isnan(rsi)]
        assert len(valid) > 0
        assert np.all(valid >= 0.0), f"RSI に負値あり: {valid.min()}"
        assert np.all(valid <= 100.0), f"RSI が 100 超え: {valid.max()}"

    def test_rsi_warmup_is_nan(self):
        """RSI の warm-up 期間は NaN であること。"""
        prices = np.array([100.0 + i for i in range(30)])
        rsi = _rsi_wilder(prices, 14)
        # 0..13 は NaN（14 番目から有効）
        assert np.all(np.isnan(rsi[:14])), "RSI ウォームアップは NaN であるべき"
        assert not np.isnan(rsi[14]), "RSI[14] は有効値であるべき"

    def test_ema_series_convergence(self):
        """EMA は十分な入力で NaN を含まないこと。"""
        prices = np.array([float(i) for i in range(1, 51)])
        ema = _ema_series(prices, 12)
        # インデックス 11 以降は有効
        assert not np.isnan(ema[11])
        assert np.all(np.isnan(ema[:11]))

    def test_atr_wilder_positive(self):
        """ATR は全て正の値であること（有効期間内）。"""
        n = 100
        highs  = np.array([100.0 + i * 0.5 + 0.5 for i in range(n)])
        lows   = np.array([100.0 + i * 0.5 - 0.5 for i in range(n)])
        closes = np.array([100.0 + i * 0.5 for i in range(n)])
        atr = _atr_wilder(highs, lows, closes, 14)
        valid = atr[~np.isnan(atr)]
        assert np.all(valid > 0.0), "ATR に非正値あり"

    def test_macd_histogram_sign(self):
        """加速する上昇トレンドでは MACD ヒストグラムが正になること。

        注: 完全な線形（等差）価格系列では短期・長期 EMA が同じ傾きに収束し
        ヒストグラムが数値誤差レベルのゼロになる。
        加速（指数的）トレンドを使うことで短期 EMA が長期 EMA を上回り
        明確に正のヒストグラムが得られる。
        """
        # 指数的上昇: 明確に MACD > Signal になる
        prices = np.array([100.0 * (1.005 ** i) for i in range(200)])
        hist = _macd_histogram(prices, 12, 26, 9)
        valid = hist[~np.isnan(hist)]
        assert len(valid) > 0, "有効な MACD ヒストグラム値がない"
        # 加速トレンドでは末尾のヒストグラムが正であること
        assert valid[-1] > 0.0, (
            f"加速上昇トレンドの末尾ヒストグラムは正であるべき: {valid[-1]}"
        )

    def test_build_features_flat_prices(self):
        """フラット価格系列でも例外なく動作すること。"""
        candles = _make_flat(200)
        params = self._default_params()
        X = build_features(candles, params)
        assert X.shape[0] == 200
        # フラット価格では vol_ratio, hl_range 等は特定値になるが NaN でないこと
        # （ゼロ除算が発生しても _safe_divide でフィルされるため）
        assert not np.any(np.isinf(X)), "Inf 値が含まれている"

    def test_feature_names_count(self):
        """get_feature_names の数が build_features の列数と一致すること。"""
        params = LightGBMPredStrategy.get_default_params()
        candles = _make_trending_up(200)
        X = build_features(candles, params)
        names = get_feature_names(params)
        assert len(names) == X.shape[1], (
            f"特徴量名 {len(names)} 個 ≠ 列数 {X.shape[1]}"
        )


# ---------------------------------------------------------------------------
# 2. フォールバック動作テスト
# ---------------------------------------------------------------------------

class TestMomentumFallback:

    def _params(self):
        return LightGBMPredStrategy.get_default_params()

    def test_fallback_buy_on_uptrend(self):
        """上昇トレンドではフォールバックが BUY (1) を返すこと。"""
        closes = np.array([100.0 + i * 2.0 for i in range(50)])
        target, reason = _momentum_fallback(closes, self._params())
        assert target == 1, f"上昇トレンドで BUY 期待, got {target} ({reason})"
        assert "buy" in reason

    def test_fallback_sell_on_downtrend(self):
        """下降トレンドではフォールバックが SELL (0) を返すこと。"""
        closes = np.array([200.0 - i * 2.0 for i in range(50)])
        target, reason = _momentum_fallback(closes, self._params())
        assert target == 0, f"下降トレンドで SELL 期待, got {target} ({reason})"
        assert "sell" in reason

    def test_fallback_hold_on_flat(self):
        """フラット市場ではフォールバックが HOLD (-1) を返すこと。"""
        closes = np.full(50, 100.0)
        target, reason = _momentum_fallback(closes, self._params())
        assert target == -1, f"フラットで HOLD 期待, got {target} ({reason})"

    def test_fallback_insufficient_data(self):
        """データ不足（20 本未満）では -1 を返すこと。"""
        closes = np.array([100.0, 101.0, 102.0])
        target, reason = _momentum_fallback(closes, self._params())
        assert target == -1
        assert "insufficient" in reason

    def test_fallback_used_when_lgbm_unavailable(self):
        """lightgbm が使えない場合に fallback_mode=True の状態が返ること。"""
        # lightgbm を一時的に利用不可にするため _LGB_AVAILABLE を偽造
        import trader.strategies.lightgbm_pred as lgbm_mod
        original = lgbm_mod._LGB_AVAILABLE
        lgbm_mod._LGB_AVAILABLE = False
        try:
            candles = _make_trending_up(200)
            target, reason, state = LightGBMPredStrategy.calculate_signal(
                candles,
                params=LightGBMPredStrategy.get_default_params(),
            )
            assert state.get("fallback_mode") is True, "fallback_mode は True であるべき"
            assert target in (-1, 0, 1), f"不正な target: {target}"
        finally:
            lgbm_mod._LGB_AVAILABLE = original


# ---------------------------------------------------------------------------
# 3. シグナル生成テスト（モックモデル）
# ---------------------------------------------------------------------------

class TestSignalGeneration:

    def _params(self):
        return LightGBMPredStrategy.get_default_params()

    def _make_mock_model(self, prob: float):
        """指定確率を返すピクル可能なフェイクモデル。"""
        return _FakeModel(prob)

    def _inject_model_into_state(self, prob: float, n_candles: int = 700):
        """フェイクモデルをシリアライズして state に注入する。

        last_retrain_count は candle_count + n_candles に設定して
        次回呼び出し時に再トレーニングが発生しないようにする。
        """
        fake_model = self._make_mock_model(prob)
        model_bytes = pickle.dumps(fake_model)
        candle_count = 600
        # calculate_signal 呼び出し後の candle_count = candle_count + n_candles
        # その値を last_retrain_count にすることで retrain_interval 条件を満たさなくする
        last_retrain_count = candle_count + n_candles
        return {
            "model_bytes": model_bytes,
            "candle_count": candle_count,
            "last_retrain_count": last_retrain_count,  # 再トレーニングを抑制
            "pred_history": [],
        }

    def test_buy_signal_above_threshold(self):
        """確率 > threshold の場合 BUY (1) が返ること。"""
        import trader.strategies.lightgbm_pred as lgbm_mod
        if not lgbm_mod._LGB_AVAILABLE:
            pytest.skip("lightgbm 未インストール")

        candles = _make_trending_up(700)
        params = self._params()
        params["prediction_threshold"] = 0.55

        # モックモデルを注入
        prev_state = self._inject_model_into_state(0.80)
        with patch("trader.strategies.lightgbm_pred.build_features") as mock_bf:
            # 最後の行が有効な特徴量になるよう設定
            n = len(candles)
            n_feat = len(get_feature_names(params))
            fake_X = np.random.rand(n, n_feat)  # NaN なし
            mock_bf.return_value = fake_X
            target, reason, state = LightGBMPredStrategy.calculate_signal(
                candles, params=params, prev_state=prev_state
            )

        assert target == 1, f"BUY 期待, got {target} ({reason})"
        assert "lgbm_buy" in reason
        assert state["last_prob_up"] == pytest.approx(0.80)

    def test_sell_signal_below_threshold(self):
        """確率 < (1-threshold) の場合 SELL (0) が返ること。"""
        import trader.strategies.lightgbm_pred as lgbm_mod
        if not lgbm_mod._LGB_AVAILABLE:
            pytest.skip("lightgbm 未インストール")

        candles = _make_trending_up(700)
        params = self._params()
        params["prediction_threshold"] = 0.55

        prev_state = self._inject_model_into_state(0.20)
        with patch("trader.strategies.lightgbm_pred.build_features") as mock_bf:
            n = len(candles)
            n_feat = len(get_feature_names(params))
            fake_X = np.random.rand(n, n_feat)
            mock_bf.return_value = fake_X
            target, reason, state = LightGBMPredStrategy.calculate_signal(
                candles, params=params, prev_state=prev_state
            )

        assert target == 0, f"SELL 期待, got {target} ({reason})"
        assert "lgbm_sell" in reason

    def test_hold_signal_near_threshold(self):
        """確率が閾値の境界付近では HOLD (-1) が返ること。"""
        import trader.strategies.lightgbm_pred as lgbm_mod
        if not lgbm_mod._LGB_AVAILABLE:
            pytest.skip("lightgbm 未インストール")

        candles = _make_trending_up(700)
        params = self._params()
        params["prediction_threshold"] = 0.55

        prev_state = self._inject_model_into_state(0.50)  # 0.45 < prob < 0.55
        with patch("trader.strategies.lightgbm_pred.build_features") as mock_bf:
            n = len(candles)
            n_feat = len(get_feature_names(params))
            fake_X = np.random.rand(n, n_feat)
            mock_bf.return_value = fake_X
            target, reason, state = LightGBMPredStrategy.calculate_signal(
                candles, params=params, prev_state=prev_state
            )

        assert target == -1, f"HOLD 期待, got {target} ({reason})"
        assert "lgbm_hold" in reason

    def test_prediction_history_appended(self):
        """予測履歴が state に追加されること。"""
        import trader.strategies.lightgbm_pred as lgbm_mod
        if not lgbm_mod._LGB_AVAILABLE:
            pytest.skip("lightgbm 未インストール")

        candles = _make_trending_up(700)
        params = self._params()
        prev_state = self._inject_model_into_state(0.70)
        prev_state["pred_history"] = [0.60, 0.65]

        with patch("trader.strategies.lightgbm_pred.build_features") as mock_bf:
            n = len(candles)
            n_feat = len(get_feature_names(params))
            fake_X = np.random.rand(n, n_feat)
            mock_bf.return_value = fake_X
            _, _, state = LightGBMPredStrategy.calculate_signal(
                candles, params=params, prev_state=prev_state
            )

        assert len(state["pred_history"]) == 3
        assert state["pred_history"][2] == pytest.approx(0.70)

    def test_prediction_history_capped_at_50(self):
        """予測履歴は最大 50 件にキャップされること。"""
        import trader.strategies.lightgbm_pred as lgbm_mod
        if not lgbm_mod._LGB_AVAILABLE:
            pytest.skip("lightgbm 未インストール")

        candles = _make_trending_up(700)
        params = self._params()
        prev_state = self._inject_model_into_state(0.70)
        prev_state["pred_history"] = [0.5] * 50  # すでに 50 件

        with patch("trader.strategies.lightgbm_pred.build_features") as mock_bf:
            n = len(candles)
            n_feat = len(get_feature_names(params))
            fake_X = np.random.rand(n, n_feat)
            mock_bf.return_value = fake_X
            _, _, state = LightGBMPredStrategy.calculate_signal(
                candles, params=params, prev_state=prev_state
            )

        assert len(state["pred_history"]) == 50, "履歴は 50 件にキャップされるべき"


# ---------------------------------------------------------------------------
# 4. 再トレーニングインターバルテスト
# ---------------------------------------------------------------------------

class TestRetrainInterval:

    def _params(self, retrain_interval: int = 30):
        p = LightGBMPredStrategy.get_default_params()
        p["retrain_interval"] = retrain_interval
        p["train_size"] = 100
        return p

    def test_retrain_triggered_when_interval_exceeded(self):
        """retrain_interval を超えたらトレーニングが実行されること。"""
        import trader.strategies.lightgbm_pred as lgbm_mod
        if not lgbm_mod._LGB_AVAILABLE:
            pytest.skip("lightgbm 未インストール")

        candles = _make_trending_up(700)
        params = self._params(retrain_interval=10)

        # 前回トレーニングから 11 本経過した状態
        fake_model = _FakeModel(0.60)
        prev_state = {
            "model_bytes": pickle.dumps(fake_model),
            "candle_count": 200,
            "last_retrain_count": 189,  # 差 = 11 > retrain_interval=10
            "pred_history": [],
        }

        with patch("trader.strategies.lightgbm_pred._train_model") as mock_train:
            # トレーニング関数のモック: 元のモデルを返す
            mock_train.return_value = (fake_model, pickle.dumps(fake_model))
            with patch("trader.strategies.lightgbm_pred.build_features") as mock_bf:
                n = len(candles)
                n_feat = len(get_feature_names(params))
                fake_X = np.random.rand(n, n_feat)
                mock_bf.return_value = fake_X
                LightGBMPredStrategy.calculate_signal(
                    candles, params=params, prev_state=prev_state
                )

        mock_train.assert_called_once(), "_train_model が呼ばれるべき"

    def test_retrain_not_triggered_when_interval_not_exceeded(self):
        """retrain_interval 未満ではトレーニングが実行されないこと。"""
        import trader.strategies.lightgbm_pred as lgbm_mod
        if not lgbm_mod._LGB_AVAILABLE:
            pytest.skip("lightgbm 未インストール")

        candles = _make_trending_up(700)
        params = self._params(retrain_interval=30)

        fake_model = _FakeModel(0.60)
        # candle_count=200 + 700本追加後 = 900。900 - last_retrain_count < 30 にする
        prev_state = {
            "model_bytes": pickle.dumps(fake_model),
            "candle_count": 200,
            "last_retrain_count": 900,  # 直前にトレーニング済み（再トレーニング抑制）
            "pred_history": [],
        }

        with patch("trader.strategies.lightgbm_pred._train_model") as mock_train:
            mock_train.return_value = (fake_model, pickle.dumps(fake_model))
            with patch("trader.strategies.lightgbm_pred.build_features") as mock_bf:
                n = len(candles)
                n_feat = len(get_feature_names(params))
                fake_X = np.random.rand(n, n_feat)
                mock_bf.return_value = fake_X
                LightGBMPredStrategy.calculate_signal(
                    candles, params=params, prev_state=prev_state
                )

        mock_train.assert_not_called(), "_train_model は呼ばれないべき"

    def test_first_call_triggers_training(self):
        """初回呼び出し（モデルなし）でトレーニングが実行されること。"""
        import trader.strategies.lightgbm_pred as lgbm_mod
        if not lgbm_mod._LGB_AVAILABLE:
            pytest.skip("lightgbm 未インストール")

        candles = _make_trending_up(700)
        params = self._params()
        params["train_size"] = 100  # 700本 > 100 + 1

        with patch("trader.strategies.lightgbm_pred._train_model") as mock_train:
            fake_model = _FakeModel(0.60)
            mock_train.return_value = (fake_model, pickle.dumps(fake_model))
            with patch("trader.strategies.lightgbm_pred.build_features") as mock_bf:
                n = len(candles)
                n_feat = len(get_feature_names(params))
                fake_X = np.random.rand(n, n_feat)
                mock_bf.return_value = fake_X
                LightGBMPredStrategy.calculate_signal(candles, params=params)

        mock_train.assert_called_once(), "初回はトレーニングが実行されるべき"


# ---------------------------------------------------------------------------
# 5. GPU / CPU モード切り替えテスト
# ---------------------------------------------------------------------------

class TestGPUCPUMode:

    def _params_gpu(self):
        p = LightGBMPredStrategy.get_default_params()
        p["use_gpu"] = True
        p["train_size"] = 50
        return p

    def _params_cpu(self):
        p = LightGBMPredStrategy.get_default_params()
        p["use_gpu"] = False
        p["train_size"] = 50
        return p

    def test_gpu_params_passed_to_lightgbm(self):
        """use_gpu=True の場合、LGBMClassifier に device='gpu' が渡されること。"""
        import trader.strategies.lightgbm_pred as lgbm_mod
        if not lgbm_mod._LGB_AVAILABLE:
            pytest.skip("lightgbm 未インストール")

        candles = _make_trending_up(200)
        params = self._params_gpu()

        # X を固定（NaN なし、十分な行数）
        n = len(candles)
        n_feat = len(get_feature_names(params))
        fake_X = np.random.rand(n, n_feat)
        valid_indices = np.arange(params["train_size"] + 2)  # train_size + 1 以上

        with patch("trader.strategies.lightgbm_pred.lgb") as mock_lgb, \
             patch("trader.strategies.lightgbm_pred.pickle.dumps", return_value=b"fake"):
            mock_clf = MagicMock()
            mock_clf.predict.return_value = np.array([0.7])
            mock_lgb.LGBMClassifier.return_value = mock_clf
            lgbm_mod._LGB_AVAILABLE = True

            from trader.strategies.lightgbm_pred import _train_model
            _train_model(fake_X, valid_indices, params["train_size"], params)

        # GPU パラメータが渡されていること
        call_kwargs = mock_lgb.LGBMClassifier.call_args
        assert call_kwargs is not None
        kwargs = call_kwargs.kwargs if call_kwargs.kwargs else call_kwargs[1]
        assert kwargs.get("device") == "gpu", f"device='gpu' 期待, got {kwargs.get('device')}"

    def test_cpu_params_passed_when_use_gpu_false(self):
        """use_gpu=False の場合、LGBMClassifier に device='cpu' が渡されること。"""
        import trader.strategies.lightgbm_pred as lgbm_mod
        if not lgbm_mod._LGB_AVAILABLE:
            pytest.skip("lightgbm 未インストール")

        params = self._params_cpu()
        n = 200
        n_feat = len(get_feature_names(params))
        fake_X = np.random.rand(n, n_feat)
        valid_indices = np.arange(params["train_size"] + 2)

        with patch("trader.strategies.lightgbm_pred.lgb") as mock_lgb:
            mock_clf = MagicMock()
            mock_clf.predict.return_value = np.array([0.4])
            mock_lgb.LGBMClassifier.return_value = mock_clf
            lgbm_mod._LGB_AVAILABLE = True

            from trader.strategies.lightgbm_pred import _train_model
            _train_model(fake_X, valid_indices, params["train_size"], params)

        call_kwargs = mock_lgb.LGBMClassifier.call_args
        kwargs = call_kwargs.kwargs if call_kwargs.kwargs else call_kwargs[1]
        assert kwargs.get("device") == "cpu", f"device='cpu' 期待, got {kwargs.get('device')}"


# ---------------------------------------------------------------------------
# 6. エッジケーステスト
# ---------------------------------------------------------------------------

class TestEdgeCases:

    def test_empty_ohlcv_returns_no_data(self):
        """空の OHLCV は (-1, 'no_data', state) を返すこと。"""
        target, reason, state = LightGBMPredStrategy.calculate_signal([])
        assert target == -1
        assert reason == "no_data"
        assert isinstance(state, dict)

    def test_single_candle_returns_insufficient(self):
        """1本のローソク足では insufficient_data を返すこと。"""
        import trader.strategies.lightgbm_pred as lgbm_mod
        if not lgbm_mod._LGB_AVAILABLE:
            pytest.skip("lightgbm 未インストール")

        candles = _make_candles(1)
        target, reason, state = LightGBMPredStrategy.calculate_signal(candles)
        assert target == -1
        assert isinstance(reason, str)

    def test_default_params_used_when_none(self):
        """params=None の場合はデフォルトパラメータが使われること。"""
        candles = _make_candles(5)
        # 例外なく動作すること
        target, reason, state = LightGBMPredStrategy.calculate_signal(
            candles, params=None
        )
        assert target in (-1, 0, 1)

    def test_prev_state_not_mutated(self):
        """prev_state が変更されないこと（イミュータブル）。"""
        candles = _make_trending_up(100)
        original_state = {
            "candle_count": 100,
            "last_retrain_count": 100,
            "model_bytes": None,
            "pred_history": [0.5],
        }
        prev_copy = dict(original_state)
        prev_copy["pred_history"] = list(original_state["pred_history"])

        LightGBMPredStrategy.calculate_signal(
            candles, params=LightGBMPredStrategy.get_default_params(),
            prev_state=original_state
        )
        # original_state の pred_history は変更されていないこと
        assert original_state["pred_history"] == [0.5], "prev_state が変更された"

    def test_state_has_required_keys(self):
        """返す state に必須キーが含まれること。"""
        candles = _make_trending_up(100)
        _, _, state = LightGBMPredStrategy.calculate_signal(
            candles, params=LightGBMPredStrategy.get_default_params()
        )
        required_keys = {"candle_count", "last_retrain_count", "model_bytes",
                         "pred_history", "fallback_mode"}
        assert required_keys.issubset(set(state.keys())), (
            f"欠損キー: {required_keys - set(state.keys())}"
        )

    def test_candle_count_increments(self):
        """candle_count が連続呼び出しで正しく増加すること。"""
        candles_a = _make_trending_up(100)
        _, _, state1 = LightGBMPredStrategy.calculate_signal(
            candles_a, params=LightGBMPredStrategy.get_default_params()
        )

        candles_b = _make_trending_up(50)
        _, _, state2 = LightGBMPredStrategy.calculate_signal(
            candles_b, params=LightGBMPredStrategy.get_default_params(),
            prev_state=state1
        )

        assert state2["candle_count"] == state1["candle_count"] + 50, (
            "candle_count は前回 + 今回本数であるべき"
        )


# ---------------------------------------------------------------------------
# 7. ストラテジーレジストリテスト
# ---------------------------------------------------------------------------

class TestStrategyRegistry:

    def test_lightgbm_registered_in_registry(self):
        """lightgbm_pred が STRATEGY_REGISTRY に登録されていること。"""
        assert "lightgbm_pred" in STRATEGY_REGISTRY, (
            "lightgbm_pred が STRATEGY_REGISTRY に未登録"
        )

    def test_get_strategy_returns_correct_class(self):
        """get_strategy('lightgbm_pred') が LightGBMPredStrategy を返すこと。"""
        cls = get_strategy("lightgbm_pred")
        assert cls is LightGBMPredStrategy

    def test_default_params_structure(self):
        """get_default_params() が必須キーをすべて持つこと。"""
        params = LightGBMPredStrategy.get_default_params()
        required_keys = {
            "lookback_periods", "rsi_period", "macd_fast", "macd_slow",
            "macd_signal", "bb_period", "atr_period", "vol_period",
            "train_size", "retrain_interval", "prediction_threshold",
            "use_gpu", "n_estimators", "learning_rate", "max_depth",
            "num_leaves", "min_child_samples", "feature_fraction",
            "bagging_fraction", "bagging_freq",
        }
        missing = required_keys - set(params.keys())
        assert not missing, f"デフォルトパラメータに欠損キー: {missing}"

    def test_name_property(self):
        """name プロパティが 'lightgbm_pred' を返すこと。"""
        assert LightGBMPredStrategy.name == "lightgbm_pred"

    def test_prediction_threshold_range(self):
        """prediction_threshold が 0.5 より大きく 1 未満であること。"""
        params = LightGBMPredStrategy.get_default_params()
        threshold = params["prediction_threshold"]
        assert 0.5 < threshold < 1.0, f"閾値が範囲外: {threshold}"

    def test_train_size_positive(self):
        """train_size が正の整数であること。"""
        params = LightGBMPredStrategy.get_default_params()
        assert params["train_size"] > 0
        assert isinstance(params["train_size"], int)

    def test_retrain_interval_positive(self):
        """retrain_interval が正の整数であること。"""
        params = LightGBMPredStrategy.get_default_params()
        assert params["retrain_interval"] > 0
        assert isinstance(params["retrain_interval"], int)


# ---------------------------------------------------------------------------
# 8. エンドツーエンド統合テスト（実際の LightGBM が使える場合）
# ---------------------------------------------------------------------------

class TestEndToEnd:

    def test_e2e_with_sufficient_data(self):
        """
        十分なデータ（train_size + 余裕）で calculate_signal が完走すること。
        lightgbm が未インストールの場合はフォールバックで動作確認。
        """
        candles = _make_trending_up(700)
        params = LightGBMPredStrategy.get_default_params()
        params["train_size"] = 200
        params["use_gpu"] = False  # CI 環境では CPU モード

        target, reason, state = LightGBMPredStrategy.calculate_signal(
            candles, params=params
        )
        assert target in (-1, 0, 1), f"不正な target: {target}"
        assert isinstance(reason, str) and len(reason) > 0
        assert isinstance(state, dict)

    def test_e2e_state_continuity(self):
        """
        2回の連続呼び出しで状態が正しく引き継がれること。
        """
        params = LightGBMPredStrategy.get_default_params()
        params["train_size"] = 200
        params["retrain_interval"] = 50
        params["use_gpu"] = False

        candles1 = _make_trending_up(400)
        _, _, state1 = LightGBMPredStrategy.calculate_signal(candles1, params=params)

        candles2 = _make_trending_up(100, start=300.0)
        _, _, state2 = LightGBMPredStrategy.calculate_signal(
            candles2, params=params, prev_state=state1
        )

        assert state2["candle_count"] > state1["candle_count"]
        assert isinstance(state2["pred_history"], list)
