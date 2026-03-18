"""Trader API の統合テスト。

TestClient を使用して全エンドポイントを検証する。
実際の C:\\ai-data\\trader\\ ファイルには依存せず、
tmp_path フィクスチャで一時ディレクトリを使用する。
"""
import csv
import json
import time
from pathlib import Path
from typing import Any, Dict
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

# --------------------------------------------------------------------------- #
# Test fixtures
# --------------------------------------------------------------------------- #

@pytest.fixture(scope="session")
def app_client():
    """FastAPI テストクライアントを返す。"""
    from trader.api.server import app
    with TestClient(app) as client:
        yield client


@pytest.fixture()
def reports_dir(tmp_path: Path) -> Path:
    """ai-data/trader/reports の代替ディレクトリを返す。"""
    d = tmp_path / "reports"
    d.mkdir(parents=True)
    return d


@pytest.fixture()
def data_dir(tmp_path: Path) -> Path:
    """ai-data/trader/data の代替ディレクトリを返す。"""
    d = tmp_path / "data"
    d.mkdir(parents=True)
    return d


def _write_balance_snapshot(reports_dir: Path, equity: float, btc: float, ts_ms: int) -> None:
    """テスト用のバランススナップショット CSV に1行追記する。"""
    path = reports_dir / "live_balance_snapshots_history.csv"
    file_exists = path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["run_id", "timestamp", "USDT_total", "BTC_total",
                        "USDT_free", "BTC_free", "equity_quote", "equity_jpy"],
        )
        if not file_exists:
            writer.writeheader()
        writer.writerow({
            "run_id": "test",
            "timestamp": ts_ms,
            "USDT_total": equity - btc * 50000.0,
            "BTC_total": btc,
            "USDT_free": equity - btc * 50000.0,
            "BTC_free": btc,
            "equity_quote": equity,
            "equity_jpy": equity * 150.0,
        })


def _write_trades_history(reports_dir: Path, rows: list) -> None:
    """テスト用のトレード履歴 CSV を書き込む。"""
    path = reports_dir / "live_trades_history.csv"
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def _write_go_nogo_latest(reports_dir: Path, ready: bool) -> None:
    """テスト用の go_nogo_latest.txt を書き込む。"""
    path = reports_dir / "go_nogo_latest.txt"
    path.write_text(
        f"Go/No-Go Checklist Results\n"
        f"Timestamp: {int(time.time() * 1000)}\n"
        f"Summary: READY_PAPER: {ready} (consecutive_pass=3/3, remaining=0)\n\n"
        f"Checks:\n"
        f"  order_management: {'PASS' if ready else 'FAIL'}\n"
        f"  operations: {'PASS' if ready else 'FAIL'}\n",
        encoding="utf-8",
    )


def _write_snapshot_json(reports_dir: Path, data: Dict[str, Any]) -> None:
    """テスト用のスナップショット JSON を書き込む。"""
    snap_dir = reports_dir / "snapshots" / "morning" / "test_preset" / "BTCUSDT,ETHUSDT"
    snap_dir.mkdir(parents=True)
    path = snap_dir / "20260318.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


# --------------------------------------------------------------------------- #
# Health endpoint
# --------------------------------------------------------------------------- #

class TestHealth:
    def test_health_returns_ok(self, app_client: TestClient):
        """GET /api/trader/health が 200 OK を返す。"""
        resp = app_client.get("/api/trader/health")
        assert resp.status_code == 200

    def test_health_response_schema(self, app_client: TestClient):
        """health レスポンスに status と service が含まれる。"""
        data = app_client.get("/api/trader/health").json()
        assert data["status"] == "ok"
        assert data["service"] == "ai-multi-trader"


# --------------------------------------------------------------------------- #
# Status endpoints
# --------------------------------------------------------------------------- #

