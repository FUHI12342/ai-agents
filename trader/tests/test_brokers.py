"""ブローカー実装のテスト。

KabuStation、MoomooBroker、AlpacaBroker の各ブローカーを
APIレスポンスをモックして検証する。
brokers/__init__.py のファクトリ関数もテストする。
"""

import json
import unittest
from io import BytesIO
from unittest.mock import MagicMock, patch, PropertyMock
import urllib.error
import sys


# ===========================================================================
# ヘルパー
# ===========================================================================

def _make_config(**kwargs):
    """テスト用 TraderConfig を生成する"""
    from trader.config import TraderConfig
    defaults = {
        "trader_mode": "live",
        "ccxt_exchange": "binance",
        "ccxt_api_key": "test_key",
        "ccxt_api_secret": "test_secret",
        "trader_live_confirm": "I_UNDERSTAND_LIVE_TRADING_RISK",
        "order_timeout_sec": 10,
        "retry_max": 2,
        "retry_base_sec": 0.0,
        "allow_market": True,
    }
    defaults.update(kwargs)
    config = TraderConfig.__new__(TraderConfig)
    for k, v in defaults.items():
        object.__setattr__(config, k, v)
    return config


# ===========================================================================
# KabuStation ブローカーテスト
# ===========================================================================

class TestKabuStationBroker(unittest.TestCase):
    """KabuStationBroker のテスト"""

    def _make_broker(self):
        from trader.brokers.kabu_station import KabuStationBroker
        config = _make_config(ccxt_exchange="kabu_station")
        with patch.dict("os.environ", {"KABU_API_PASSWORD": "test_pass"}):
            return KabuStationBroker(config)

    def _setup_token(self, broker):
        """テスト用トークンをセット（urlopen をモック不要にする）"""
        broker._token = "mock_token"
        broker._token_acquired_at = 9999999999.0  # 有効期限を遠未来に

    def _mock_urlopen_json(self, data: dict):
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(data).encode("utf-8")
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        return mock_resp

    @patch("urllib.request.urlopen")
    @patch.dict("os.environ", {"KABU_API_PASSWORD": "test_pass"})
    def test_token_acquired_on_init(self, mock_urlopen):
        """初回リクエスト時にトークンが取得されること"""
        token_resp = {"Token": "api_token_xyz"}
        board_resp = {
            "CurrentPrice": 2720.0,
            "BidPrice": 2719.0,
            "AskPrice": 2721.0,
            "TradingVolume": 100000,
        }
        mock_urlopen.side_effect = [
            self._mock_urlopen_json(token_resp),
            self._mock_urlopen_json(board_resp),
        ]

        from trader.brokers.kabu_station import KabuStationBroker
        config = _make_config()
        broker = KabuStationBroker(config)
        ticker = broker.fetch_ticker("7203")

        self.assertEqual(broker._token, "api_token_xyz")
        self.assertEqual(ticker["last"], 2720.0)

    @patch("urllib.request.urlopen")
    def test_fetch_ticker_returns_correct_fields(self, mock_urlopen):
        """fetch_ticker が正しいフィールドを返すこと"""
        broker = self._make_broker()
        self._setup_token(broker)

        board_data = {
            "CurrentPrice": 3500.0,
            "BidPrice": 3499.0,
            "AskPrice": 3501.0,
            "TradingVolume": 50000,
            "CurrentPriceTime": "2024-01-10T15:00:00",
        }
        mock_urlopen.return_value = self._mock_urlopen_json(board_data)

        ticker = broker.fetch_ticker("9984")

        self.assertEqual(ticker["symbol"], "9984")
        self.assertEqual(ticker["last"], 3500.0)
        self.assertEqual(ticker["bid"], 3499.0)
        self.assertEqual(ticker["ask"], 3501.0)

    @patch("urllib.request.urlopen")
    def test_fetch_last_price(self, mock_urlopen):
        """fetch_last_price が float を返すこと"""
        broker = self._make_broker()
        self._setup_token(broker)

        mock_urlopen.return_value = self._mock_urlopen_json({"CurrentPrice": 2800.0})
        price = broker.fetch_last_price("7203")
        self.assertIsInstance(price, float)
        self.assertEqual(price, 2800.0)

    @patch("urllib.request.urlopen")
    def test_fetch_balance_returns_jpy(self, mock_urlopen):
        """fetch_balance が JPY残高を返すこと"""
        broker = self._make_broker()
        self._setup_token(broker)

        mock_urlopen.return_value = self._mock_urlopen_json({"StockAccountWallet": 500000.0})
        balance = broker.fetch_balance()

        self.assertIn("JPY", balance)
        self.assertEqual(balance["JPY"]["free"], 500000.0)

    @patch("urllib.request.urlopen")
    def test_create_market_order(self, mock_urlopen):
        """成行注文が正しいパラメータで発注されること"""
        broker = self._make_broker()
        self._setup_token(broker)

        mock_urlopen.return_value = self._mock_urlopen_json({"OrderId": 12345})
        order = broker.create_order("7203", "market", "buy", 100)

        self.assertEqual(order["id"], "12345")
        self.assertEqual(order["symbol"], "7203")
        self.assertEqual(order["side"], "buy")
        self.assertEqual(order["status"], "open")

    @patch("urllib.request.urlopen")
    def test_create_limit_order(self, mock_urlopen):
        """指値注文が正しいパラメータで発注されること"""
        broker = self._make_broker()
        self._setup_token(broker)

        mock_urlopen.return_value = self._mock_urlopen_json({"OrderId": 67890})
        order = broker.create_order("7203", "limit", "sell", 200, price=2700.0)

        self.assertEqual(order["id"], "67890")
        self.assertEqual(order["type"], "limit")
        self.assertEqual(order["price"], 2700.0)

    def test_create_order_invalid_type_raises(self):
        """無効な注文タイプで ValueError が発生すること"""
        broker = self._make_broker()
        self._setup_token(broker)

        with self.assertRaises(ValueError):
            broker.create_order("7203", "stop", "buy", 100)

    def test_create_limit_order_without_price_raises(self):
        """指値注文で price なしの場合 ValueError が発生すること"""
        broker = self._make_broker()
        self._setup_token(broker)

        with self.assertRaises(ValueError):
            broker.create_order("7203", "limit", "buy", 100, price=None)

    @patch("urllib.request.urlopen")
    def test_cancel_order(self, mock_urlopen):
        """cancel_order が正しいステータスを返すこと"""
        broker = self._make_broker()
        self._setup_token(broker)

        mock_urlopen.return_value = self._mock_urlopen_json({"Result": 0})
        result = broker.cancel_order("12345")

        self.assertEqual(result["id"], "12345")
        self.assertEqual(result["status"], "canceled")

    @patch("urllib.request.urlopen")
    def test_fetch_order_closed_state(self, mock_urlopen):
        """State=3(終了)の注文が 'closed' ステータスを返すこと"""
        broker = self._make_broker()
        self._setup_token(broker)

        mock_urlopen.return_value = self._mock_urlopen_json([{
            "ID": "12345", "State": 3, "Side": "1",
            "OrderQty": 100, "Price": 2700.0, "CumQty": 100, "LeavesQty": 0,
        }])
        order = broker.fetch_order("12345", "7203")

        self.assertEqual(order["status"], "closed")

    @patch("urllib.request.urlopen")
    def test_normalize_symbol_strips_t_suffix(self, mock_urlopen):
        """'.T' サフィックスが除去されること"""
        broker = self._make_broker()
        self._setup_token(broker)

        mock_urlopen.return_value = self._mock_urlopen_json({"CurrentPrice": 2720.0})
        broker.fetch_ticker("7203.T")

        call_url = str(mock_urlopen.call_args[0][0].full_url)
        # board/7203@1 が呼ばれること（.T は除去）
        self.assertIn("7203", call_url)
        self.assertNotIn(".T", call_url)

    @patch("urllib.request.urlopen")
    @patch.dict("os.environ", {"KABU_API_PASSWORD": "test_pass"})
    def test_connection_refused_raises_runtime_error(self, mock_urlopen):
        """接続拒否時に RuntimeError が発生すること"""
        from trader.brokers.kabu_station import KabuStationBroker
        config = _make_config()
        broker = KabuStationBroker(config)
        broker._token = "old_token"
        broker._token_acquired_at = 0.0  # 期限切れ強制

        mock_urlopen.side_effect = ConnectionRefusedError("Connection refused")

        with self.assertRaises(RuntimeError) as ctx:
            broker._ensure_token()
        self.assertIn("kabuステーション", str(ctx.exception))

    @patch("urllib.request.urlopen")
    def test_missing_password_raises_value_error(self, mock_urlopen):
        """パスワードなしで ValueError が発生すること"""
        from trader.brokers.kabu_station import KabuStationBroker
        config = _make_config()
        with patch.dict("os.environ", {}, clear=True):
            import os
            os.environ.pop("KABU_API_PASSWORD", None)
            broker = KabuStationBroker(config)

        with self.assertRaises(ValueError) as ctx:
            broker._ensure_token()
        self.assertIn("KABU_API_PASSWORD", str(ctx.exception))


