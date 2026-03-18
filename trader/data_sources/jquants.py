"""J-Quants API client for Japanese stock market data.

API docs: https://jpx-jquants.com/
Free plan: daily OHLCV, listed info
Premium: financials, earnings

Requires: JQUANTS_MAILADDRESS and JQUANTS_PASSWORD env vars
"""

import os
import json
import time
import urllib.request
import urllib.error
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field

BASE_URL = "https://api.jquants.com/v1"

# リトライ設定
_DEFAULT_RETRY_MAX = 3
_DEFAULT_RETRY_BASE_SEC = 1.0
_DEFAULT_TIMEOUT_SEC = 15


def _retry_request(fn, retry_max: int = _DEFAULT_RETRY_MAX, retry_base_sec: float = _DEFAULT_RETRY_BASE_SEC):
    """指数バックオフでリトライ"""
    last_err: Exception = RuntimeError("No attempts made")
    for attempt in range(retry_max):
        try:
            return fn()
        except urllib.error.HTTPError as e:
            # 4xx はリトライしない
            if 400 <= e.code < 500:
                body = e.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"J-Quants API HTTP {e.code}: {body}") from e
            last_err = e
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
        if attempt < retry_max - 1:
            time.sleep(retry_base_sec * (2 ** attempt))
    raise RuntimeError(f"J-Quants API request failed after {retry_max} attempts: {last_err}") from last_err


@dataclass
class JQuantsClient:
    """J-Quants API client with automatic token management.

    トークンは23時間キャッシュされ、期限切れ前に自動更新される。
    環境変数 JQUANTS_MAILADDRESS と JQUANTS_PASSWORD が必要。
    """

    _id_token: str = field(default="", repr=False)
    _refresh_token: str = field(default="", repr=False)
    _token_expires: datetime = field(default_factory=lambda: datetime.min)
    retry_max: int = _DEFAULT_RETRY_MAX
    retry_base_sec: float = _DEFAULT_RETRY_BASE_SEC
    timeout_sec: int = _DEFAULT_TIMEOUT_SEC

    def _ensure_token(self) -> str:
        """有効なIDトークンを返す。期限切れの場合は再認証する。"""
        if self._id_token and datetime.now() < self._token_expires:
            return self._id_token

        email = os.getenv("JQUANTS_MAILADDRESS", "")
        password = os.getenv("JQUANTS_PASSWORD", "")

        if not email or not password:
            raise ValueError(
                "J-Quants API requires JQUANTS_MAILADDRESS and JQUANTS_PASSWORD env vars. "
                "Register at https://jpx-jquants.com/"
            )

        # Step 1: リフレッシュトークン取得
        auth_url = f"{BASE_URL}/token/auth_user"
        auth_payload = json.dumps({"mailaddress": email, "password": password}).encode("utf-8")
        auth_req = urllib.request.Request(
            auth_url,
            data=auth_payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        def _get_refresh_token():
            with urllib.request.urlopen(auth_req, timeout=self.timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8"))

        auth_data = _retry_request(_get_refresh_token, self.retry_max, self.retry_base_sec)
        refresh_token = auth_data.get("refreshToken", "")
        if not refresh_token:
            raise RuntimeError(f"J-Quants auth failed: no refreshToken in response: {auth_data}")

        # Step 2: IDトークン取得
        token_url = f"{BASE_URL}/token/auth_refresh?refreshtoken={refresh_token}"
        token_req = urllib.request.Request(token_url, method="POST")

        def _get_id_token():
            with urllib.request.urlopen(token_req, timeout=self.timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8"))

        token_data = _retry_request(_get_id_token, self.retry_max, self.retry_base_sec)
        id_token = token_data.get("idToken", "")
        if not id_token:
            raise RuntimeError(f"J-Quants token refresh failed: no idToken in response: {token_data}")

        # イミュータブルパターン：フィールドを更新して新しい状態にする
        object.__setattr__(self, "_id_token", id_token)
        object.__setattr__(self, "_refresh_token", refresh_token)
        object.__setattr__(self, "_token_expires", datetime.now() + timedelta(hours=23))

        return id_token

    def _get(self, endpoint: str, params: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """認証付きGETリクエスト"""
        token = self._ensure_token()
        query = "&".join(f"{k}={v}" for k, v in (params or {}).items())
        url = f"{BASE_URL}/{endpoint}" + (f"?{query}" if query else "")
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {token}"},
            method="GET",
        )

        def _do_request():
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8"))

        return _retry_request(_do_request, self.retry_max, self.retry_base_sec)

    def get_listed_info(
        self,
        code: Optional[str] = None,
        date: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """上場銘柄情報を取得する。

        Args:
            code: 銘柄コード例 '72030' (トヨタ)。省略時は全銘柄。
            date: 基準日 'YYYY-MM-DD'。省略時は最新。

        Returns:
            銘柄情報のリスト。各要素は CompanyName, Code, Sector33Code 等を含む。
        """
        params: Dict[str, str] = {}
        if code:
            params["code"] = code
        if date:
            params["date"] = date
        return self._get("listed/info", params).get("info", [])

    def get_daily_quotes(
        self,
        code: str,
        date_from: str,
        date_to: str,
    ) -> List[Dict[str, Any]]:
        """日次OHLCV（株価四本値）を取得する。

        Args:
            code: 銘柄コード例 '72030'
            date_from: 開始日 'YYYY-MM-DD'
            date_to: 終了日 'YYYY-MM-DD'

        Returns:
            日次株価データのリスト。各要素は Date, Open, High, Low, Close, Volume を含む。
        """
        params = {"code": code, "from": date_from, "to": date_to}
        return self._get("prices/daily_quotes", params).get("daily_quotes", [])

    def get_financial_statements(
        self,
        code: str,
        date: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """財務諸表データを取得する（プレミアムプラン）。

        Args:
            code: 銘柄コード
            date: 基準日 'YYYY-MM-DD'。省略時は最新。

        Returns:
            財務データのリスト。
        """
        params: Dict[str, str] = {"code": code}
        if date:
            params["date"] = date
        return self._get("fins/statements", params).get("statements", [])

    def get_topix(self, date_from: str, date_to: str) -> List[Dict[str, Any]]:
        """TOPIXインデックスデータを取得する。

        Args:
            date_from: 開始日 'YYYY-MM-DD'
            date_to: 終了日 'YYYY-MM-DD'

        Returns:
            TOPIXデータのリスト。各要素は Date, Open, High, Low, Close を含む。
        """
        params = {"from": date_from, "to": date_to}
        return self._get("indices/topix", params).get("topix", [])

    def search_companies(self, keyword: str) -> List[Dict[str, Any]]:
        """社名キーワードで銘柄を検索する（上場銘柄一覧から前方一致で検索）。

        Args:
            keyword: 社名キーワード（大文字小文字区別なし）

        Returns:
            マッチした銘柄情報のリスト。
        """
        all_info = self.get_listed_info()
        kw = keyword.lower()
        return [
            item for item in all_info
            if kw in item.get("CompanyName", "").lower()
            or kw in item.get("CompanyNameEnglish", "").lower()
        ]

    def get_sectors(self) -> List[str]:
        """利用可能な業種コードと名称のサマリを返す。

        Returns:
            業種名のリスト（重複なし）。
        """
        all_info = self.get_listed_info()
        seen: set = set()
        result = []
        for item in all_info:
            name = item.get("Sector33CodeName", "")
            if name and name not in seen:
                seen.add(name)
                result.append(name)
        return result
