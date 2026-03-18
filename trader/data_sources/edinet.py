"""EDINET API v2 client for Japanese financial disclosures.

API docs: https://disclosure2.edinet-fsa.go.jp/weee0010.aspx
Free: 書類一覧、XBRL/PDFダウンロード
Requires: EDINET_API_KEY env var (EDINETサイトで取得)

主なドキュメントタイプコード:
    1: 有価証券報告書
    2: 有価証券報告書（外国企業）
    3: 半期報告書
    4: 四半期報告書
    5: 訂正有価証券報告書
   10: 大量保有報告書
   15: 内部統制報告書
   30: 臨時報告書

参考: https://disclosure2.edinet-fsa.go.jp/WZEK0040.aspx
"""

import os
import json
import time
import urllib.request
import urllib.error
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

BASE_URL = "https://disclosure.edinet-fsa.go.jp/api/v2"

# ドキュメントタイプ別ラベル（参照用）
DOC_TYPE_LABELS: Dict[str, str] = {
    "1": "有価証券報告書",
    "2": "有価証券報告書（外国企業）",
    "3": "半期報告書",
    "4": "四半期報告書",
    "5": "訂正有価証券報告書",
    "10": "大量保有報告書",
    "15": "内部統制報告書",
    "30": "臨時報告書",
    "140": "有価証券届出書",
    "180": "意見表明報告書",
}

_DEFAULT_RETRY_MAX = 3
_DEFAULT_RETRY_BASE_SEC = 1.0
_DEFAULT_TIMEOUT_SEC = 30  # PDFダウンロードは時間がかかる場合がある


def _retry_request(fn, retry_max: int = _DEFAULT_RETRY_MAX, retry_base_sec: float = _DEFAULT_RETRY_BASE_SEC):
    """指数バックオフでリトライ（4xxはリトライしない）"""
    last_err: Exception = RuntimeError("No attempts made")
    for attempt in range(retry_max):
        try:
            return fn()
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500:
                body = e.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"EDINET API HTTP {e.code}: {body}") from e
            last_err = e
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
        if attempt < retry_max - 1:
            time.sleep(retry_base_sec * (2 ** attempt))
    raise RuntimeError(f"EDINET API request failed after {retry_max} attempts: {last_err}") from last_err


