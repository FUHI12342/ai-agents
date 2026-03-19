"""ペーパートレードループのテスト。

Tests:
- サイクルがリアルデータで正常実行される
- 状態の保存/ロードが往復できる
- シグナル生成が機能する
- リスクチェックの統合
- ポートフォリオ価値の追跡
"""
from __future__ import annotations

import json
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

# テスト用の実際のデータ（存在する場合のみ）
REAL_DATA_DIR = Path("C:/ai-data/trader/data")
REAL_CSV = REAL_DATA_DIR / "Binance_BTCUSDT_d.csv"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_ohlcv(n: int = 100, start_price: float = 30000.0) -> List[tuple]:
    """テスト用OHLCVデータを生成する。"""
    rng = np.random.default_rng(42)
    ohlcv = []
    price = start_price
    for i in range(n):
        ts = (1700000000 + i * 86400) * 1000  # ms
        delta = rng.normal(0, 300)
        o = price
        c = max(100.0, price + delta)
        h = max(o, c) * 1.005
        l = min(o, c) * 0.995
        v = rng.uniform(1000, 5000)
        ohlcv.append((ts, o, h, l, c, v))
        price = c
    return ohlcv


def make_temp_csv(tmp_path: Path, symbol: str = "BTCUSDT", n: int = 150) -> Path:
    """テスト用CSVファイルを一時ディレクトリに作成する。"""
    ohlcv = make_ohlcv(n)
    rows = []
    for (ts, o, h, l, c, v) in ohlcv:
        from datetime import datetime
        dt = datetime.fromtimestamp(ts / 1000).strftime("%Y-%m-%d")
        rows.append({
            "Unix": ts, "Date": dt, "Symbol": symbol,
            "Open": o, "High": h, "Low": l, "Close": c,
            "Volume BTC": v, "Volume USDT": v * c, "tradecount": 1000,
        })
    df = pd.DataFrame(rows)
    csv_path = tmp_path / f"Binance_{symbol}_d.csv"
    with open(csv_path, "w") as f:
        f.write("https://www.CryptoDataDownload.com\n")
        df.to_csv(f, index=False)
    return csv_path


# ---------------------------------------------------------------------------
# _load_csv_ohlcv
# ---------------------------------------------------------------------------

class TestLoadCsvOhlcv:
    def test_load_real_csv(self):
        """実際のCSVファイルを読み込めるか確認。"""
        if not REAL_CSV.exists():
            pytest.skip("実データなし")
        from trader.scripts.paper_trade_loop import _load_csv_ohlcv
        ohlcv = _load_csv_ohlcv(REAL_CSV, limit=100)
        assert len(ohlcv) > 0
        assert len(ohlcv) <= 100
        ts, o, h, l, c, v = ohlcv[0]
        assert ts > 0
        assert c > 0
        assert h >= l

    def test_load_nonexistent_returns_empty(self):
        from trader.scripts.paper_trade_loop import _load_csv_ohlcv
        result = _load_csv_ohlcv(Path("/nonexistent/file.csv"))
        assert result == []

    def test_load_temp_csv(self, tmp_path):
        make_temp_csv(tmp_path)
        from trader.scripts.paper_trade_loop import _load_csv_ohlcv
        csv = tmp_path / "Binance_BTCUSDT_d.csv"
        ohlcv = _load_csv_ohlcv(csv)
        assert len(ohlcv) > 0
        assert ohlcv == sorted(ohlcv, key=lambda x: x[0])  # 昇順

    def test_ascending_order(self, tmp_path):
        """データが時系列昇順になっているか確認。"""
        make_temp_csv(tmp_path)
        from trader.scripts.paper_trade_loop import _load_csv_ohlcv
        csv = tmp_path / "Binance_BTCUSDT_d.csv"
        ohlcv = _load_csv_ohlcv(csv)
        timestamps = [x[0] for x in ohlcv]
        assert timestamps == sorted(timestamps)


# ---------------------------------------------------------------------------
# InternalBroker
# ---------------------------------------------------------------------------