# ===========================================================================
# MoomooBroker テスト
# ===========================================================================

class TestMoomooBroker(unittest.TestCase):
    """MoomooBroker のテスト（moomoo-api モックなし = ImportError テスト含む）"""

    def _make_broker(self, paper=True):
        from trader.brokers.moomoo_broker import MoomooBroker
        config = _make_config(ccxt_exchange="moomoo")
        return MoomooBroker(config, paper_trading=paper)

    def test_import_error_raises_informative_message(self):
        """moomoo-api 未インストール時に ImportError が出ること"""
        broker = self._make_broker()
        # moomoo モジュールを未インストール状態にシミュレート
        with patch.dict(sys.modules, {"moomoo": None}):
            broker._moomoo = None
            with self.assertRaises((ImportError, TypeError)):
                broker._import_moomoo()

    def test_symbol_normalization(self):
        """シンボルが US.AAPL 形式に変換されること"""
        from trader.brokers.moomoo_broker import MoomooBroker
        self.assertEqual(MoomooBroker._to_moomoo_code("AAPL"), "US.AAPL")
        self.assertEqual(MoomooBroker._to_moomoo_code("US.AAPL"), "US.AAPL")
        self.assertEqual(MoomooBroker._to_moomoo_code("HK.00700"), "HK.00700")

    def test_paper_trading_mode_default(self):
        """MOOMOO_PAPER=true の場合にペーパーモードになること"""
        from trader.brokers.moomoo_broker import MoomooBroker
        config = _make_config(trader_mode="paper")
        with patch.dict("os.environ", {"MOOMOO_PAPER": "true"}):
            broker = MoomooBroker(config)
        self.assertTrue(broker._paper)

    def test_paper_trading_explicit_false(self):
        """paper_trading=False が明示された場合はリアルモードになること"""
        broker = self._make_broker(paper=False)
        self.assertFalse(broker._paper)

    def test_fetch_ticker_with_mocked_sdk(self):
        """モック SDK で fetch_ticker が正しいフィールドを返すこと"""
        broker = self._make_broker()

        # moomoo SDK モック
        import pandas as pd
        mock_ft = MagicMock()
        mock_ft.RET_OK = 0
        mock_row = pd.Series({
            "bid_price": 150.5,
            "ask_price": 150.6,
            "last_done": 150.55,
            "volume": 1000000,
            "update_time": "2024-01-10 15:30:00",
        })
        mock_data = pd.DataFrame([mock_row])
        mock_ctx = MagicMock()
        mock_ctx.get_stock_quote.return_value = (0, mock_data)
        mock_ft.OpenQuoteContext.return_value = mock_ctx
        broker._moomoo = mock_ft
        broker._quote_ctx = mock_ctx

        ticker = broker.fetch_ticker("AAPL")

        self.assertEqual(ticker["symbol"], "AAPL")
        self.assertAlmostEqual(ticker["bid"], 150.5)
        self.assertAlmostEqual(ticker["ask"], 150.6)
        self.assertAlmostEqual(ticker["last"], 150.55)

    def test_create_order_invalid_type_raises(self):
        """無効な注文タイプで ValueError が発生すること"""
        broker = self._make_broker()

        # モック設定
        mock_ft = MagicMock()
        mock_ft.RET_OK = 0
        mock_ft.TrdSide.BUY = "BUY"
        mock_ft.OrderType.MARKET = "MARKET"
        mock_ft.OrderType.NORMAL = "NORMAL"
        broker._moomoo = mock_ft

        with self.assertRaises(ValueError):
            broker.create_order("AAPL", "stop_loss", "buy", 10)