class TestStatusEndpoints:
    def test_portfolio_status_no_data(self, app_client: TestClient, tmp_path: Path):
        """データがない場合でもポートフォリオステータスが 200 を返す。"""
        with patch("trader.api.routes_status._REPORTS_DIR", tmp_path / "reports"):
            (tmp_path / "reports").mkdir(parents=True)
            resp = app_client.get("/api/trader/status")
        assert resp.status_code == 200
        data = resp.json()
        assert "total_equity" in data
        assert "positions" in data
        assert isinstance(data["positions"], list)

    def test_portfolio_status_with_data(self, app_client: TestClient, reports_dir: Path):
        """バランススナップショットがある場合に正しく equity が返る。"""
        now_ms = int(time.time() * 1000)
        _write_balance_snapshot(reports_dir, equity=10500.0, btc=0.0, ts_ms=now_ms)

        with patch("trader.api.routes_status._REPORTS_DIR", reports_dir):
            resp = app_client.get("/api/trader/status")

        assert resp.status_code == 200
        data = resp.json()
        assert abs(data["total_equity"] - 10500.0) < 0.01

    def test_portfolio_status_with_btc_position(self, app_client: TestClient, reports_dir: Path):
        """BTC ポジションがある場合に positions リストに1件返る。"""
        now_ms = int(time.time() * 1000)
        _write_balance_snapshot(reports_dir, equity=10500.0, btc=0.2, ts_ms=now_ms)

        with patch("trader.api.routes_status._REPORTS_DIR", reports_dir):
            resp = app_client.get("/api/trader/status")

        assert resp.status_code == 200
        data = resp.json()
        assert len(data["positions"]) == 1
        pos = data["positions"][0]
        assert pos["side"] == "long"
        assert pos["symbol"] == "BTC/USDT"

    def test_portfolio_status_daily_pnl(self, app_client: TestClient, reports_dir: Path):
        """複数スナップショットから daily_pnl が計算される。"""
        today_start = int(time.time() // (24 * 3600) * (24 * 3600) * 1000)
        _write_balance_snapshot(reports_dir, equity=10000.0, btc=0.0, ts_ms=today_start + 1000)
        _write_balance_snapshot(reports_dir, equity=10500.0, btc=0.0, ts_ms=today_start + 2000)

        with patch("trader.api.routes_status._REPORTS_DIR", reports_dir):
            resp = app_client.get("/api/trader/status")

        assert resp.status_code == 200
        data = resp.json()
        assert abs(data["daily_pnl"] - 500.0) < 0.01
        assert data["daily_pnl_pct"] > 0

    def test_go_nogo_no_data(self, app_client: TestClient, tmp_path: Path):
        """データがない場合でも go-nogo が 200 を返す。"""
        rdir = tmp_path / "reports"
        rdir.mkdir()
        with patch("trader.api.routes_status._REPORTS_DIR", rdir):
            resp = app_client.get("/api/trader/go-nogo")
        assert resp.status_code == 200
        data = resp.json()
        assert "can_trade" in data
        assert isinstance(data["reasons"], list)

    def test_go_nogo_ready(self, app_client: TestClient, reports_dir: Path):
        """go_nogo_latest.txt が ready=True の場合に can_trade が True。"""
        _write_go_nogo_latest(reports_dir, ready=True)

        with patch("trader.api.routes_status._REPORTS_DIR", reports_dir):
            with patch("trader.api.routes_status._is_kill_switch_active", return_value=False):
                resp = app_client.get("/api/trader/go-nogo")

        assert resp.status_code == 200
        data = resp.json()
        assert data["can_trade"] is True

    def test_go_nogo_kill_switch_overrides_ready(self, app_client: TestClient, reports_dir: Path):
        """キルスイッチが有効なら can_trade は False。"""
        _write_go_nogo_latest(reports_dir, ready=True)

        with patch("trader.api.routes_status._REPORTS_DIR", reports_dir):
            with patch("trader.api.routes_status._is_kill_switch_active", return_value=True):
                resp = app_client.get("/api/trader/go-nogo")

        assert resp.status_code == 200
        data = resp.json()
        assert data["can_trade"] is False
        assert data["kill_switch_active"] is True

    def test_positions_endpoint(self, app_client: TestClient, tmp_path: Path):
        """GET /positions が positions リストを返す。"""
        rdir = tmp_path / "reports"
        rdir.mkdir()
        with patch("trader.api.routes_status._REPORTS_DIR", rdir):
            resp = app_client.get("/api/trader/positions")
        assert resp.status_code == 200
        data = resp.json()
        assert "positions" in data
        assert "count" in data


# --------------------------------------------------------------------------- #
# Results endpoints
# --------------------------------------------------------------------------- #

class TestResultsEndpoints:
    def test_trades_no_data(self, app_client: TestClient, tmp_path: Path):
        """トレード履歴がない場合に空リストが返る。"""
        rdir = tmp_path / "reports"
        rdir.mkdir()
        with patch("trader.api.routes_results._REPORTS_DIR", rdir):
            resp = app_client.get("/api/trader/results/trades")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_trades_with_data(self, app_client: TestClient, reports_dir: Path):
        """トレード履歴がある場合に正しく返る。"""
        now_ms = int(time.time() * 1000)
        rows = [
            {
                "run_id": "t1",
                "timestamp": now_ms - 1000,
                "trade_id": "1",
                "order_id": "o1",
                "symbol": "BTC/USDT",
                "type": "limit",
                "side": "buy",
                "amount": 0.1,
                "price": 50000.0,
                "cost": 5000.0,
                "fee": 2.5,
                "fee_currency": "USDT",
            },
        ]
        _write_trades_history(reports_dir, rows)

        with patch("trader.api.routes_results._REPORTS_DIR", reports_dir):
            resp = app_client.get("/api/trader/results/trades?days=30")

        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["symbol"] == "BTC/USDT"
        assert data[0]["side"] == "buy"

    def test_trades_filter_by_symbol(self, app_client: TestClient, reports_dir: Path):
        """symbol フィルタが正しく機能する。"""
        now_ms = int(time.time() * 1000)
        rows = [
            {"run_id": "t1", "timestamp": now_ms, "trade_id": "1", "order_id": "o1",
             "symbol": "BTC/USDT", "type": "limit", "side": "buy",
             "amount": 0.1, "price": 50000.0, "cost": 5000.0, "fee": 2.5, "fee_currency": "USDT"},
            {"run_id": "t2", "timestamp": now_ms, "trade_id": "2", "order_id": "o2",
             "symbol": "ETH/USDT", "type": "limit", "side": "buy",
             "amount": 1.0, "price": 3000.0, "cost": 3000.0, "fee": 1.5, "fee_currency": "USDT"},
        ]
        _write_trades_history(reports_dir, rows)

        with patch("trader.api.routes_results._REPORTS_DIR", reports_dir):
            resp = app_client.get("/api/trader/results/trades?symbol=BTCUSDT")

        assert resp.status_code == 200
        data = resp.json()
        assert all(d["symbol"] == "BTC/USDT" for d in data)

    def test_trades_days_validation(self, app_client: TestClient):
        """days パラメータのバリデーション (0 は NG)。"""
        with patch("trader.api.routes_results._REPORTS_DIR", Path("/nonexistent")):
            resp = app_client.get("/api/trader/results/trades?days=0")
        assert resp.status_code == 422

    def test_performance_no_data(self, app_client: TestClient, tmp_path: Path):
        """データがない場合でも performance が 200 を返す。"""
        rdir = tmp_path / "reports"
        rdir.mkdir()
        with patch("trader.api.routes_results._REPORTS_DIR", rdir):
            resp = app_client.get("/api/trader/results/performance")
        assert resp.status_code == 200
        data = resp.json()
        assert "period" in data
        assert "total_return_pct" in data
        assert "sharpe_ratio" in data

    def test_performance_period_validation(self, app_client: TestClient):
        """無効な period パラメータが 422 を返す。"""
        with patch("trader.api.routes_results._REPORTS_DIR", Path("/nonexistent")):
            resp = app_client.get("/api/trader/results/performance?period=invalid")
        assert resp.status_code == 422

    def test_performance_valid_periods(self, app_client: TestClient, tmp_path: Path):
        """全有効期間で performance が 200 を返す。"""
        rdir = tmp_path / "reports"
        rdir.mkdir()
        for period in ["7d", "30d", "90d", "1y", "all"]:
            with patch("trader.api.routes_results._REPORTS_DIR", rdir):
                resp = app_client.get(f"/api/trader/results/performance?period={period}")
            assert resp.status_code == 200, f"period={period} failed"
            assert resp.json()["period"] == period

    def test_daily_report_no_data(self, app_client: TestClient, tmp_path: Path):
        """データがない場合でも daily-report が 200 を返す。"""
        rdir = tmp_path / "reports"
        rdir.mkdir()
        with patch("trader.api.routes_results._REPORTS_DIR", rdir):
            resp = app_client.get("/api/trader/results/daily-report")
        assert resp.status_code == 200
        data = resp.json()
        assert "date" in data
        assert "equity" in data
        assert isinstance(data["signals"], list)

    def test_daily_report_with_snapshot(self, app_client: TestClient, reports_dir: Path):
        """スナップショットがある場合に signals が含まれる。"""
        snap = {
            "preset": "test_preset",
            "symbols": ["BTCUSDT", "ETHUSDT"],
            "metrics": {
                "BTCUSDT": {"return_pct": 5.0, "sharpe_like": 0.03, "num_trades_est": 2, "final_equity": 10500.0},
                "ETHUSDT": {"return_pct": -1.0, "sharpe_like": -0.01, "num_trades_est": 1, "final_equity": 9900.0},
            },
            "generated_at": "2026-03-18T07:30:00",
        }
        _write_snapshot_json(reports_dir, snap)

        with patch("trader.api.routes_results._REPORTS_DIR", reports_dir):
            resp = app_client.get("/api/trader/results/daily-report")

        assert resp.status_code == 200
        data = resp.json()
        assert len(data["signals"]) == 2

    def test_equity_curve_no_data(self, app_client: TestClient, tmp_path: Path):
        """データがない場合でも equity-curve が 200 を返す。"""
        rdir = tmp_path / "reports"
        rdir.mkdir()
        with patch("trader.api.routes_results._REPORTS_DIR", rdir):
            resp = app_client.get("/api/trader/results/equity-curve")
        assert resp.status_code == 200
        data = resp.json()
        assert "curve" in data
        assert isinstance(data["curve"], list)

    def test_equity_curve_days_validation(self, app_client: TestClient):
        """days パラメータのバリデーション (0 は NG)。"""
        with patch("trader.api.routes_results._REPORTS_DIR", Path("/nonexistent")):
            resp = app_client.get("/api/trader/results/equity-curve?days=0")
        assert resp.status_code == 422


# --------------------------------------------------------------------------- #
# Control endpoints
# --------------------------------------------------------------------------- #

class TestControlEndpoints:
    def test_approve_trade_accept(self, app_client: TestClient, tmp_path: Path):
        """トレード承認が正しく動作する。"""
        rdir = tmp_path / "reports"
        with patch("trader.api.routes_control._REPORTS_DIR", rdir):
            with patch("trader.api.routes_control._SIGNALS_DIR", rdir / "pending_signals"):
                resp = app_client.post(
                    "/api/trader/approve",
                    json={"signal_id": "sig001", "approved": True, "reason": "問題なし"},
                )
        assert resp.status_code == 200
        data = resp.json()
        assert data["approved"] is True
        assert data["signal_id"] == "sig001"
        assert data["action"] == "承認"

    def test_approve_trade_reject(self, app_client: TestClient, tmp_path: Path):
        """トレード拒否が正しく動作する。"""
        rdir = tmp_path / "reports"
        with patch("trader.api.routes_control._REPORTS_DIR", rdir):
            with patch("trader.api.routes_control._SIGNALS_DIR", rdir / "pending_signals"):
                resp = app_client.post(
                    "/api/trader/approve",
                    json={"signal_id": "sig002", "approved": False, "reason": "リスク高すぎ"},
                )
        assert resp.status_code == 200
        data = resp.json()
        assert data["approved"] is False
        assert data["action"] == "拒否"

    def test_approve_trade_empty_signal_id(self, app_client: TestClient):
        """空の signal_id は 422 を返す。"""
        resp = app_client.post(
            "/api/trader/approve",
            json={"signal_id": "", "approved": True},
        )
        assert resp.status_code == 422

    def test_set_mode_paper(self, app_client: TestClient, tmp_path: Path):
        """paper モードへの変更が成功する。"""
        rdir = tmp_path / "reports"
        rdir.mkdir(parents=True)
        with patch("trader.api.routes_control._REPORTS_DIR", rdir):
            with patch("trader.api.routes_control._MODE_FILE", rdir / "trading_mode.json"):
                resp = app_client.post(
                    "/api/trader/mode",
                    json={"mode": "paper"},
                )
        assert resp.status_code == 200
        data = resp.json()
        assert data["current_mode"] == "paper"

    def test_set_mode_invalid(self, app_client: TestClient):
        """無効なモードは 422 を返す。"""
        resp = app_client.post(
            "/api/trader/mode",
            json={"mode": "invalid_mode"},
        )
        assert resp.status_code == 422

    def test_set_mode_live_blocked(self, app_client: TestClient, tmp_path: Path):
        """live モードへの直接切り替えは 400 を返す。"""
        rdir = tmp_path / "reports"
        rdir.mkdir(parents=True)
        with patch("trader.api.routes_control._REPORTS_DIR", rdir):
            with patch("trader.api.routes_control._MODE_FILE", rdir / "trading_mode.json"):
                resp = app_client.post(
                    "/api/trader/mode",
                    json={"mode": "live"},
                )
        assert resp.status_code == 400

    def test_kill_switch_activate(self, app_client: TestClient, tmp_path: Path):
        """キルスイッチの有効化が成功する。"""
        ks_path = tmp_path / "KILL_SWITCH"
        with patch("trader.api.routes_control._KILL_SWITCH_PATH", ks_path):
            resp = app_client.post("/api/trader/kill-switch")
        assert resp.status_code == 200
        data = resp.json()
        assert data["kill_switch_active"] is True
        assert ks_path.exists()

    def test_kill_switch_already_active(self, app_client: TestClient, tmp_path: Path):
        """すでに有効なキルスイッチに対して already_was_active が True。"""
        ks_path = tmp_path / "KILL_SWITCH"
        ks_path.write_text("already active")
        with patch("trader.api.routes_control._KILL_SWITCH_PATH", ks_path):
            resp = app_client.post("/api/trader/kill-switch")
        assert resp.status_code == 200
        data = resp.json()
        assert data["already_was_active"] is True

    def test_kill_switch_deactivate(self, app_client: TestClient, tmp_path: Path):
        """キルスイッチの解除が成功する。"""
        ks_path = tmp_path / "KILL_SWITCH"
        ks_path.write_text("active")
        with patch("trader.api.routes_control._KILL_SWITCH_PATH", ks_path):
            resp = app_client.delete("/api/trader/kill-switch")
        assert resp.status_code == 200
        data = resp.json()
        assert data["kill_switch_active"] is False
        assert not ks_path.exists()

    def test_kill_switch_deactivate_when_inactive(self, app_client: TestClient, tmp_path: Path):
        """キルスイッチが無効な状態での解除リクエストが 200 を返す。"""
        ks_path = tmp_path / "KILL_SWITCH"
        with patch("trader.api.routes_control._KILL_SWITCH_PATH", ks_path):
            resp = app_client.delete("/api/trader/kill-switch")
        assert resp.status_code == 200
        data = resp.json()
        assert data["kill_switch_active"] is False

    def test_get_mode(self, app_client: TestClient, tmp_path: Path):
        """GET /mode が現在のモードを返す。"""
        rdir = tmp_path / "reports"
        rdir.mkdir(parents=True)
        ks_path = tmp_path / "KILL_SWITCH"
        with patch("trader.api.routes_control._REPORTS_DIR", rdir):
            with patch("trader.api.routes_control._MODE_FILE", rdir / "trading_mode.json"):
                with patch("trader.api.routes_control._KILL_SWITCH_PATH", ks_path):
                    resp = app_client.get("/api/trader/mode")
        assert resp.status_code == 200
        data = resp.json()
        assert "mode" in data
        assert "kill_switch_active" in data


# --------------------------------------------------------------------------- #
# Market endpoints
# --------------------------------------------------------------------------- #

class TestMarketEndpoints:
    def test_signals_no_data(self, app_client: TestClient, tmp_path: Path):
        """スナップショットなしで signals が 200 を返す。"""
        rdir = tmp_path / "reports"
        rdir.mkdir()
        with patch("trader.api.routes_market._REPORTS_DIR", rdir):
            resp = app_client.get("/api/trader/market/signals")
        assert resp.status_code == 200
        data = resp.json()
        assert "signals" in data

    def test_signals_with_snapshot(self, app_client: TestClient, reports_dir: Path):
        """スナップショットがある場合に signals が計算される。"""
        snap = {
            "preset": "good_20_100_risk_0_5",
            "symbols": ["BTCUSDT", "ETHUSDT"],
            "metrics": {
                "BTCUSDT": {"return_pct": 5.5, "sharpe_like": 0.06, "num_trades_est": 2, "final_equity": 10550.0},
                "ETHUSDT": {"return_pct": -2.0, "sharpe_like": -0.02, "num_trades_est": 1, "final_equity": 9800.0},
            },
            "generated_at": "2026-03-18T07:30:00",
        }
        _write_snapshot_json(reports_dir, snap)

        with patch("trader.api.routes_market._REPORTS_DIR", reports_dir):
            resp = app_client.get("/api/trader/market/signals")

        assert resp.status_code == 200
        data = resp.json()
        assert len(data["signals"]) == 2
        # BTC は return_pct > 1.0 なので buy
        btc_signal = next(s for s in data["signals"] if s["symbol"] == "BTCUSDT")
        assert btc_signal["signal"] == "buy"

    def test_search_market_empty_query(self, app_client: TestClient):
        """空クエリは 422 を返す。"""
        with patch("trader.api.routes_market._REPORTS_DIR", Path("/nonexistent")):
            resp = app_client.get("/api/trader/market/search?query=")
        assert resp.status_code == 422

    def test_search_market_with_data(self, app_client: TestClient, data_dir: Path, reports_dir: Path):
        """CSV ファイルがある場合に検索結果が返る。"""
        (data_dir / "BTCUSDT.csv").write_text("ts,open,high,low,close,volume\n")
        (data_dir / "ETHUSDT.csv").write_text("ts,open,high,low,close,volume\n")

        with patch("trader.api.routes_market._REPORTS_DIR", reports_dir):
            with patch("trader.api.routes_market._DATA_DIR", data_dir):
                resp = app_client.get("/api/trader/market/search?query=BTC")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total_found"] >= 1
        symbols = [m["symbol"] for m in data["market_data"]]
        assert any("BTC" in s for s in symbols)

    def test_sentiment_no_data(self, app_client: TestClient, tmp_path: Path):
        """スナップショットなしで sentiment が 200 を返す。"""
        rdir = tmp_path / "reports"
        rdir.mkdir()
        with patch("trader.api.routes_market._REPORTS_DIR", rdir):
            resp = app_client.get("/api/trader/market/sentiment")
        assert resp.status_code == 200
        data = resp.json()
        assert "overall" in data

    def test_sentiment_with_snapshot(self, app_client: TestClient, reports_dir: Path):
        """スナップショットがある場合に各シンボルのセンチメントが返る。"""
        snap = {
            "preset": "test",
            "symbols": ["BTCUSDT"],
            "metrics": {
                "BTCUSDT": {"return_pct": 6.0, "sharpe_like": 0.08, "num_trades_est": 3, "final_equity": 10600.0},
            },
            "generated_at": "2026-03-18T07:30:00",
        }
        _write_snapshot_json(reports_dir, snap)

        with patch("trader.api.routes_market._REPORTS_DIR", reports_dir):
            resp = app_client.get("/api/trader/market/sentiment?symbol=BTCUSDT")

        assert resp.status_code == 200
        data = resp.json()
        assert "BTCUSDT" in data["symbols"]
        assert data["symbols"]["BTCUSDT"]["sentiment"] == "bullish"

    def test_overview_no_data(self, app_client: TestClient, tmp_path: Path):
        """データなしで overview が 200 を返す。"""
        rdir = tmp_path / "reports"
        rdir.mkdir()
        ddir = tmp_path / "data"
        ddir.mkdir()
        with patch("trader.api.routes_market._REPORTS_DIR", rdir):
            with patch("trader.api.routes_market._DATA_DIR", ddir):
                resp = app_client.get("/api/trader/market/overview")
        assert resp.status_code == 200
        data = resp.json()
        assert "available_symbols" in data
        assert "symbol_overview" in data

    def test_overview_lists_csv_symbols(self, app_client: TestClient, data_dir: Path, reports_dir: Path):
        """data ディレクトリの CSV ファイルが available_symbols に含まれる。"""
        (data_dir / "BTCUSDT.csv").write_text("header\n")
        (data_dir / "ETHUSDT.csv").write_text("header\n")

        with patch("trader.api.routes_market._REPORTS_DIR", reports_dir):
            with patch("trader.api.routes_market._DATA_DIR", data_dir):
                resp = app_client.get("/api/trader/market/overview")

        assert resp.status_code == 200
        data = resp.json()
        assert "BTCUSDT" in data["available_symbols"]
        assert "ETHUSDT" in data["available_symbols"]