class EdinetClient:
    """EDINET API v2 クライアント。

    環境変数 EDINET_API_KEY が必要。
    APIキーなしでも書類一覧取得はできるが、レート制限が厳しい。
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        retry_max: int = _DEFAULT_RETRY_MAX,
        retry_base_sec: float = _DEFAULT_RETRY_BASE_SEC,
        timeout_sec: int = _DEFAULT_TIMEOUT_SEC,
    ):
        self.api_key = api_key or os.getenv("EDINET_API_KEY", "")
        self.retry_max = retry_max
        self.retry_base_sec = retry_base_sec
        self.timeout_sec = timeout_sec

        if not self.api_key:
            import warnings
            warnings.warn(
                "EDINET_API_KEY not set. Some endpoints may be rate-limited. "
                "Get your key at https://disclosure2.edinet-fsa.go.jp/",
                stacklevel=2,
            )

    def _build_params(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        """共通クエリパラメータを構築する"""
        params: Dict[str, str] = {}
        if self.api_key:
            params["Subscription-Key"] = self.api_key
        if extra:
            params.update(extra)
        return params

    def _get_json(self, endpoint: str, params: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """JSON GETリクエスト"""
        all_params = self._build_params(params)
        query = "&".join(f"{k}={v}" for k, v in all_params.items())
        url = f"{BASE_URL}/{endpoint}" + (f"?{query}" if query else "")
        req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")

        def _do():
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8"))

        return _retry_request(_do, self.retry_max, self.retry_base_sec)

    def _get_bytes(self, endpoint: str, params: Optional[Dict[str, str]] = None) -> bytes:
        """バイナリ GETリクエスト（PDF/ZIPダウンロード）"""
        all_params = self._build_params(params)
        query = "&".join(f"{k}={v}" for k, v in all_params.items())
        url = f"{BASE_URL}/{endpoint}" + (f"?{query}" if query else "")
        req = urllib.request.Request(url, method="GET")

        def _do():
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                return resp.read()

        return _retry_request(_do, self.retry_max, self.retry_base_sec)

    def get_document_list(
        self,
        date: str,
        doc_type: str = "2",
    ) -> List[Dict[str, Any]]:
        """指定日の提出書類一覧を取得する。

        Args:
            date: 提出日 'YYYY-MM-DD'
            doc_type: "1" = メタデータのみ, "2" = 書類一覧含む（デフォルト）

        Returns:
            書類情報のリスト。各要素は docID, edinetCode, filerName, docDescription 等を含む。
        """
        data = self._get_json("documents.json", {"date": date, "type": doc_type})
        results = data.get("results", [])
        return results

    def download_document(
        self,
        doc_id: str,
        doc_type: int = 1,
    ) -> bytes:
        """書類をダウンロードする。

        Args:
            doc_id: 書類管理番号 (例: 'S100ABCD')
            doc_type: 1=提出本文書・監査報告書(ZIP), 2=提出本文書・監査報告書(PDF),
                      3=添付文書・監査報告書(ZIP), 4=添付文書・監査報告書(PDF),
                      5=決算短信(ZIP)

        Returns:
            ダウンロードしたバイト列 (ZIP or PDF)。
        """
        return self._get_bytes(f"documents/{doc_id}", {"type": str(doc_type)})

    def get_company_filings(
        self,
        edinet_code: str,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """EDINETコードで企業の提出書類一覧を検索する。

        日付範囲を指定しない場合は過去30日間を対象とする。

        Args:
            edinet_code: EDINETコード例 'E02144' (トヨタ自動車)
            date_from: 開始日 'YYYY-MM-DD'
            date_to: 終了日 'YYYY-MM-DD'

        Returns:
            該当企業の書類リスト。
        """
        if date_to is None:
            date_to = datetime.now().strftime("%Y-%m-%d")
        if date_from is None:
            date_from = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")

        # EDINETは日付単位でしか一覧取得できないため日付ループ
        filings: List[Dict[str, Any]] = []
        current = datetime.strptime(date_from, "%Y-%m-%d")
        end = datetime.strptime(date_to, "%Y-%m-%d")

        while current <= end:
            date_str = current.strftime("%Y-%m-%d")
            try:
                docs = self.get_document_list(date_str)
                matching = [d for d in docs if d.get("edinetCode") == edinet_code]
                filings.extend(matching)
            except RuntimeError:
                pass  # 土日祝等でデータがない日はスキップ
            current += timedelta(days=1)

        return filings

    def search_filings(
        self,
        company_name: str,
        doc_type_label: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """社名と書類種別で提出書類を検索する。

        Args:
            company_name: 社名（部分一致、大文字小文字区別なし）
            doc_type_label: 書類種別名（例: '有価証券報告書'）。省略時は全種別。
            date_from: 開始日 'YYYY-MM-DD'
            date_to: 終了日 'YYYY-MM-DD'

        Returns:
            マッチした書類リスト。
        """
        if date_to is None:
            date_to = datetime.now().strftime("%Y-%m-%d")
        if date_from is None:
            date_from = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")

        results: List[Dict[str, Any]] = []
        current = datetime.strptime(date_from, "%Y-%m-%d")
        end = datetime.strptime(date_to, "%Y-%m-%d")
        name_lower = company_name.lower()

        while current <= end:
            date_str = current.strftime("%Y-%m-%d")
            try:
                docs = self.get_document_list(date_str)
                for doc in docs:
                    filer = doc.get("filerName", "").lower()
                    if name_lower not in filer:
                        continue
                    if doc_type_label:
                        if doc_type_label not in doc.get("docDescription", ""):
                            continue
                    results.append(doc)
            except RuntimeError:
                pass
            current += timedelta(days=1)

        return results