# ===========================================================================
# AlpacaBroker テスト
# ===========================================================================

class TestAlpacaBroker(unittest.TestCase):
    """AlpacaBroker のテスト（alpaca-py モックなし = ImportError テスト含む）"""

    def _make_broker(self, paper=True):
        from trader.brokers.alpaca_broker import AlpacaBroker
        config = _make_config(ccxt_exchange="alpaca")
        with patch.dict("os.environ", {
            "ALPACA_API_KEY": "test_key",
            "ALPACA_API_SECRET": "test_secret",
            "ALPACA_PAPER": "true" if paper else "false",
        }):
            return AlpacaBroker(config, paper_trading=paper)

    def test_paper_trading_default_true(self):
        """ALPACA_PAPER 未設定でもペーパーモードがデフォルトであること"""
        from trader.brokers.alpaca_broker import AlpacaBroker
        config = _make_config(trader_mode="paper")
        broker = AlpacaBroker(config)
        self.assertTrue(broker._paper)

    def test_paper_trading_explicit_false(self):
        """paper_trading=False が明示された場合はリアルモードになること"""
        broker = self._make_broker(paper=False)
        self.assertFalse(broker._paper)

    def test_symbol_normalization(self):
        """ハイフン区切りが / 区切りに変換されること"""
        from trader.brokers.alpaca_broker import AlpacaBroker
        self.assertEqual(AlpacaBroker._normalize_symbol("BTC-USD"), "BTC/USD")
        self.assertEqual(AlpacaBroker._normalize_symbol("AAPL"), "AAPL")
        self.assertEqual(AlpacaBroker._normalize_symbol("BTC/USD"), "BTC/USD")

    def test_missing_credentials_raises_value_error(self):
        """APIキーなしで ValueError が発生すること"""
        from trader.brokers.alpaca_broker import AlpacaBroker
        config = _make_config()
        broker = AlpacaBroker(config)
        broker._api_key = ""
        broker._api_secret = ""

        with self.assertRaises(ValueError) as ctx:
            broker._check_credentials()
        self.assertIn("ALPACA_API_KEY", str(ctx.exception))

    def test_import_error_raises_informative_message(self):
        """alpaca-py 未インストール時に ImportError が出ること"""
        broker = self._make_broker()
        broker._alpaca = None
        with patch.dict(sys.modules, {"alpaca": None}):
            with self.assertRaises((ImportError, TypeError)):
                broker._import_alpaca()

    def test_create_order_market_with_mocked_sdk(self):
        """モック SDK で成行注文が正しく発注されること"""
        broker = self._make_broker()

        # alpaca-py モック
        mock_order = MagicMock()
        mock_order.id = "uuid-1234-5678"
        mock_order.client_order_id = "client-uuid"
        mock_order.status = "accepted"
        mock_order.created_at = None
        mock_order.asset_class = "us_equity"

        mock_client = MagicMock()
        mock_client.submit_order.return_value = mock_order
        broker._trading_client = mock_client

        # alpaca モジュールをモック
        mock_alpaca = MagicMock()
        mock_alpaca.trading.requests.MarketOrderRequest = MagicMock(return_value=MagicMock())
        mock_alpaca.trading.enums.OrderSide.BUY = "BUY"
        mock_alpaca.trading.enums.TimeInForce = MagicMock(return_value="day")

        with patch.dict("sys.modules", {
            "alpaca": mock_alpaca,
            "alpaca.trading": mock_alpaca.trading,
            "alpaca.trading.client": MagicMock(),
            "alpaca.trading.requests": mock_alpaca.trading.requests,
            "alpaca.trading.enums": mock_alpaca.trading.enums,
        }):
            order = broker.create_order("AAPL", "market", "buy", 10)

        self.assertEqual(order["id"], "uuid-1234-5678")
        self.assertEqual(order["symbol"], "AAPL")
        self.assertEqual(order["side"], "buy")
        self.assertTrue(order["info"]["paper"])

    def test_create_limit_order_without_price_raises(self):
        """指値注文で price なしの場合 ValueError が発生すること"""
        broker = self._make_broker()
        broker._trading_client = MagicMock()

        mock_alpaca = MagicMock()
        mock_alpaca.trading.enums.OrderSide.SELL = "SELL"
        mock_alpaca.trading.enums.TimeInForce = MagicMock(return_value="day")

        with patch.dict("sys.modules", {
            "alpaca": mock_alpaca,
            "alpaca.trading": mock_alpaca.trading,
            "alpaca.trading.requests": mock_alpaca.trading.requests,
            "alpaca.trading.enums": mock_alpaca.trading.enums,
        }):
            with self.assertRaises(ValueError):
                broker.create_order("AAPL", "limit", "sell", 10, price=None)


