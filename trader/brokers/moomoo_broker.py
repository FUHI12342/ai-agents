"""moomoo OpenAPI ブローカー（米国株取引）。

moomoo OpenAPI は、moomoo証券（富途証券）が提供するトレーディング API です。
ローカルで OpenD ゲートウェイを起動し、そこに接続して取引を行います。

前提条件:
    pip install moomoo-api
    OpenD ゲートウェイが起動していること（https://openapi.moomoo.com/moomoo-api-doc/）

環境変数:
    MOOMOO_HOST: OpenDホスト（デフォルト: 127.0.0.1）
    MOOMOO_PORT: OpenDポート（デフォルト: 11111）
    MOOMOO_TRADE_PASSWORD: 取引パスワード
    MOOMOO_PAPER: 'true' でペーパートレーディングモード

対応市場:
    - 米国株（NYSE, NASDAQ）
    - 香港株、A株（設定次第）
    - ペーパートレーディング

注意: OpenD 起動時はインターネット接続とログインが必要です。
"""

import os
import time
from typing import Any, Dict, List, Optional

from ..config import TraderConfig

_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 11111


class MoomooBroker:
    """moomoo OpenAPI ブローカー（Broker Protocol 準拠）。

    moomoo-api SDK を使用して OpenD ゲートウェイに接続する。
    """

    def __init__(
        self,
        config: TraderConfig,
        host: Optional[str] = None,
        port: Optional[int] = None,
        paper_trading: Optional[bool] = None,
    ):
        self.config = config
        self._host = host or os.getenv("MOOMOO_HOST", _DEFAULT_HOST)
        self._port = port or int(os.getenv("MOOMOO_PORT", str(_DEFAULT_PORT)))
        self._trade_password = os.getenv("MOOMOO_TRADE_PASSWORD", "")

        # ペーパートレーディングモード判定
        env_paper = os.getenv("MOOMOO_PAPER", "").lower()
        if paper_trading is not None:
            self._paper = paper_trading
        else:
            self._paper = env_paper in ("true", "1", "yes") or config.trader_mode == "paper"

        self._quote_ctx = None
        self._trade_ctx = None
        self._trd_env = None
        self._moomoo = None  # moomoo モジュールキャッシュ

    def _import_moomoo(self):
        """moomoo-api を遅延インポートする"""
        if self._moomoo is not None:
            return self._moomoo
        try:
            import moomoo as ft  # type: ignore
            self._moomoo = ft
            return ft
        except ImportError:
            raise ImportError(
                "moomoo-api がインストールされていません。\n"
                "pip install moomoo-api を実行してください。\n"
                "https://openapi.moomoo.com/moomoo-api-doc/"
            )

    def _get_quote_ctx(self):
        """QuoteContext（相場データ）を取得する"""
        if self._quote_ctx is not None:
            return self._quote_ctx
        ft = self._import_moomoo()
        ctx = ft.OpenQuoteContext(host=self._host, port=self._port)
        self._quote_ctx = ctx
        return ctx

    def _get_trade_ctx(self):
        """TradeContext（注文）を取得する"""
        if self._trade_ctx is not None:
            return self._trade_ctx
        ft = self._import_moomoo()
        if self._paper:
            ctx = ft.OpenSecTradeContext(
                filter_trdmarket=ft.TrdMarket.US,
                host=self._host,
                port=self._port,
                security_firm=ft.SecurityFirm.FUTUINC,
                is_encrypt=False,
            )
        else:
            ctx = ft.OpenSecTradeContext(
                filter_trdmarket=ft.TrdMarket.US,
                host=self._host,
                port=self._port,
                security_firm=ft.SecurityFirm.FUTUINC,
            )
        self._trade_ctx = ctx
        return ctx

    def _get_trd_env(self):
        """取引環境（本番/ペーパー）を返す"""
        if self._trd_env is not None:
            return self._trd_env
        ft = self._import_moomoo()
        self._trd_env = ft.TrdEnv.SIMULATE if self._paper else ft.TrdEnv.REAL
        return self._trd_env

    @staticmethod
    def _to_moomoo_code(symbol: str) -> str:
        """シンボルを moomoo フォーマットに変換する。

        例: 'AAPL' → 'US.AAPL'
            'US.AAPL' → 'US.AAPL' (そのまま)
        """
        if "." not in symbol:
            return f"US.{symbol}"
        return symbol

    def _check_ret(self, ret, data, op: str):
        """moomoo APIの戻り値をチェックし、エラー時は例外を投げる"""
        ft = self._import_moomoo()
        if ret != ft.RET_OK:
            raise RuntimeError(f"moomoo {op} failed: {data}")
        return data

    def fetch_ticker(self, symbol: str) -> Dict[str, Any]:
        """リアルタイム株価を取得する。

        Args:
            symbol: ティッカーシンボル（例: 'AAPL', 'US.AAPL'）

        Returns:
            ticker dict (symbol, bid, ask, last, volume, timestamp)
        """
        ft = self._import_moomoo()
        ctx = self._get_quote_ctx()
        code = self._to_moomoo_code(symbol)
        ret, data = ctx.get_stock_quote([code])
        self._check_ret(ret, data, "get_stock_quote")

        row = data.iloc[0]
        return {
            "symbol": symbol,
            "bid": float(row.get("bid_price", 0) or 0),
            "ask": float(row.get("ask_price", 0) or 0),
            "last": float(row.get("last_done", 0) or 0),
            "volume": float(row.get("volume", 0) or 0),
            "timestamp": str(row.get("update_time", "")),
            "info": row.to_dict(),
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
        ctx = self._get_trade_ctx()
        trd_env = self._get_trd_env()
        ret, data = ctx.accinfo_query(trd_env=trd_env, currency="USD")
        self._check_ret(ret, data, "accinfo_query")

        row = data.iloc[0]
        available_cash = float(row.get("available_funds", 0) or 0)
        total_assets = float(row.get("total_assets", 0) or 0)

        return {
            "USD": {
                "free": available_cash,
                "used": total_assets - available_cash,
                "total": total_assets,
            },
            "free": {"USD": available_cash},
            "used": {"USD": total_assets - available_cash},
            "total": {"USD": total_assets},
            "info": row.to_dict(),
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
            params: 追加パラメータ

        Returns:
            注文結果 dict
        """
        ft = self._import_moomoo()
        ctx = self._get_trade_ctx()
        trd_env = self._get_trd_env()
        code = self._to_moomoo_code(symbol)

        trd_side = ft.TrdSide.BUY if side == "buy" else ft.TrdSide.SELL

        if type == "market":
            order_type = ft.OrderType.MARKET
            order_price = 0.0
        elif type == "limit":
            if price is None:
                raise ValueError("指値注文には price が必要です")
            order_type = ft.OrderType.NORMAL  # 指値
            order_price = float(price)
        else:
            raise ValueError(f"未対応の注文タイプ: {type}")

        ret, data = ctx.place_order(
            price=order_price,
            qty=int(amount),
            code=code,
            trd_side=trd_side,
            order_type=order_type,
            trd_env=trd_env,
        )
        self._check_ret(ret, data, "place_order")

        row = data.iloc[0]
        order_id = str(row.get("order_id", ""))

        return {
            "id": order_id,
            "symbol": symbol,
            "type": type,
            "side": side,
            "amount": amount,
            "price": price,
            "status": "open",
            "info": row.to_dict(),
        }

    def fetch_order(self, id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """注文状態を取得する。

        Args:
            id: 注文ID
            symbol: シンボル（省略可）

        Returns:
            注文ステータス dict
        """
        ft = self._import_moomoo()
        ctx = self._get_trade_ctx()
        trd_env = self._get_trd_env()
        ret, data = ctx.order_list_query(order_id=id, trd_env=trd_env)
        self._check_ret(ret, data, "order_list_query")

        if data.empty:
            return {"id": id, "status": "unknown"}

        row = data.iloc[0]
        order_status = str(row.get("order_status", ""))
        # FILLED_ALL, CANCELLED_ALL は closed
        status = "closed" if "FILLED" in order_status or "CANCELLED" in order_status else "open"

        return {
            "id": id,
            "symbol": symbol or str(row.get("code", "")),
            "side": "buy" if str(row.get("trd_side", "")) == "BUY" else "sell",
            "amount": float(row.get("qty", 0) or 0),
            "price": float(row.get("price", 0) or 0),
            "filled": float(row.get("dealt_qty", 0) or 0),
            "remaining": float(row.get("qty", 0) or 0) - float(row.get("dealt_qty", 0) or 0),
            "status": status,
            "info": row.to_dict(),
        }

    def cancel_order(self, id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """注文を取消する。

        Args:
            id: 注文ID
            symbol: シンボル（省略可）

        Returns:
            取消結果 dict
        """
        ft = self._import_moomoo()
        ctx = self._get_trade_ctx()
        trd_env = self._get_trd_env()
        ret, data = ctx.modify_order(
            modify_order_op=ft.ModifyOrderOp.CANCEL,
            order_id=id,
            qty=0,
            price=0,
            trd_env=trd_env,
        )
        self._check_ret(ret, data, "cancel_order")
        return {"id": id, "status": "canceled", "info": data}

    def fetch_my_trades(
        self,
        symbol: Optional[str] = None,
        since: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """約定履歴を取得する。

        Args:
            symbol: シンボル（省略時は全銘柄）
            since: 開始タイムスタンプ（ms、現在は無視）
            limit: 取得件数上限

        Returns:
            約定リスト
        """
        ctx = self._get_trade_ctx()
        trd_env = self._get_trd_env()

        kwargs: Dict[str, Any] = {"trd_env": trd_env}
        if symbol:
            kwargs["code"] = self._to_moomoo_code(symbol)

        ret, data = ctx.deal_list_query(**kwargs)
        self._check_ret(ret, data, "deal_list_query")

        results = []
        for _, row in data.iterrows():
            results.append({
                "id": str(row.get("deal_id", "")),
                "symbol": str(row.get("code", "")),
                "side": "buy" if str(row.get("trd_side", "")) == "BUY" else "sell",
                "amount": float(row.get("qty", 0) or 0),
                "price": float(row.get("price", 0) or 0),
                "timestamp": str(row.get("create_time", "")),
                "info": row.to_dict(),
            })

        if limit:
            results = results[:limit]
        return results

    def fetch_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """未約定注文一覧を取得する。

        Args:
            symbol: シンボル（省略時は全銘柄）

        Returns:
            未約定注文リスト
        """
        ft = self._import_moomoo()
        ctx = self._get_trade_ctx()
        trd_env = self._get_trd_env()

        kwargs: Dict[str, Any] = {"trd_env": trd_env}
        if symbol:
            kwargs["code"] = self._to_moomoo_code(symbol)

        ret, data = ctx.order_list_query(**kwargs)
        self._check_ret(ret, data, "order_list_query")

        results = []
        for _, row in data.iterrows():
            status = str(row.get("order_status", ""))
            if "FILLED" in status or "CANCELLED" in status or "FAILED" in status:
                continue
            results.append({
                "id": str(row.get("order_id", "")),
                "symbol": str(row.get("code", "")),
                "side": "buy" if str(row.get("trd_side", "")) == "BUY" else "sell",
                "amount": float(row.get("qty", 0) or 0),
                "price": float(row.get("price", 0) or 0),
                "filled": float(row.get("dealt_qty", 0) or 0),
                "status": "open",
                "info": row.to_dict(),
            })
        return results

    def close(self):
        """OpenD 接続をクリーンアップする"""
        if self._quote_ctx is not None:
            self._quote_ctx.close()
            self._quote_ctx = None
        if self._trade_ctx is not None:
            self._trade_ctx.close()
            self._trade_ctx = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
