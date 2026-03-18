"""Alpaca API ブローカー（米国株取引）。

Alpaca は米国株のゼロ手数料ブローカー。ペーパートレーディングは無料。

前提条件:
    pip install alpaca-py

環境変数:
    ALPACA_API_KEY: API キー
    ALPACA_API_SECRET: API シークレット
    ALPACA_PAPER: 'true' でペーパートレーディングモード（デフォルト）

Alpaca ペーパートレーディングURL: https://paper-api.alpaca.markets
Alpaca 本番URL: https://api.alpaca.markets

参考:
    https://docs.alpaca.markets/
    https://github.com/alpacahq/alpaca-py
"""

import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..config import TraderConfig

_PAPER_BASE_URL = "https://paper-api.alpaca.markets"
_LIVE_BASE_URL = "https://api.alpaca.markets"
_DATA_BASE_URL = "https://data.alpaca.markets"


class AlpacaBroker:
    """Alpaca API ブローカー（Broker Protocol 準拠）。

    alpaca-py SDK を使用して Alpaca の REST API に接続する。
    ALPACA_PAPER=true の場合はペーパートレーディングモードで動作する。
    """

    def __init__(
        self,
        config: TraderConfig,
        paper_trading: Optional[bool] = None,
    ):
        self.config = config
        self._api_key = os.getenv("ALPACA_API_KEY", "")
        self._api_secret = os.getenv("ALPACA_API_SECRET", "")

        # ペーパートレーディングモード判定
        env_paper = os.getenv("ALPACA_PAPER", "true").lower()
        if paper_trading is not None:
            self._paper = paper_trading
        else:
            self._paper = env_paper in ("true", "1", "yes") or config.trader_mode == "paper"

        self._trading_client = None
        self._stock_client = None
        self._alpaca = None  # alpaca モジュールキャッシュ

    def _import_alpaca(self):
        """alpaca-py を遅延インポートする"""
        if self._alpaca is not None:
            return self._alpaca
        try:
            import alpaca  # type: ignore
            self._alpaca = alpaca
            return alpaca
        except ImportError:
            raise ImportError(
                "alpaca-py がインストールされていません。\n"
                "pip install alpaca-py を実行してください。\n"
                "https://github.com/alpacahq/alpaca-py"
            )

    def _check_credentials(self):
        """APIキー設定を確認する"""
        if not self._api_key or not self._api_secret:
            raise ValueError(
                "Alpaca APIキーが設定されていません。\n"
                "ALPACA_API_KEY と ALPACA_API_SECRET env vars を設定してください。\n"
                "ペーパートレーディングキーは https://alpaca.markets/ で無料取得できます。"
            )

    def _get_trading_client(self):
        """TradingClient を取得する（遅延初期化）"""
        if self._trading_client is not None:
            return self._trading_client
        self._check_credentials()
        from alpaca.trading.client import TradingClient  # type: ignore
        client = TradingClient(
            api_key=self._api_key,
            secret_key=self._api_secret,
            paper=self._paper,
        )
        self._trading_client = client
        return client

    def _get_stock_client(self):
        """StockHistoricalDataClient を取得する（遅延初期化）"""
        if self._stock_client is not None:
            return self._stock_client
        self._check_credentials()
        from alpaca.data.historical.stock import StockHistoricalDataClient  # type: ignore
        client = StockHistoricalDataClient(
            api_key=self._api_key,
            secret_key=self._api_secret,
        )
        self._stock_client = client
        return client

    @staticmethod
    def _normalize_symbol(symbol: str) -> str:
        """シンボルを Alpaca フォーマットに変換する。

        例: 'BTC/USD' → 'BTC/USD' (そのまま、暗号資産)
            'AAPL' → 'AAPL' (そのまま、株式)
        """
        return symbol.replace("-", "/") if "/" not in symbol and "-" in symbol else symbol

    def fetch_ticker(self, symbol: str) -> Dict[str, Any]:
        """最新の株価スナップショットを取得する。

        Args:
            symbol: ティッカーシンボル（例: 'AAPL', 'TSLA'）

        Returns:
            ticker dict (symbol, bid, ask, last, volume, timestamp)
        """
        from alpaca.data.requests import StockLatestQuoteRequest, StockLatestTradeRequest  # type: ignore
        client = self._get_stock_client()
        sym = self._normalize_symbol(symbol)

        # 最新クオート（bid/ask）
        quote_req = StockLatestQuoteRequest(symbol_or_symbols=sym)
        trade_req = StockLatestTradeRequest(symbol_or_symbols=sym)

        quote_data = client.get_stock_latest_quote(quote_req)
        trade_data = client.get_stock_latest_trade(trade_req)

        quote = quote_data.get(sym)
        trade = trade_data.get(sym)

        bid = float(quote.bid_price) if quote and quote.bid_price else 0.0
        ask = float(quote.ask_price) if quote and quote.ask_price else 0.0
        last = float(trade.price) if trade and trade.price else 0.0
        volume = float(trade.size) if trade and trade.size else 0.0
        ts = trade.timestamp.isoformat() if trade and trade.timestamp else datetime.now(timezone.utc).isoformat()

        return {
            "symbol": symbol,
            "bid": bid,
            "ask": ask,
            "last": last,
            "volume": volume,
            "timestamp": ts,
        }

    def fetch_last_price(self, symbol: str) -> float:
        """最終約定価格を返す"""
        ticker = self.fetch_ticker(symbol)
        return ticker["last"]

    def fetch_balance(self) -> Dict[str, Any]:
        """口座残高を取得する。

        Returns:
            dict (free: 使用可能現金, total: 総資産)
        """
        client = self._get_trading_client()
        account = client.get_account()

        available = float(account.cash) if account.cash else 0.0
        portfolio = float(account.portfolio_value) if account.portfolio_value else 0.0
        buying_power = float(account.buying_power) if account.buying_power else 0.0

        return {
            "USD": {
                "free": buying_power,
                "used": portfolio - available,
                "total": portfolio,
            },
            "free": {"USD": buying_power},
            "used": {"USD": portfolio - available},
            "total": {"USD": portfolio},
            "info": {
                "account_number": account.account_number,
                "status": account.status,
                "cash": available,
                "portfolio_value": portfolio,
                "buying_power": buying_power,
                "paper": self._paper,
            },
        }

    def create_order(
        self,
        symbol: str,
        type: str,
        side: str,
        amount: float,
        price: Optional[float] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """注文を発注する。

        Args:
            symbol: ティッカーシンボル（例: 'AAPL'）
            type: 'market' または 'limit'
            side: 'buy' または 'sell'
            amount: 株数
            price: 指値価格（type='limit'の場合）
            params: 追加パラメータ（time_in_force等）

        Returns:
            注文結果 dict
        """
        from alpaca.trading.requests import MarketOrderRequest, LimitOrderRequest  # type: ignore
        from alpaca.trading.enums import OrderSide, TimeInForce  # type: ignore

        client = self._get_trading_client()
        sym = self._normalize_symbol(symbol)
        order_side = OrderSide.BUY if side == "buy" else OrderSide.SELL

        # time_in_force: デフォルトはday
        extra_params = params or {}
        tif_str = extra_params.get("time_in_force", "day")
        tif = TimeInForce(tif_str)

        if type == "market":
            req = MarketOrderRequest(
                symbol=sym,
                qty=amount,
                side=order_side,
                time_in_force=tif,
            )
        elif type == "limit":
            if price is None:
                raise ValueError("指値注文には price が必要です")
            req = LimitOrderRequest(
                symbol=sym,
                qty=amount,
                side=order_side,
                limit_price=price,
                time_in_force=tif,
            )
        else:
            raise ValueError(f"未対応の注文タイプ: {type} (market または limit を指定してください)")

        order = client.submit_order(req)

        return {
            "id": str(order.id),
            "client_order_id": str(order.client_order_id),
            "symbol": symbol,
            "type": type,
            "side": side,
            "amount": amount,
            "price": price,
            "status": str(order.status),
            "created_at": order.created_at.isoformat() if order.created_at else "",
            "info": {
                "order_id": str(order.id),
                "asset_class": str(order.asset_class),
                "paper": self._paper,
            },
        }

    def fetch_order(self, id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """注文状態を取得する。

        Args:
            id: 注文ID（UUID）
            symbol: シンボル（省略可）

        Returns:
            注文ステータス dict
        """
        client = self._get_trading_client()
        from uuid import UUID  # noqa
        order = client.get_order_by_id(id)

        filled = float(order.filled_qty) if order.filled_qty else 0.0
        qty = float(order.qty) if order.qty else 0.0
        status_str = str(order.status)
        status = "closed" if status_str in ("filled", "canceled", "expired", "replaced") else "open"

        return {
            "id": str(order.id),
            "symbol": str(order.symbol),
            "side": str(order.side).lower().replace("ordeside.", "").replace("buy", "buy").replace("sell", "sell"),
            "amount": qty,
            "price": float(order.limit_price) if order.limit_price else None,
            "filled": filled,
            "remaining": qty - filled,
            "status": status,
            "info": {"status_detail": status_str, "paper": self._paper},
        }

    def cancel_order(self, id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """注文を取消する。

        Args:
            id: 注文ID（UUID）
            symbol: シンボル（省略可）

        Returns:
            取消結果 dict
        """
        client = self._get_trading_client()
        client.cancel_order_by_id(id)
        return {"id": id, "status": "canceled"}

    def fetch_my_trades(
        self,
        symbol: Optional[str] = None,
        since: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """約定済み注文履歴を取得する。

        Args:
            symbol: シンボル（省略時は全銘柄）
            since: 開始タイムスタンプ（ms）
            limit: 取得件数上限

        Returns:
            約定リスト
        """
        from alpaca.trading.requests import GetOrdersRequest  # type: ignore
        from alpaca.trading.enums import QueryOrderStatus  # type: ignore

        client = self._get_trading_client()

        req_kwargs: Dict[str, Any] = {"status": QueryOrderStatus.CLOSED}
        if symbol:
            req_kwargs["symbols"] = [self._normalize_symbol(symbol)]
        if since:
            from datetime import datetime as dt
            req_kwargs["after"] = dt.fromtimestamp(since / 1000, tz=timezone.utc)
        if limit:
            req_kwargs["limit"] = limit

        req = GetOrdersRequest(**req_kwargs)
        orders = client.get_orders(req)

        results = []
        for order in orders:
            if not order.filled_qty or float(order.filled_qty) == 0:
                continue
            results.append({
                "id": str(order.id),
                "symbol": str(order.symbol),
                "side": "buy" if "buy" in str(order.side).lower() else "sell",
                "amount": float(order.filled_qty or 0),
                "price": float(order.filled_avg_price or 0),
                "timestamp": order.filled_at.isoformat() if order.filled_at else "",
                "info": {"paper": self._paper},
            })
        return results

    def fetch_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """未約定注文一覧を取得する。

        Args:
            symbol: シンボル（省略時は全銘柄）

        Returns:
            未約定注文リスト
        """
        from alpaca.trading.requests import GetOrdersRequest  # type: ignore
        from alpaca.trading.enums import QueryOrderStatus  # type: ignore

        client = self._get_trading_client()

        req_kwargs: Dict[str, Any] = {"status": QueryOrderStatus.OPEN}
        if symbol:
            req_kwargs["symbols"] = [self._normalize_symbol(symbol)]

        req = GetOrdersRequest(**req_kwargs)
        orders = client.get_orders(req)

        return [
            {
                "id": str(order.id),
                "symbol": str(order.symbol),
                "side": "buy" if "buy" in str(order.side).lower() else "sell",
                "amount": float(order.qty or 0),
                "price": float(order.limit_price or 0),
                "filled": float(order.filled_qty or 0),
                "status": "open",
                "info": {"paper": self._paper},
            }
            for order in orders
        ]