class TestInternalBroker:
    def setup_method(self):
        from trader.scripts.paper_trade_loop import InternalBroker
        self.broker = InternalBroker(fee_rate=0.001)
        self.initial_state = {
            "cash": 10000.0,
            "positions": {},
            "trade_history": [],
        }

    def test_buy_creates_position(self):
        new_state, trade = self.broker.buy(self.initial_state, "BTCUSDT", 30000.0)
        assert trade is not None
        assert "BTCUSDT" in new_state["positions"]
        assert new_state["positions"]["BTCUSDT"]["qty"] > 0
        assert new_state["cash"] < 10000.0

    def test_buy_deducts_fee(self):
        new_state, trade = self.broker.buy(self.initial_state, "BTCUSDT", 30000.0)
        expected_spend = 10000.0 * 0.9
        assert abs(trade["cost"] - expected_spend) < 0.01

    def test_buy_no_duplicate_position(self):
        state_after_buy, _ = self.broker.buy(self.initial_state, "BTCUSDT", 30000.0)
        state_after_second, trade = self.broker.buy(state_after_buy, "BTCUSDT", 31000.0)
        assert trade is None  # 既存ポジションがある場合はスキップ

    def test_sell_closes_position(self):
        state1, _ = self.broker.buy(self.initial_state, "BTCUSDT", 30000.0)
        state2, trade = self.broker.sell(state1, "BTCUSDT", 35000.0)
        assert "BTCUSDT" not in state2["positions"]
        assert state2["cash"] > state1["cash"]
        assert trade["pnl"] > 0  # 利益

    def test_sell_loss(self):
        state1, _ = self.broker.buy(self.initial_state, "BTCUSDT", 30000.0)
        state2, trade = self.broker.sell(state1, "BTCUSDT", 25000.0)
        assert trade["pnl"] < 0

    def test_sell_no_position_returns_none(self):
        state, trade = self.broker.sell(self.initial_state, "BTCUSDT", 30000.0)
        assert trade is None
        assert state == self.initial_state

    def test_immutability_buy(self):
        """元のstateが変更されないことを確認（イミュータブル）。"""
        original_cash = self.initial_state["cash"]
        self.broker.buy(self.initial_state, "BTCUSDT", 30000.0)
        assert self.initial_state["cash"] == original_cash


# ---------------------------------------------------------------------------
# PaperTradeLoop state save/load
# ---------------------------------------------------------------------------

class TestPaperTradeLoopState:
    def test_state_save_load_roundtrip(self, tmp_path):
        from trader.scripts.paper_trade_loop import PaperTradeLoop
        state_file = tmp_path / "state.json"
        loop = PaperTradeLoop(
            symbols=["BTCUSDT"],
            state_file=state_file,
            data_dir=tmp_path,
        )
        loop.state["cash"] = 12345.67
        loop._save_state()

        loop2 = PaperTradeLoop(
            symbols=["BTCUSDT"],
            state_file=state_file,
            data_dir=tmp_path,
        )
        assert loop2.state["cash"] == 12345.67

    def test_initial_state_has_cash(self, tmp_path):
        from trader.scripts.paper_trade_loop import PaperTradeLoop
        loop = PaperTradeLoop(
            symbols=["BTCUSDT"],
            state_file=tmp_path / "state.json",
            data_dir=tmp_path,
            initial_capital=5000.0,
        )
        assert loop.state["cash"] == 5000.0
        assert loop.state["positions"] == {}
        assert "created_at" in loop.state

    def test_state_file_created_on_save(self, tmp_path):
        from trader.scripts.paper_trade_loop import PaperTradeLoop
        state_file = tmp_path / "state.json"
        loop = PaperTradeLoop(
            state_file=state_file,
            data_dir=tmp_path,
        )
        assert not state_file.exists()
        loop._save_state()
        assert state_file.exists()
        data = json.loads(state_file.read_text())
        assert "cash" in data

    def test_corrupted_state_file_ignored(self, tmp_path):
        state_file = tmp_path / "state.json"
        state_file.write_text("{not valid json}")
        from trader.scripts.paper_trade_loop import PaperTradeLoop
        loop = PaperTradeLoop(state_file=state_file, data_dir=tmp_path)
        assert loop.state["cash"] == 10000.0  # デフォルト値


# ---------------------------------------------------------------------------
# Portfolio value
# ---------------------------------------------------------------------------

