"""BTC日次データでLSTMモデルをトレーニングするスクリプト。

使用データ: C:/ai-data/trader/data/Binance_BTCUSDT_d.csv
保存先: C:/ai-data/trader/models/lstm_btc.pt

実行:
    python scripts/train_lstm_btc.py
"""
from __future__ import annotations

import csv
import logging
from pathlib import Path

import numpy as np

# ロギング設定
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def load_btc_csv(csv_path: Path):
    """Binance CSVからOHLCVデータを読み込む。

    フォーマット:
        Unix,Date,Symbol,Open,High,Low,Close,Volume BTC,Volume USDT,tradecount

    Returns
    -------
    closes, volumes, highs, lows, opens : np.ndarray (古い順)
    """
    rows = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        for i, row in enumerate(reader):
            if i == 0:
                # CryptoDataDownload URL行をスキップ
                if row[0].startswith("http"):
                    continue
                # ヘッダー行をスキップ
                if row[0].lower() in ("unix", "date"):
                    continue
            if len(row) < 7:
                continue
            try:
                unix = int(row[0])
                o = float(row[3])
                h = float(row[4])
                l = float(row[5])
                c = float(row[6])
                v = float(row[7])
                rows.append((unix, o, h, l, c, v))
            except (ValueError, IndexError):
                continue

    if not rows:
        raise ValueError(f"データが読み込めませんでした: {csv_path}")

    # Unixタイムスタンプで昇順ソート（古い→新しい）
    rows.sort(key=lambda r: r[0])

    closes = np.array([r[4] for r in rows], dtype=float)
    volumes = np.array([r[5] for r in rows], dtype=float)
    highs = np.array([r[2] for r in rows], dtype=float)
    lows = np.array([r[3] for r in rows], dtype=float)
    opens = np.array([r[1] for r in rows], dtype=float)

    return closes, volumes, highs, lows, opens


def main():
    csv_path = Path("C:/ai-data/trader/data/Binance_BTCUSDT_d.csv")
    model_save_path = Path("C:/ai-data/trader/models/lstm_btc.pt")

    logger.info("BTCUSDTデータを読み込み中: %s", csv_path)
    closes, volumes, highs, lows, opens = load_btc_csv(csv_path)
    logger.info("データ件数: %d 行", len(closes))
    logger.info("終値範囲: %.2f ~ %.2f", closes.min(), closes.max())

    # 特徴量構築
    from trader.models.lstm_predictor import LSTMPredictor, build_features

    logger.info("特徴量を構築中...")
    features = build_features(closes, volumes, highs, lows, opens)
    valid_mask = ~np.any(np.isnan(features), axis=1)
    n_valid = int(np.sum(valid_mask))
    logger.info("有効サンプル数: %d / %d", n_valid, len(features))

    # LSTMPredictor（GPU自動検出）
    predictor = LSTMPredictor(
        device="auto",
        input_size=14,
        hidden_size=128,
        num_layers=2,
        dropout=0.3,
        seq_len=60,
    )
    logger.info("デバイス: %s", predictor.device)

    # トレーニング（20エポック）
    logger.info("トレーニング開始 (20エポック)...")
    history = predictor.train(
        features=features,
        epochs=20,
        batch_size=64,
        lr=0.001,
        val_split=0.2,
        patience=10,
    )

    logger.info(
        "トレーニング完了 — best_val_loss=%.4f at epoch=%d",
        history.best_val_loss,
        history.best_epoch + 1,
    )
    logger.info(
        "train_acc=%.4f val_acc=%.4f",
        history.train_accuracies[-1],
        history.val_accuracies[-1],
    )
    logger.info(
        "train_samples=%d val_samples=%d",
        history.n_train_samples,
        history.n_val_samples,
    )

    # モデル保存
    predictor.save(model_save_path)
    logger.info("モデルを保存しました: %s", model_save_path)

    # 推論テスト
    pred = predictor.predict(features)
    logger.info(
        "最新予測 — direction=%d probability=%.4f confidence=%s",
        pred.direction,
        pred.probability,
        pred.confidence,
    )

    return history, pred


if __name__ == "__main__":
    main()
