"""compute_risk_info_from_balance — メール本文「リスク情報: 取得中...」修正テスト。"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from trader.daily_report import compute_risk_info_from_balance


def _write_balance_csv(path: Path, totals: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["run_id", "timestamp", "USDT_total", "BTC_total", "USDT_free", "BTC_free"])
        for i, v in enumerate(totals):
            w.writerow([f"r{i}", 1700000000000 + i * 86400000, v, 0.0, v, 0.0])


class TestComputeRiskInfo:
    def test_returns_none_if_csv_absent(self, tmp_path: Path):
        assert compute_risk_info_from_balance(tmp_path, "BTCUSDT") is None

    def test_returns_none_if_too_few_snapshots(self, tmp_path: Path):
        _write_balance_csv(tmp_path / "live_balance_snapshots_history.csv", [10000, 10100])
        assert compute_risk_info_from_balance(tmp_path, "BTCUSDT") is None

    def test_computes_drawdown(self, tmp_path: Path):
        # peak 10500 → dip 9500 → 1000/10500 = -9.52%
        _write_balance_csv(
            tmp_path / "live_balance_snapshots_history.csv",
            [10000, 10500, 10200, 9800, 9500, 10000],
        )
        info = compute_risk_info_from_balance(tmp_path, "BTCUSDT")
        assert info is not None
        assert info["snapshot_count"] == 6
        assert -10 < info["max_drawdown_pct"] < -9  # 約 -9.52%
        assert info["current_balance"] == 10000

    def test_no_drawdown_returns_zero(self, tmp_path: Path):
        # 単調増加
        _write_balance_csv(
            tmp_path / "live_balance_snapshots_history.csv",
            [10000, 10100, 10200, 10300, 10400, 10500],
        )
        info = compute_risk_info_from_balance(tmp_path, "BTCUSDT")
        assert info is not None
        assert info["max_drawdown_pct"] == 0.0

    def test_skips_zero_total_rows(self, tmp_path: Path):
        # 0 行 (初期化前) は除外され、5 件未満なら None
        _write_balance_csv(
            tmp_path / "live_balance_snapshots_history.csv",
            [0, 0, 10000, 10100, 10200],
        )
        info = compute_risk_info_from_balance(tmp_path, "BTCUSDT")
        # 有効 3 件のみ → None
        assert info is None

    def test_handles_invalid_csv_gracefully(self, tmp_path: Path):
        path = tmp_path / "live_balance_snapshots_history.csv"
        path.write_text("garbage,data,no,header\n", encoding="utf-8")
        # 不正でも例外伝播しない
        assert compute_risk_info_from_balance(tmp_path, "BTCUSDT") is None

    def test_daily_loss_remaining_is_2pct_of_current(self, tmp_path: Path):
        _write_balance_csv(
            tmp_path / "live_balance_snapshots_history.csv",
            [10000] * 6,
        )
        info = compute_risk_info_from_balance(tmp_path, "BTCUSDT")
        assert info["daily_loss_remaining"] == 200  # 10000 * 0.02
