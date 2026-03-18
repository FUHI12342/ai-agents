"""ニュース・センチメントデータ集約モジュール。

複数のデータソースからニュースとセンチメントを取得・スコアリングする。

データソース:
    - NewsAPI (NEWSAPI_KEY env var がある場合)
    - Google News RSS（フォールバック）
    - Alternative.me Fear & Greed Index（暗号資産用）
    - Yahoo Finance RSS（日本株用）

センチメントスコア: -1.0（極度の恐怖） ～ +1.0（極度の貪欲）
"""

import os
import json
import time
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field

# ポジティブ／ネガティブキーワード（金融ドメイン特化）
_POSITIVE_WORDS = frozenset([
    # 英語
    "surge", "rally", "gain", "rise", "bull", "bullish", "growth", "profit",
    "beat", "exceed", "record", "strong", "upgrade", "buy", "outperform",
    "positive", "optimistic", "recovery", "rebound", "breakout", "momentum",
    "upbeat", "robust", "soar", "jump", "spike", "boom",
    # 日本語
    "上昇", "急騰", "反発", "買い", "強気", "好調", "黒字", "増益", "増収",
    "最高値", "最高益", "回復", "好業績", "成長", "割安", "上方修正",
])

_NEGATIVE_WORDS = frozenset([
    # 英語
    "crash", "plunge", "fall", "drop", "bear", "bearish", "loss", "decline",
    "miss", "disappoint", "weak", "downgrade", "sell", "underperform",
    "negative", "pessimistic", "fear", "panic", "collapse", "tumble",
    "slump", "recession", "inflation", "risk", "concern", "warning",
    # 日本語
    "下落", "急落", "売り", "弱気", "赤字", "減益", "減収", "最安値",
    "悪化", "懸念", "リスク", "警告", "不安", "危機", "下方修正", "損失",
])

_DEFAULT_TIMEOUT_SEC = 10
_DEFAULT_RETRY_MAX = 2
_DEFAULT_RETRY_BASE_SEC = 1.0


def _retry_get(url: str, headers: Optional[Dict[str, str]] = None,
               timeout: int = _DEFAULT_TIMEOUT_SEC,
               retry_max: int = _DEFAULT_RETRY_MAX,
               retry_base_sec: float = _DEFAULT_RETRY_BASE_SEC) -> bytes:
    """GETリクエストをリトライ付きで実行する"""
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    last_err: Exception = RuntimeError("No attempts made")
    for attempt in range(retry_max):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
        if attempt < retry_max - 1:
            time.sleep(retry_base_sec * (2 ** attempt))
    raise RuntimeError(f"HTTP GET failed after {retry_max} attempts: {last_err}") from last_err


@dataclass(frozen=True)
class NewsItem:
    """ニュース記事のイミュータブルデータクラス"""
    title: str
    description: str
    url: str
    published_at: str
    source: str
    sentiment_score: float = 0.0  # -1.0 ～ +1.0


@dataclass(frozen=True)
class SentimentResult:
    """センチメント集計結果のイミュータブルデータクラス"""
    score: float          # -1.0 ～ +1.0 の総合スコア
    label: str            # "Extreme Fear" | "Fear" | "Neutral" | "Greed" | "Extreme Greed"
    news_count: int       # 分析したニュース件数
    positive_count: int   # ポジティブ記事数
    negative_count: int   # ネガティブ記事数
    sources: List[str]    # 利用したデータソース
    timestamp: str        # ISO8601 タイムスタンプ
    raw_news: List[NewsItem] = field(default_factory=list)


def _score_text(text: str) -> float:
    """テキストのセンチメントスコアを計算する (-1.0 ～ +1.0)。

    ポジティブ・ネガティブキーワードのカウント差を正規化して返す。
    """
    if not text:
        return 0.0

    lower = text.lower()
    pos_count = sum(1 for w in _POSITIVE_WORDS if w in lower)
    neg_count = sum(1 for w in _NEGATIVE_WORDS if w in lower)

    total = pos_count + neg_count
    if total == 0:
        return 0.0

    return (pos_count - neg_count) / total


def _label_from_score(score: float) -> str:
    """スコアからラベルに変換する"""
    if score <= -0.6:
        return "Extreme Fear"
    elif score <= -0.2:
        return "Fear"
    elif score <= 0.2:
        return "Neutral"
    elif score <= 0.6:
        return "Greed"
    else:
        return "Extreme Greed"


