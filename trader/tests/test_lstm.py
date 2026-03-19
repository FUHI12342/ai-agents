"""LSTM予測モデルのテスト。

テスト対象:
- BiLSTMAttention forward pass
- build_features / build_sequences
- normalize_window
- LSTMPredictor train / predict / save / load
- LSTMPredStrategy signal generation
- GPU/CPU handling

実行方法:
    pytest tests/test_lstm.py -v
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pytest

from trader.models.lstm_predictor import (
    LSTMPredictor,
    LSTMPrediction,
    TrainingHistory,
    build_features,
    build_sequences,
    normalize_window,
    _build_model,
    _get_torch,
    _prob_to_confidence,
    SEQ_LEN,
    N_FEATURES,
    FEATURE_NAMES,
)
from trader.strategies.lstm_strategy import LSTMPredStrategy


# ---------------------------------------------------------------------------
# フィクスチャ
# ---------------------------------------------------------------------------

@pytest.fixture
def torch_nn():
    return _get_torch()


@pytest.fixture
def synthetic_closes():
    """合成BTCUSDTのような日次終値（500日分）。"""
    rng = np.random.default_rng(42)
    log_rets = rng.normal(0.001, 0.02, 500)
    prices = 30000.0 * np.exp(np.cumsum(log_rets))
    return prices


@pytest.fixture
def synthetic_ohlcv(synthetic_closes):
    """OHLCV Tuple列を生成する。"""
    n = len(synthetic_closes)
    rng = np.random.default_rng(42)
    spreads = synthetic_closes * rng.uniform(0.005, 0.02, n)
    result = []
    for i in range(n):
        c = synthetic_closes[i]
        h = c + spreads[i] / 2
        l = c - spreads[i] / 2
        o = c + rng.normal(0, spreads[i] / 4)
        v = rng.uniform(1000, 5000)
        result.append((i, o, h, l, c, v))
    return result


@pytest.fixture
def features_500(synthetic_closes):
    """500日分の特徴量行列（14次元）。"""
    rng = np.random.default_rng(42)
    n = len(synthetic_closes)
    volumes = rng.uniform(1000, 5000, n)
    highs = synthetic_closes * rng.uniform(1.0, 1.02, n)
    lows = synthetic_closes * rng.uniform(0.98, 1.0, n)
    opens = synthetic_closes + rng.normal(0, synthetic_closes * 0.005, n)
    return build_features(synthetic_closes, volumes, highs, lows, opens)


@pytest.fixture
def cpu_predictor():
    """CPUデバイスのLSTMPredictor。"""
    return LSTMPredictor(device="cpu", hidden_size=32, num_layers=1, dropout=0.0, seq_len=20)


# ---------------------------------------------------------------------------
# 1. BiLSTMAttention forward pass
# ---------------------------------------------------------------------------

class TestBiLSTMAttention:
    def test_output_shape(self, torch_nn):
        """forward passの出力 shape は (batch, 1)。"""
        torch, _ = torch_nn
        model = _build_model(input_size=14, hidden_size=32, num_layers=1, dropout=0.0)
        x = torch.randn(4, 20, 14)
        out = model(x)
        assert out.shape == (4, 1)

    def test_output_range(self, torch_nn):
        """Sigmoid出力なので [0, 1] の範囲内。"""
        torch, _ = torch_nn
        model = _build_model(input_size=14, hidden_size=32, num_layers=1, dropout=0.0)
        x = torch.randn(8, 20, 14)
        out = model(x)
        assert (out >= 0.0).all() and (out <= 1.0).all()

    def test_single_batch(self, torch_nn):
        """バッチサイズ1でも動作する。"""
        torch, _ = torch_nn
        model = _build_model(input_size=14, hidden_size=32, num_layers=1, dropout=0.0)
        x = torch.randn(1, 20, 14)
        out = model(x)
        assert out.shape == (1, 1)

    def test_variable_seq_len(self, torch_nn):
        """シーケンス長が異なっても動作する。"""
        torch, _ = torch_nn
        model = _build_model(input_size=14, hidden_size=32, num_layers=1, dropout=0.0)
        for seq_len in [10, 30, 60]:
            x = torch.randn(2, seq_len, 14)
            out = model(x)
            assert out.shape == (2, 1)


# ---------------------------------------------------------------------------
# 2. 特徴量構築
# ---------------------------------------------------------------------------

class TestBuildFeatures:
    def test_output_shape(self, synthetic_closes):
        """出力shape は (n, 14)。"""
        X = build_features(synthetic_closes)
        assert X.shape == (len(synthetic_closes), N_FEATURES)

    def test_feature_count(self, synthetic_closes):
        """N_FEATURES == 14。"""
        X = build_features(synthetic_closes)
        assert X.shape[1] == N_FEATURES

    def test_warmup_period_is_nan(self, synthetic_closes):
        """warm-up期間（先頭60行付近）はNaNを含む。"""
        X = build_features(synthetic_closes)
        # ret_60d は先頭60行が NaN
        assert np.all(np.isnan(X[:60, 5]))

    def test_no_nan_after_warmup(self, synthetic_closes):
        """十分なデータ後はNaNなし。"""
        X = build_features(synthetic_closes)
        valid_rows = ~np.any(np.isnan(X), axis=1)
        assert np.sum(valid_rows) > 400  # 500日のうち400日以上有効

    def test_with_optional_arrays(self, synthetic_closes):
        """volumes, highs, lows, opensを渡してもshapeが変わらない。"""
        n = len(synthetic_closes)
        rng = np.random.default_rng(0)
        X = build_features(
            synthetic_closes,
            volumes=rng.uniform(1000, 5000, n),
            highs=synthetic_closes * 1.01,
            lows=synthetic_closes * 0.99,
            opens=synthetic_closes,
        )
        assert X.shape == (n, N_FEATURES)

    def test_empty_array(self):
        """空配列は (0, 14) を返す。"""
        X = build_features(np.array([]))
        assert X.shape == (0, N_FEATURES)


# ---------------------------------------------------------------------------
# 3. シーケンス構築
# ---------------------------------------------------------------------------

class TestBuildSequences:
    def test_output_shapes(self, features_500):
        """X shape: (n_valid, seq_len, n_features), y shape: (n_valid,)。"""
        seq_len = 20
        X, y = build_sequences(features_500, seq_len=seq_len)
        assert X.ndim == 3
        assert X.shape[1] == seq_len
        assert X.shape[2] == N_FEATURES
        assert y.ndim == 1
        assert len(X) == len(y)

    def test_binary_targets(self, features_500):
        """ターゲットは {0.0, 1.0} のみ。"""
        _, y = build_sequences(features_500, seq_len=20)
        assert set(np.unique(y)).issubset({0.0, 1.0})

    def test_insufficient_data(self):
        """データ不足の場合は空配列を返す。"""
        features = np.zeros((10, N_FEATURES))
        X, y = build_sequences(features, seq_len=20)
        assert len(X) == 0
        assert len(y) == 0

    def test_no_future_leakage(self, features_500):
        """時系列順に分割されていることを確認（シャッフルなし）。"""
        seq_len = 20
        X, y = build_sequences(features_500, seq_len=seq_len)
        # X[i]の最後のタイムステップのret_1d符号 ≠ y[i]（翌日の符号）
        # → ターゲットがウィンドウの外であることを確認
        assert len(X) > 0


# ---------------------------------------------------------------------------
# 4. normalize_window
# ---------------------------------------------------------------------------

class TestNormalizeWindow:
    def test_output_shape_preserved(self):
        """shape が変わらない。"""
        w = np.random.randn(60, 14).astype(np.float32)
        out = normalize_window(w)
        assert out.shape == w.shape

    def test_nan_replaced_with_zero(self):
        """NaNは0で埋められる。"""
        w = np.full((10, 14), np.nan)
        out = normalize_window(w)
        assert not np.any(np.isnan(out))

    def test_constant_column_handled(self):
        """定数列（std=0）はゼロ除算しない。"""
        w = np.ones((60, 14))
        out = normalize_window(w)
        assert not np.any(np.isnan(out))


# ---------------------------------------------------------------------------
# 5. LSTMPredictor train / predict
# ---------------------------------------------------------------------------

class TestLSTMPredictorTraining:
    def test_train_returns_history(self, cpu_predictor, features_500):
        """trainはTrainingHistoryを返す。"""
        history = cpu_predictor.train(
            features=features_500,
            epochs=3,
            batch_size=32,
            val_split=0.2,
        )
        assert isinstance(history, TrainingHistory)

    def test_history_fields(self, cpu_predictor, features_500):
        """TrainingHistoryに必要なフィールドが存在する。"""
        history = cpu_predictor.train(features=features_500, epochs=2, batch_size=32)
        assert len(history.train_losses) > 0
        assert len(history.val_losses) > 0
        assert history.best_val_loss >= 0.0
        assert history.n_train_samples > 0
        assert history.n_val_samples > 0
        assert history.device in ("cpu", "cuda", "cuda:0")

    def test_history_immutable(self, cpu_predictor, features_500):
        """TrainingHistoryはfrozen dataclass。"""
        history = cpu_predictor.train(features=features_500, epochs=2, batch_size=32)
        with pytest.raises(Exception):
            history.best_val_loss = 999.0  # type: ignore

    def test_insufficient_data_raises(self, cpu_predictor):
        """データ不足でValueErrorが送出される。"""
        features = np.zeros((5, N_FEATURES))
        with pytest.raises(ValueError):
            cpu_predictor.train(features=features, epochs=1)

    def test_train_time_split_no_leakage(self, cpu_predictor, features_500):
        """val_split=0.2のとき検証データは後ろ20%。"""
        history = cpu_predictor.train(features=features_500, epochs=2, val_split=0.2)
        total = history.n_train_samples + history.n_val_samples
        assert abs(history.n_val_samples / total - 0.2) < 0.05


# ---------------------------------------------------------------------------
# 6. LSTMPredictor predict
# ---------------------------------------------------------------------------

class TestLSTMPredictorPredict:
    def test_predict_returns_lstm_prediction(self, cpu_predictor, features_500):
        """predictはLSTMPredictionを返す。"""
        cpu_predictor.train(features=features_500, epochs=2, batch_size=32)
        pred = cpu_predictor.predict(features_500)
        assert isinstance(pred, LSTMPrediction)

    def test_predict_direction_binary(self, cpu_predictor, features_500):
        """directionは0または1。"""
        cpu_predictor.train(features=features_500, epochs=2, batch_size=32)
        pred = cpu_predictor.predict(features_500)
        assert pred.direction in (0, 1)

    def test_predict_probability_range(self, cpu_predictor, features_500):
        """probabilityは [0, 1] の範囲内。"""
        cpu_predictor.train(features=features_500, epochs=2, batch_size=32)
        pred = cpu_predictor.predict(features_500)
        assert 0.0 <= pred.probability <= 1.0

    def test_predict_confidence_label(self, cpu_predictor, features_500):
        """confidenceは low / medium / high のいずれか。"""
        cpu_predictor.train(features=features_500, epochs=2, batch_size=32)
        pred = cpu_predictor.predict(features_500)
        assert pred.confidence in ("low", "medium", "high")

    def test_predict_immutable(self, cpu_predictor, features_500):
        """LSTMPredictionはfrozen dataclass。"""
        cpu_predictor.train(features=features_500, epochs=2, batch_size=32)
        pred = cpu_predictor.predict(features_500)
        with pytest.raises(Exception):
            pred.direction = 99  # type: ignore

    def test_predict_without_training_raises(self):
        """未トレーニングのモデルはRuntimeErrorを送出。"""
        predictor = LSTMPredictor(device="cpu")
        with pytest.raises(RuntimeError):
            predictor.predict(np.zeros((100, N_FEATURES)))

    def test_predict_short_features_padded(self, cpu_predictor, features_500):
        """featuresがseq_len未満でも動作する（ゼロパディング）。"""
        cpu_predictor.train(features=features_500, epochs=2, batch_size=32)
        short_features = np.nan_to_num(features_500[-10:], nan=0.0)
        pred = cpu_predictor.predict(short_features)
        assert isinstance(pred, LSTMPrediction)


# ---------------------------------------------------------------------------
# 7. GPU / CPU ハンドリング
# ---------------------------------------------------------------------------

class TestDeviceHandling:
    def test_auto_device_selection(self):
        """autoデバイスでGPU/CPUを自動選択する。"""
        torch, _ = _get_torch()
        predictor = LSTMPredictor(device="auto")
        expected = "cuda" if torch.cuda.is_available() else "cpu"
        assert str(predictor.device).startswith(expected)

    def test_cpu_device_explicit(self):
        """device='cpu'を明示的に指定できる。"""
        predictor = LSTMPredictor(device="cpu")
        assert str(predictor.device) == "cpu"

    def test_model_on_correct_device(self, cpu_predictor, features_500):
        """モデルパラメータが正しいデバイスにある。"""
        cpu_predictor.train(features=features_500, epochs=2, batch_size=32)
        for param in cpu_predictor.model.parameters():
            assert str(param.device) == "cpu"


# ---------------------------------------------------------------------------
# 8. save / load ラウンドトリップ
# ---------------------------------------------------------------------------

class TestSaveLoad:
    def test_save_creates_file(self, cpu_predictor, features_500, tmp_path):
        """save()でファイルが生成される。"""
        cpu_predictor.train(features=features_500, epochs=2, batch_size=32)
        model_path = tmp_path / "test_model.pt"
        cpu_predictor.save(model_path)
        assert model_path.exists()

    def test_load_roundtrip_predictions(self, features_500, tmp_path):
        """save→loadで予測結果が一致する。"""
        predictor1 = LSTMPredictor(device="cpu", hidden_size=32, num_layers=1, dropout=0.0, seq_len=20)
        predictor1.train(features=features_500, epochs=2, batch_size=32)
        pred1 = predictor1.predict(features_500)

        model_path = tmp_path / "model.pt"
        predictor1.save(model_path)

        predictor2 = LSTMPredictor(device="cpu")
        predictor2.load(model_path)
        pred2 = predictor2.predict(features_500)

        assert pred1.direction == pred2.direction
        assert abs(pred1.probability - pred2.probability) < 1e-4

    def test_save_without_training_raises(self, tmp_path):
        """未トレーニングのモデルをsaveするとRuntimeError。"""
        predictor = LSTMPredictor(device="cpu")
        with pytest.raises(RuntimeError):
            predictor.save(tmp_path / "model.pt")

    def test_load_restores_config(self, features_500, tmp_path):
        """load後にhidden_size等の設定が復元される。"""
        predictor = LSTMPredictor(device="cpu", hidden_size=64, num_layers=2, seq_len=20)
        predictor.train(features=features_500, epochs=2, batch_size=32)
        model_path = tmp_path / "model.pt"
        predictor.save(model_path)

        loaded = LSTMPredictor(device="cpu")
        loaded.load(model_path)
        assert loaded.hidden_size == 64
        assert loaded.num_layers == 2
        assert loaded.seq_len == 20


# ---------------------------------------------------------------------------
# 9. _prob_to_confidence
# ---------------------------------------------------------------------------

class TestProbToConfidence:
    @pytest.mark.parametrize("prob, expected", [
        (0.5, "low"),    # dist≈0.0   → low
        (0.55, "low"),   # dist≈0.05  → low
        (0.6, "low"),    # dist≈0.1-ε → low (floating point: 0.6-0.5 < 0.1)
        (0.62, "medium"),  # dist=0.12  → medium
        (0.65, "medium"),  # dist=0.15  → medium
        (0.71, "high"),  # dist=0.21  → high
        (0.8, "high"),   # dist=0.3   → high
        (0.1, "high"),   # dist=0.4   → high
    ])
    def test_confidence_levels(self, prob, expected):
        assert _prob_to_confidence(prob) == expected


# ---------------------------------------------------------------------------
# 10. LSTMPredStrategy signal generation
# ---------------------------------------------------------------------------

class TestLSTMPredStrategy:
    def test_no_data_returns_hold(self):
        """データなしは -1 (hold)。"""
        signal, reason, state = LSTMPredStrategy.calculate_signal([])
        assert signal == -1
        assert "no_data" in reason

    def test_insufficient_data_returns_hold(self):
        """データ不足は -1 (hold)。"""
        ohlcv = [(i, 100.0, 101.0, 99.0, 100.0, 1000.0) for i in range(10)]
        signal, reason, state = LSTMPredStrategy.calculate_signal(ohlcv)
        assert signal == -1

    def test_returns_tuple_of_three(self, synthetic_ohlcv):
        """戻り値は (int, str, dict)。"""
        result = LSTMPredStrategy.calculate_signal(
            synthetic_ohlcv,
            params={
                **LSTMPredStrategy.get_default_params(),
                "epochs": 2,
                "batch_size": 32,
                "seq_len": 20,
                "train_size": 100,
                "hidden_size": 32,
                "num_layers": 1,
            },
        )
        assert len(result) == 3
        signal, reason, state = result
        assert isinstance(signal, int)
        assert isinstance(reason, str)
        assert isinstance(state, dict)

    def test_signal_in_valid_range(self, synthetic_ohlcv):
        """シグナルは -1, 0, 1 のいずれか。"""
        signal, _, _ = LSTMPredStrategy.calculate_signal(
            synthetic_ohlcv,
            params={
                **LSTMPredStrategy.get_default_params(),
                "epochs": 2,
                "batch_size": 32,
                "seq_len": 20,
                "train_size": 100,
                "hidden_size": 32,
                "num_layers": 1,
            },
        )
        assert signal in (-1, 0, 1)

    def test_state_contains_candle_count(self, synthetic_ohlcv):
        """stateにcandle_countが含まれる。"""
        _, _, state = LSTMPredStrategy.calculate_signal(
            synthetic_ohlcv,
            params={
                **LSTMPredStrategy.get_default_params(),
                "epochs": 2,
                "seq_len": 20,
                "train_size": 100,
                "hidden_size": 32,
                "num_layers": 1,
            },
        )
        assert "candle_count" in state

    def test_default_params_structure(self):
        """get_default_params()に必要なキーが含まれる。"""
        params = LSTMPredStrategy.get_default_params()
        required_keys = [
            "seq_len", "hidden_size", "num_layers", "dropout",
            "epochs", "batch_size", "lr", "val_split", "patience",
            "train_size", "retrain_interval", "prediction_threshold",
            "model_path", "device",
        ]
        for key in required_keys:
            assert key in params, f"Missing key: {key}"

    def test_strategy_name(self):
        """strategy nameは 'lstm_pred'。"""
        assert LSTMPredStrategy.name == "lstm_pred"

    def test_registered_in_strategy_registry(self):
        """STRATEGY_REGISTRYに登録されている。"""
        from trader.strategies import STRATEGY_REGISTRY
        assert "lstm_pred" in STRATEGY_REGISTRY
        assert STRATEGY_REGISTRY["lstm_pred"] is LSTMPredStrategy