# ===========================================================================
# brokers/__init__.py ファクトリ関数テスト
# ===========================================================================

class TestCreateBrokerFactory(unittest.TestCase):
    """create_broker ファクトリ関数のテスト"""

    def test_paper_mode_returns_paper_broker(self):
        """paper モードで PaperBroker が返されること"""
        from trader.brokers import create_broker
        from trader.brokers.paper import PaperBroker
        from trader.config import TraderConfig

        config = TraderConfig.__new__(TraderConfig)
        object.__setattr__(config, "trader_mode", "paper")
        object.__setattr__(config, "trader_symbols", "BTC/USDT")
        object.__setattr__(config, "capital_amount", 10000.0)
        object.__setattr__(config, "capital_ccy", "JPY")
        object.__setattr__(config, "jpy_per_usdt", 150.0)

        with patch("trader.brokers.paper.PaperState") as mock_state:
            mock_state.return_value = MagicMock()
            broker = create_broker(config)

        self.assertIsInstance(broker, PaperBroker)

    def test_kabu_station_exchange_returns_kabu_broker(self):
        """ccxt_exchange='kabu_station' で KabuStationBroker が返されること"""
        from trader.brokers import create_broker
        from trader.brokers.kabu_station import KabuStationBroker

        config = _make_config(ccxt_exchange="kabu_station")
        # is_live_capable を True にする
        with patch.object(type(config), "is_live_capable", new_callable=PropertyMock, return_value=True):
            with patch.dict("os.environ", {"KABU_API_PASSWORD": "pass"}):
                broker = create_broker(config)
        self.assertIsInstance(broker, KabuStationBroker)

    def test_moomoo_exchange_returns_moomoo_broker(self):
        """ccxt_exchange='moomoo' で MoomooBroker が返されること"""
        from trader.brokers import create_broker
        from trader.brokers.moomoo_broker import MoomooBroker

        config = _make_config(ccxt_exchange="moomoo")
        with patch.object(type(config), "is_live_capable", new_callable=PropertyMock, return_value=True):
            broker = create_broker(config)
        self.assertIsInstance(broker, MoomooBroker)

    def test_alpaca_exchange_returns_alpaca_broker(self):
        """ccxt_exchange='alpaca' で AlpacaBroker が返されること"""
        from trader.brokers import create_broker
        from trader.brokers.alpaca_broker import AlpacaBroker

        config = _make_config(ccxt_exchange="alpaca")
        with patch.object(type(config), "is_live_capable", new_callable=PropertyMock, return_value=True):
            broker = create_broker(config)
        self.assertIsInstance(broker, AlpacaBroker)

    def test_unknown_mode_raises_value_error(self):
        """未知の trader_mode で ValueError が発生すること"""
        from trader.brokers import create_broker
        config = _make_config(trader_mode="unknown_mode")
        with self.assertRaises(ValueError) as ctx:
            create_broker(config)
        self.assertIn("unknown_mode", str(ctx.exception))

    def test_live_not_capable_raises_value_error(self):
        """is_live_capable=False で ValueError が発生すること"""
        from trader.brokers import create_broker
        config = _make_config(ccxt_exchange="binance")
        with patch.object(type(config), "is_live_capable", new_callable=PropertyMock, return_value=False):
            with self.assertRaises(ValueError) as ctx:
                create_broker(config)
        self.assertIn("Live trading not configured", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