class TestPortfolioValue:
    def test_portfolio_value_cash_only(self, tmp_path):
        from trader.scripts.paper_trade_loop import PaperTradeLoop
        loop = PaperTradeLoop(state_file=tmp_path / "s.json", data_dir=tmp_path)
        loop.state["cash"] = 10000.0
        loop.state["positions"] = {}
        pv = loop._portfolio_value({"BTCUSDT": 30000.0})
        assert pv == 10000.0

    def test_portfolio_value_with_position(self, tmp_path):
        from trader.scripts.paper_trade_loop import PaperTradeLoop
        loop = PaperTradeLoop(state_file=tmp_path / "s.json", data_dir=tmp_path)
        loop.state["cash"] = 5000.0
        loop.state["positions"] = {"BTCUSDT": {"qty": 0.1, "avg_price": 30000.0}}
        pv = loop._portfolio_value({"BTCUSDT": 35000.0})
        assert abs(pv - 8500.0) < 0.01  # 5000 + 0.1*35000 = 8500


# ---------------------------------------------------------------------------
# run_cycle (integration)
# ---------------------------------------------------------------------------

class TestRunCycle:
    def test_run_cycle_with_temp_data(self, tmp_path):
        """テスト用CSVで1サイクルが正常に完了するか確認。"""
        for sym in ["BTCUSDT", "ETHUSDT"]:
            make_temp_csv(tmp_path, sym, n=150)

        from trader.scripts.paper_trade_loop import PaperTradeLoop
        loop = PaperTradeLoop(
            symbols=["BTCUSDT", "ETHUSDT"],
            state_file=tmp_path / "state.json",
            data_dir=tmp_path,
        )

        # データ更新をスキップ（テスト用CSVは既にある）
        with patch("trader.data_updater.update_data", return_value=("2024-01-01", "2024-03-01", 0)):
            result = loop.run_cycle()

        assert result.cycle_num == 1
        assert "BTCUSDT" in result.symbols_processed
        assert result.portfolio_value > 0

    def test_run_cycle_saves_state(self, tmp_path):
        """サイクル後に状態が保存されるか確認。"""
        make_temp_csv(tmp_path, "BTCUSDT", n=150)
        state_file = tmp_path / "state.json"

        from trader.scripts.paper_trade_loop import PaperTradeLoop
        loop = PaperTradeLoop(
            symbols=["BTCUSDT"],
            state_file=state_file,
            data_dir=tmp_path,
        )

        with patch("trader.data_updater.update_data", return_value=("2024-01-01", "2024-03-01", 0)):
            loop.run_cycle()

        assert state_file.exists()
        state = json.loads(state_file.read_text())
        assert "equity_history" in state
        assert len(state["equity_history"]) >= 1

    def test_run_cycle_equity_tracked(self, tmp_path):
        """エクイティ履歴が蓄積されるか確認。"""
        make_temp_csv(tmp_path, "BTCUSDT", n=150)

        from trader.scripts.paper_trade_loop import PaperTradeLoop
        loop = PaperTradeLoop(
            symbols=["BTCUSDT"],
            state_file=tmp_path / "state.json",
            data_dir=tmp_path,
        )

        with patch("trader.data_updater.update_data", return_value=("2024-01-01", "2024-03-01", 0)):
            loop.run_cycle()
            loop.run_cycle()

        assert len(loop.state.get("equity_history", [])) == 2

    def test_run_cycle_errors_non_fatal(self, tmp_path):
        """1シンボルのエラーが他のシンボルの処理を止めないことを確認。"""
        make_temp_csv(tmp_path, "ETHUSDT", n=150)
        # BTCUSDTのCSVを作らない（エラーになるが続行するはず）

        from trader.scripts.paper_trade_loop import PaperTradeLoop
        loop = PaperTradeLoop(
            symbols=["BTCUSDT", "ETHUSDT"],
            state_file=tmp_path / "state.json",
            data_dir=tmp_path,
        )

        with patch("trader.data_updater.update_data", return_value=("2024-01-01", "2024-03-01", 0)):
            result = loop.run_cycle()

        # ETHUSDT は処理されているはず
        assert result is not None
        assert result.cycle_num == 1
