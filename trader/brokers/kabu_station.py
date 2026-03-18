"""kabuステーション API ブローカー（日本株取引）。

kabuステーション® API は、auカブコム証券のデスクトップアプリ
「kabuステーション®」が提供するローカルREST APIです。

前提条件:
    - kabuステーション® が localhost で起動していること
    - API接続設定でパスワードが設定されていること

環境変数:
    KABU_API_PASSWORD: kabuステーション APIパスワード
    KABU_API_HOST: ホスト（デフォルト: localhost）
    KABU_API_PORT: ポート（デフォルト: 18080）

参考:
    https://kabucom.github.io/kabusapi/ptal/index.html
    https://github.com/kabucom/kabusapi

対応取引:
    - 現物株式
    - 信用取引
    - 板情報、残高照会
"""

import json
import os
import time
import urllib.request
import urllib.error
from typing import Any, Dict, List, Optional

from ..config import TraderConfig

_DEFAULT_HOST = "localhost"
_DEFAULT_PORT = 18080
_DEFAULT_TIMEOUT_SEC = 15
_DEFAULT_RETRY_MAX = 3
_DEFAULT_RETRY_BASE_SEC = 1.0

# 売買区分
SIDE_BUY = 1
SIDE_SELL = 2

# 執行条件
FRONT_TYPE_MARKET = 1    # 成行
FRONT_TYPE_LIMIT = 2     # 指値
FRONT_TYPE_BEST = 3      # 最良気配


def _retry(fn, retry_max: int = _DEFAULT_RETRY_MAX, retry_base_sec: float = _DEFAULT_RETRY_BASE_SEC):
    """指数バックオフでリトライ（4xxはリトライしない）"""
    last_err: Exception = RuntimeError("No attempts made")
    for attempt in range(retry_max):
        try:
            return fn()
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500:
                body = e.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"kabuステーション API HTTP {e.code}: {body}") from e
            last_err = e
        except (urllib.error.URLError, TimeoutError, ConnectionRefusedError) as e:
            last_err = e
        if attempt < retry_max - 1:
            time.sleep(retry_base_sec * (2 ** attempt))
    raise RuntimeError(
        f"kabuステーション API request failed after {retry_max} attempts: {last_err}\n"
        "kabuステーション® が起動しているか確認してください。"
    ) from last_err


