"""ニュース記事のセンチメント分析モジュール。

既存の data_sources/news_sentiment.py でニュースを取得し、
FinancialSentimentAnalyzer で高精度なスコアリングを行う。

Returns
-------
SentimentTimeline: 時系列センチメントデータ（シグナル生成に使用）
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..data_sources.news_sentiment import (
    NewsSentimentClient,
    NewsItem,
    SentimentResult,
    fetch_google_news_rss,
    fetch_newsapi,
    fetch_yahoo_finance_rss,
    fetch_fear_greed_index,
)
from .sentiment_analyzer import FinancialSentimentAnalyzer, SentimentScore

logger = logging.getLogger(__name__)

# ニュースキャッシュの最大保持件数
_MAX_CACHE_ITEMS = 200


@dataclass(frozen=True)
class ScoredNewsItem:
    """高精度スコア付きニュース記事。"""
    title: str
    description: str
    url: str
    published_at: str
    source: str
    # data_sources のキーワードスコア
    raw_score: float
    # FinancialSentimentAnalyzer による詳細スコア
    analyzed_score: SentimentScore


@dataclass(frozen=True)
class SentimentSnapshot:
    """特定時点のセンチメントスナップショット。"""
    timestamp: str                    # ISO8601
    score: float                      # -1.0 ~ +1.0 総合スコア
    label: str                        # very_bearish ~ very_bullish
    confidence: float                 # 0.0 ~ 1.0
    news_count: int
    positive_count: int
    negative_count: int
    sources: List[str]
    fear_greed_score: Optional[float] = None
    items: List[ScoredNewsItem] = field(default_factory=list)


@dataclass(frozen=True)
class SentimentTimeline:
    """時系列センチメントデータ。

    バックテストやリアルタイムトレードで参照する。
    """
    symbol: str
    snapshots: List[SentimentSnapshot]
    latest: Optional[SentimentSnapshot]

    @property
    def latest_score(self) -> float:
        """最新センチメントスコアを返す（データなし時は0.0）。"""
        return self.latest.score if self.latest else 0.0

    @property
    def latest_label(self) -> str:
        """最新ラベルを返す。"""
        return self.latest.label if self.latest else "neutral"


class NewsAnalyzer:
    """ニュース取得・センチメント分析の統合クライアント。

    Parameters
    ----------
    method : str
        センチメント分析手法。"keyword" (デフォルト) または "llm"。
    include_fear_greed : bool
        Fear & Greed Indexを混合するか（暗号資産用）。
    fear_greed_weight : float
        Fear & Greed Indexの重み（0.0 ~ 1.0）。デフォルト0.3。
    max_articles : int
        最大取得記事数。
    """

    def __init__(
        self,
        method: str = "keyword",
        include_fear_greed: bool = False,
        fear_greed_weight: float = 0.3,
        max_articles: int = 50,
        timeout_sec: int = 10,
    ) -> None:
        self._method = method
        self._include_fear_greed = include_fear_greed
        self._fear_greed_weight = max(0.0, min(1.0, fear_greed_weight))
        self._max_articles = max_articles
        self._analyzer = FinancialSentimentAnalyzer()
        self._news_client = NewsSentimentClient(timeout_sec=timeout_sec)

    def analyze_symbol(
        self,
        symbol: str,
        company_name: Optional[str] = None,
        language: str = "en",
    ) -> SentimentTimeline:
        """銘柄コード（またはクエリ）のセンチメントを取得・分析する。

        Parameters
        ----------
        symbol : str
            例: "BTCUSDT", "7203.T", "AAPL"
        company_name : str, optional
            社名（Google News検索に使用）。例: "Toyota", "トヨタ"
        language : str
            "en" または "ja"

        Returns
        -------
        SentimentTimeline
        """
        raw_items: List[NewsItem] = []
        sources_used: List[str] = []

        # 1. NewsAPI（APIキーがある場合）
        query = company_name or symbol
        newsapi_items = fetch_newsapi(query, language, min(self._max_articles, 100))
        if newsapi_items:
            raw_items.extend(newsapi_items[:self._max_articles])
            sources_used.append("NewsAPI")

        # 2. Google News RSS（補完またはフォールバック）
        if len(raw_items) < self._max_articles:
            remaining = self._max_articles - len(raw_items)
            rss_items = fetch_google_news_rss(query, language)
            raw_items.extend(rss_items[:remaining])
            if rss_items:
                sources_used.append("Google News RSS")

        # 3. Yahoo Finance RSS（個別株）
        if ".T" in symbol or len(symbol) <= 6:
            yahoo_items = fetch_yahoo_finance_rss(symbol)
            remaining = self._max_articles - len(raw_items)
            raw_items.extend(yahoo_items[:remaining])
            if yahoo_items:
                sources_used.append(f"Yahoo Finance RSS ({symbol})")

        # Fear & Greed Index（暗号資産）
        fear_greed_score: Optional[float] = None
        if self._include_fear_greed:
            fg_data = fetch_fear_greed_index()
            fear_greed_score = fg_data.get("score", 0.0)
            sources_used.append("Fear & Greed Index (alternative.me)")

        # 詳細スコアリング
        scored_items = self._score_items(raw_items)
        snapshot = self._build_snapshot(
            scored_items, sources_used, fear_greed_score
        )

        return SentimentTimeline(
            symbol=symbol,
            snapshots=[snapshot] if snapshot else [],
            latest=snapshot,
        )

    def analyze_query(
        self,
        query: str,
        language: str = "en",
        include_fear_greed: Optional[bool] = None,
    ) -> SentimentTimeline:
        """任意クエリでセンチメントを分析する。

        Parameters
        ----------
        query : str
            例: "Bitcoin", "Apple stock", "日経225"
        language : str
        include_fear_greed : bool, optional
            None の場合はインスタンス設定に従う。
        """
        include_fg = self._include_fear_greed if include_fear_greed is None else include_fear_greed
        raw_result: SentimentResult = self._news_client.get_sentiment(
            query=query,
            language=language,
            include_fear_greed=False,  # 自前でスコアリングするためFalseに
            max_articles=self._max_articles,
        )

        fear_greed_score: Optional[float] = None
        sources = list(raw_result.sources)
        if include_fg:
            fg_data = fetch_fear_greed_index()
            fear_greed_score = fg_data.get("score", 0.0)
            if "Fear & Greed Index (alternative.me)" not in sources:
                sources.append("Fear & Greed Index (alternative.me)")

        scored_items = self._score_items(raw_result.raw_news)
        snapshot = self._build_snapshot(scored_items, sources, fear_greed_score)

        return SentimentTimeline(
            symbol=query,
            snapshots=[snapshot] if snapshot else [],
            latest=snapshot,
        )

    # ------------------------------------------------------------------
    # 内部メソッド
    # ------------------------------------------------------------------

    def _score_items(self, items: List[NewsItem]) -> List[ScoredNewsItem]:
        """NewsItemリストに詳細センチメントスコアを付与する。"""
        scored: List[ScoredNewsItem] = []
        for item in items[:_MAX_CACHE_ITEMS]:
            text = f"{item.title} {item.description}".strip()
            try:
                analyzed = self._analyzer.analyze_text(text, self._method)
            except Exception as exc:
                logger.warning("センチメント分析に失敗: %s", exc)
                analyzed = SentimentScore(0.0, 0.0, "neutral", "keyword",
                                          {"error": str(exc)})
            scored.append(ScoredNewsItem(
                title=item.title,
                description=item.description,
                url=item.url,
                published_at=item.published_at,
                source=item.source,
                raw_score=item.sentiment_score,
                analyzed_score=analyzed,
            ))
        return scored

    def _build_snapshot(
        self,
        scored_items: List[ScoredNewsItem],
        sources: List[str],
        fear_greed_score: Optional[float],
    ) -> Optional[SentimentSnapshot]:
        """スコア済み記事からSentimentSnapshotを生成する。"""
        timestamp = datetime.now(timezone.utc).isoformat()

        if not scored_items:
            if fear_greed_score is not None:
                fg_weight = self._fear_greed_weight
                final_score = fear_greed_score * fg_weight
            else:
                final_score = 0.0

            label = FinancialSentimentAnalyzer._score_to_label(final_score)
            return SentimentSnapshot(
                timestamp=timestamp,
                score=round(final_score, 4),
                label=label,
                confidence=0.0,
                news_count=0,
                positive_count=0,
                negative_count=0,
                sources=sources,
                fear_greed_score=fear_greed_score,
                items=[],
            )

        # 加重平均スコア
        all_scores = [item.analyzed_score for item in scored_items]
        aggregated = self._analyzer.aggregate_scores(all_scores)
        final_score = aggregated.score

        # Fear & Greed 混合
        if fear_greed_score is not None:
            news_weight = 1.0 - self._fear_greed_weight
            final_score = final_score * news_weight + fear_greed_score * self._fear_greed_weight

        label = FinancialSentimentAnalyzer._score_to_label(final_score)
        positive_count = sum(
            1 for item in scored_items if item.analyzed_score.score > 0.0
        )
        negative_count = sum(
            1 for item in scored_items if item.analyzed_score.score < 0.0
        )

        return SentimentSnapshot(
            timestamp=timestamp,
            score=round(final_score, 4),
            label=label,
            confidence=round(aggregated.confidence, 4),
            news_count=len(scored_items),
            positive_count=positive_count,
            negative_count=negative_count,
            sources=sources,
            fear_greed_score=fear_greed_score,
            items=scored_items,
        )