def fetch_fear_greed_index() -> Dict[str, Any]:
    """Alternative.me から暗号資産 Fear & Greed Index を取得する。

    APIキー不要・無料。

    Returns:
        {"value": 0-100, "label": str, "score": -1.0 ～ +1.0, "timestamp": str}
    """
    url = "https://api.alternative.me/fng/?limit=1&format=json"
    try:
        raw = _retry_get(url)
        data = json.loads(raw.decode("utf-8"))
        entry = data.get("data", [{}])[0]
        value = int(entry.get("value", 50))
        label = entry.get("value_classification", "Neutral")
        # 0-100 → -1.0 ～ +1.0 に正規化
        score = (value - 50) / 50.0
        return {
            "value": value,
            "label": label,
            "score": round(score, 4),
            "timestamp": entry.get("timestamp", datetime.now(timezone.utc).isoformat()),
            "source": "alternative.me",
        }
    except Exception as e:
        return {
            "value": 50,
            "label": "Neutral",
            "score": 0.0,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": "alternative.me",
            "error": str(e),
        }


def _parse_rss_items(xml_bytes: bytes, source_name: str) -> List[NewsItem]:
    """RSS XMLを簡易パースしてNewsItemリストを返す。

    標準ライブラリのみ使用（xml.etree.ElementTree）。
    """
    import xml.etree.ElementTree as ET

    items: List[NewsItem] = []
    try:
        root = ET.fromstring(xml_bytes.decode("utf-8", errors="replace"))
        # RSS 2.0 と Atom 両対応
        namespace = {"atom": "http://www.w3.org/2005/Atom"}
        rss_items = root.findall(".//item")
        if not rss_items:
            rss_items = root.findall(".//atom:entry", namespace)

        for item in rss_items:
            title_el = item.find("title")

            title = title_el.text.strip() if title_el is not None and title_el.text else ""
            desc_el_found = item.find("description")
            if desc_el_found is None:
                desc_el_found = item.find("{http://www.w3.org/2005/Atom}summary")
            description = desc_el_found.text.strip() if desc_el_found is not None and desc_el_found.text else ""

            link_el_found = item.find("link")
            if link_el_found is None:
                link_el_found = item.find("{http://www.w3.org/2005/Atom}link")
            if link_el_found is not None:
                url = link_el_found.text.strip() if link_el_found.text else link_el_found.get("href", "")
            else:
                url = ""

            pub_el_found = item.find("pubDate")
            if pub_el_found is None:
                pub_el_found = item.find("{http://www.w3.org/2005/Atom}published")
            published_at = pub_el_found.text.strip() if pub_el_found is not None and pub_el_found.text else ""
            score = _score_text(f"{title} {description}")

            items.append(NewsItem(
                title=title,
                description=description,
                url=url,
                published_at=published_at,
                source=source_name,
                sentiment_score=score,
            ))
    except ET.ParseError:
        pass

    return items


def fetch_google_news_rss(query: str, language: str = "en") -> List[NewsItem]:
    """Google News RSS フィードからニュースを取得する（APIキー不要）。

    Args:
        query: 検索クエリ（例: 'Bitcoin', 'トヨタ 決算'）
        language: 言語コード（'en' or 'ja'）

    Returns:
        NewsItemのリスト。
    """
    encoded_query = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={encoded_query}&hl={language}&gl=JP&ceid=JP:{language}"
    try:
        raw = _retry_get(url)
        return _parse_rss_items(raw, "Google News RSS")
    except Exception:
        return []


def fetch_newsapi(
    query: str,
    language: str = "en",
    page_size: int = 20,
) -> List[NewsItem]:
    """NewsAPI.org からニュースを取得する（APIキー必要）。

    環境変数 NEWSAPI_KEY が設定されている場合のみ利用可能。

    Args:
        query: 検索クエリ
        language: 言語コード
        page_size: 取得件数（最大100）

    Returns:
        NewsItemのリスト。APIキーがない場合は空リスト。
    """
    api_key = os.getenv("NEWSAPI_KEY", "")
    if not api_key:
        return []

    params = urllib.parse.urlencode({
        "q": query,
        "language": language,
        "pageSize": str(page_size),
        "sortBy": "publishedAt",
        "apiKey": api_key,
    })
    url = f"https://newsapi.org/v2/everything?{params}"

    try:
        raw = _retry_get(url, headers={"Accept": "application/json"})
        data = json.loads(raw.decode("utf-8"))
        items = []
        for article in data.get("articles", []):
            title = article.get("title", "") or ""
            description = article.get("description", "") or ""
            score = _score_text(f"{title} {description}")
            items.append(NewsItem(
                title=title,
                description=description,
                url=article.get("url", ""),
                published_at=article.get("publishedAt", ""),
                source=article.get("source", {}).get("name", "NewsAPI"),
                sentiment_score=score,
            ))
        return items
    except Exception:
        return []