class KabuStationBroker:
    """kabuステーション® API ブローカー（Broker Protocol 準拠）。

    kabuステーション® は auカブコム証券のデスクトップアプリ。
    APIはローカルREST (http://localhost:18080/kabusapi) として提供される。
    """

    def __init__(
        self,
        config: TraderConfig,
        host: Optional[str] = None,
        port: Optional[int] = None,
    ):
        self.config = config
        self._host = host or os.getenv("KABU_API_HOST", _DEFAULT_HOST)
        self._port = port or int(os.getenv("KABU_API_PORT", str(_DEFAULT_PORT)))
        self._password = os.getenv("KABU_API_PASSWORD", "")
        self._base_url = f"http://{self._host}:{self._port}/kabusapi"
        self._token: str = ""
        self._token_acquired_at: float = 0.0
        self._token_ttl_sec: float = 21600.0  # 6時間（実際の有効期限に合わせて調整）
        self.timeout_sec = config.order_timeout_sec
        self.retry_max = config.retry_max
        self.retry_base_sec = config.retry_base_sec

    def _ensure_token(self) -> str:
        """APIトークンを取得または再利用する。"""
        now = time.time()
        if self._token and (now - self._token_acquired_at) < self._token_ttl_sec:
            return self._token

        if not self._password:
            raise ValueError(
                "KABU_API_PASSWORD env var が設定されていません。"
                "kabuステーション® の API設定でパスワードを確認してください。"
            )

        url = f"{self._base_url}/token"
        payload = json.dumps({"APIPassword": self._password}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        def _post():
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8"))

        data = _retry(_post, self.retry_max, self.retry_base_sec)
        token = data.get("Token", "")
        if not token:
            raise RuntimeError(f"kabuステーション トークン取得失敗: {data}")

        self._token = token
        self._token_acquired_at = now
        return token

    def _request(
        self,
        method: str,
        endpoint: str,
        body: Optional[dict] = None,
    ) -> Any:
        """認証付きAPIリクエスト"""
        token = self._ensure_token()
        url = f"{self._base_url}/{endpoint}"
        data = json.dumps(body).encode("utf-8") if body else None
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "X-API-KEY": token,
            },
            method=method,
        )

        def _do():
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8"))

        return _retry(_do, self.retry_max, self.retry_base_sec)

    @staticmethod
    def _normalize_symbol(symbol: str) -> str:
        """シンボルを kabuステーション 形式に変換する。

        例: '7203' → '7203' (東証プライム)
            '7203.T' → '7203'
        """
        return symbol.replace(".T", "").replace("/", "")

    def fetch_ticker(self, symbol: str) -> Dict[str, Any]:
        """板情報（ティッカー相当）を取得する。

        Args:
            symbol: 銘柄コード（例: '7203', '7203.T'）

        Returns:
            ticker dict (symbol, bid, ask, last, volume, timestamp)
        """
        code = self._normalize_symbol(symbol)
        # exchange: 1=東証, 3=名証, 5=福証, 6=札証
        data = self._request("GET", f"board/{code}@1")
        return {
            "symbol": symbol,
            "bid": float(data.get("BidPrice", 0)),
            "ask": float(data.get("AskPrice", 0)),
            "last": float(data.get("CurrentPrice", 0)),
            "volume": float(data.get("TradingVolume", 0)),
            "timestamp": data.get("CurrentPriceTime", ""),
            "info": data,
        }

    def fetch_last_price(self, symbol: str) -> float:
        """最終約定価格を返す"""
        ticker = self.fetch_ticker(symbol)
        return ticker["last"]

    def fetch_balance(self) -> Dict[str, Any]:
        """口座残高を取得する（現物・余力）。

        Returns:
            dict (free: 買付余力, total: 総資産評価)
        """
        data = self._request("GET", "wallet/cash")
        available = float(data.get("StockAccountWallet", 0))
        return {
            "JPY": {
                "free": available,
                "used": 0.0,
                "total": available,
            },
            "free": {"JPY": available},
            "used": {"JPY": 0.0},
            "total": {"JPY": available},
            "info": data,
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
            symbol: 銘柄コード（例: '7203'）
            type: 'market' または 'limit'
            side: 'buy' または 'sell'
            amount: 株数
            price: 指値価格（type='limit'の場合必須）
            params: 追加パラメータ（FrontType等）

        Returns:
            注文結果 dict
        """
        code = self._normalize_symbol(symbol)
        side_code = SIDE_BUY if side == "buy" else SIDE_SELL

        if type == "market":
            front_type = FRONT_TYPE_MARKET
            order_price = 0
        elif type == "limit":
            if price is None:
                raise ValueError("指値注文には price が必要です")
            front_type = FRONT_TYPE_LIMIT
            order_price = int(price)
        else:
            raise ValueError(f"未対応の注文タイプ: {type} (market または limit を指定してください)")

        body: Dict[str, Any] = {
            "Symbol": code,
            "Exchange": 1,          # 1=東証
            "SecurityType": 1,      # 1=株式
            "Side": str(side_code),
            "CashMargin": 1,        # 1=現物, 2=信用新規
            "DelivType": 2,         # 2=お預かり
            "FundType": "  ",       # 現物
            "AccountType": 4,       # 4=特定
            "Qty": int(amount),
            "FrontType": front_type,
            "Price": order_price,
            "ExpireDay": 0,         # 0=当日
        }
        if params:
            body.update(params)

        result = self._request("POST", "sendorder", body)
        order_id = str(result.get("OrderId", ""))

        return {
            "id": order_id,
            "symbol": symbol,
            "type": type,
            "side": side,
            "amount": amount,
            "price": price,
            "status": "open",
            "info": result,
        }

    def fetch_order(self, id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """注文状態を取得する。

        Args:
            id: 注文番号
            symbol: 銘柄コード（省略可）

        Returns:
            注文ステータス dict
        """
        # 全注文から該当IDを検索
        orders = self._request("GET", f"orders?id={id}")
        if isinstance(orders, list) and orders:
            o = orders[0]
        elif isinstance(orders, dict):
            o = orders
        else:
            return {"id": id, "status": "unknown"}

        state = o.get("State", 0)
        # 3=終了, 5=失効
        status = "closed" if state in (3, 5) else "open"

        return {
            "id": str(o.get("ID", id)),
            "symbol": symbol or o.get("Symbol", ""),
            "side": "buy" if o.get("Side") == "1" else "sell",
            "amount": float(o.get("OrderQty", 0)),
            "price": float(o.get("Price", 0)),
            "filled": float(o.get("CumQty", 0)),
            "remaining": float(o.get("LeavesQty", 0)),
            "status": status,
            "info": o,
        }

    def cancel_order(self, id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """注文を取消する。

        Args:
            id: 注文番号
            symbol: 銘柄コード（省略可）

        Returns:
            取消結果 dict
        """
        body = {"OrderId": int(id), "Password": self._password}
        result = self._request("PUT", "cancelorder", body)
        return {
            "id": id,
            "status": "canceled",
            "info": result,
        }

    def fetch_my_trades(
        self,
        symbol: Optional[str] = None,
        since: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """当日の約定一覧を取得する。

        Args:
            symbol: 銘柄コード（省略時は全銘柄）
            since: 開始タイムスタンプ（ms、現在は無視）
            limit: 取得件数上限（現在は無視）

        Returns:
            約定リスト
        """
        endpoint = "positions"
        if symbol:
            code = self._normalize_symbol(symbol)
            endpoint = f"positions?symbol={code}@1"

        positions = self._request("GET", endpoint)
        if not isinstance(positions, list):
            return []

        return [
            {
                "id": str(p.get("ExecutionID", "")),
                "symbol": p.get("Symbol", ""),
                "side": "buy" if p.get("Side") == "1" else "sell",
                "amount": float(p.get("LeavesQty", 0)),
                "price": float(p.get("Price", 0)),
                "timestamp": p.get("HoldSide", ""),
                "info": p,
            }
            for p in positions
        ]

    def fetch_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """未約定注文一覧を取得する。

        Args:
            symbol: 銘柄コード（省略時は全銘柄）

        Returns:
            未約定注文リスト
        """
        endpoint = "orders?state=1"  # state=1: 未約定
        if symbol:
            code = self._normalize_symbol(symbol)
            endpoint += f"&symbol={code}@1"

        orders = self._request("GET", endpoint)
        if not isinstance(orders, list):
            return []

        return [
            {
                "id": str(o.get("ID", "")),
                "symbol": o.get("Symbol", ""),
                "side": "buy" if o.get("Side") == "1" else "sell",
                "amount": float(o.get("OrderQty", 0)),
                "price": float(o.get("Price", 0)),
                "filled": float(o.get("CumQty", 0)),
                "status": "open",
                "info": o,
            }
            for o in orders
        ]