def fetch_yahoo_finance_rss(symbol: str) -> List[NewsItem]:
    """Yahoo Finance RSS から個別銘柄ニュースを取得する（APIキー不要）。

    Args:
        symbol: ティッカーシンボル（例: 'AAPL', '7203.T'）

    Returns:
        NewsItemのリスト。
    """
    url = f"https://finance.yahoo.com/rss/headline?s={symbol}"
    try:
        raw = _retry_get(url)
        return _parse_rss_items(raw, f"Yahoo Finance ({symbol})")
    except Exception:
        return []


class NewsSentimentClient:
    """ニュース・センチメント集約クライアント。

    複数のデータソースを自動的に使い分け、センチメントスコアを集計する。
    """

    def __init__(
        self,
        timeout_sec: int = _DEFAULT_TIMEOUT_SEC,
        retry_max: int = _DEFAULT_RETRY_MAX,
    ):
        self.timeout_sec = timeout_sec
        self.retry_max = retry_max

    def get_sentiment(
        self,
        query: str,
        language: str = "en",
        include_fear_greed: bool = True,
        max_articles: int = 50,
    ) -> SentimentResult:
        """クエリに関するセンチメントを取得・集計する。

        NewsAPIが利用できる場合はそちらを優先、なければGoogle News RSSを使用する。

        Args:
            query: 検索クエリ（例: 'Bitcoin', 'Apple stock'）
            language: 言語コード
            include_fear_greed: Fear & Greed Indexをスコアに混合するか
            max_articles: 分析する最大記事数

        Returns:
            SentimentResult
        """
        all_news: List[NewsItem] = []
        sources_used: List[str] = []

        # 1. NewsAPI（APIキーがある場合）
        newsapi_items = fetch_newsapi(query, language, min(max_articles, 100))
        if newsapi_items:
            all_news.extend(newsapi_items[:max_articles])
            sources_used.append("NewsAPI")

        # 2. Google News RSS（フォールバックまたは補完）
        if len(all_news) < max_articles:
            rss_items = fetch_google_news_rss(query, language)
            remaining = max_articles - len(all_news)
            all_news.extend(rss_items[:remaining])
            if rss_items:
                sources_used.append("Google News RSS")

        # センチメントスコア計算
        if all_news:
            avg_score = sum(item.sentiment_score for item in all_news) / len(all_news)
        else:
            avg_score = 0.0

        positive_count = sum(1 for item in all_news if item.sentiment_score > 0)
        negative_count = sum(1 for item in all_news if item.sentiment_score < 0)

        # Fear & Greed Indexを混合（暗号資産の場合に有効）
        final_score = avg_score
        if include_fear_greed:
            fg_data = fetch_fear_greed_index()
            fg_score = fg_data.get("score", 0.0)
            # ニュース70% + Fear&Greed 30% の加重平均
            final_score = avg_score * 0.7 + fg_score * 0.3
            sources_used.append("Fear & Greed Index (alternative.me)")

        return SentimentResult(
            score=round(final_score, 4),
            label=_label_from_score(final_score),
            news_count=len(all_news),
            positive_count=positive_count,
            negative_count=negative_count,
            sources=sources_used,
            timestamp=datetime.now(timezone.utc).isoformat(),
            raw_news=all_news,
        )

    def get_stock_sentiment(self, symbol: str, company_name: Optional[str] = None) -> SentimentResult:
        """個別株のセンチメントを取得する。

        Args:
            symbol: ティッカーシンボル（例: '7203.T', 'AAPL'）
            company_name: 社名（例: 'Toyota'）。指定するとGoogle News検索も実行。

        Returns:
            SentimentResult
        """
        all_news: List[NewsItem] = []
        sources_used: List[str] = []

        # Yahoo Finance RSS
        yahoo_items = fetch_yahoo_finance_rss(symbol)
        all_news.extend(yahoo_items)
        if yahoo_items:
            sources_used.append(f"Yahoo Finance RSS ({symbol})")

        # 社名でGoogle News検索
        if company_name:
            rss_items = fetch_google_news_rss(company_name, language="ja" if ".T" in symbol else "en")
            all_news.extend(rss_items[:20])
            if rss_items:
                sources_used.append("Google News RSS")

        if all_news:
            avg_score = sum(item.sentiment_score for item in all_news) / len(all_news)
        else:
            avg_score = 0.0

        positive_count = sum(1 for item in all_news if item.sentiment_score > 0)
        negative_count = sum(1 for item in all_news if item.sentiment_score < 0)

        return SentimentResult(
            score=round(avg_score, 4),
            label=_label_from_score(avg_score),
            news_count=len(all_news),
            positive_count=positive_count,
            negative_count=negative_count,
            sources=sources_used,
            timestamp=datetime.now(timezone.utc).isoformat(),
            raw_news=all_news,
        )
