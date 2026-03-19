"""NLP センチメント分析モジュールのテスト。

テスト対象:
- FinancialSentimentAnalyzer (keyword mode)
- SentimentScore データクラス
- バッチ分析・集計
- エッジケース

実行方法:
    pytest tests/test_nlp.py -v
"""
from __future__ import annotations

import pytest
from trader.nlp.sentiment_analyzer import FinancialSentimentAnalyzer, SentimentScore


# ---------------------------------------------------------------------------
# フィクスチャ
# ---------------------------------------------------------------------------

@pytest.fixture
def analyzer():
    return FinancialSentimentAnalyzer()


# ---------------------------------------------------------------------------
# 1. SentimentScore データクラス
# ---------------------------------------------------------------------------

class TestSentimentScore:
    def test_frozen_dataclass_immutable(self):
        """frozenなので変更不可。"""
        score = SentimentScore(0.5, 0.8, "bullish", "keyword")
        with pytest.raises(Exception):
            score.score = 0.0  # type: ignore

    def test_default_details_empty_dict(self):
        """detailsのデフォルト値は空辞書。"""
        score = SentimentScore(0.0, 0.0, "neutral", "keyword")
        assert score.details == {}

    def test_fields_accessible(self):
        """全フィールドにアクセスできる。"""
        score = SentimentScore(
            score=0.7,
            confidence=0.9,
            label="bullish",
            method="llm",
            details={"key": "value"},
        )
        assert score.score == 0.7
        assert score.confidence == 0.9
        assert score.label == "bullish"
        assert score.method == "llm"
        assert score.details["key"] == "value"


# ---------------------------------------------------------------------------
# 2. キーワードベーススコアリング
# ---------------------------------------------------------------------------

class TestKeywordAnalysis:
    def test_bullish_english_text(self, analyzer):
        """英語 bullish テキストは正のスコアを返す。"""
        result = analyzer.analyze_text("Stock market rally and record high earnings beat expectations")
        assert result.score > 0.0
        assert result.label in ("bullish", "very_bullish")
        assert result.method == "keyword"

    def test_bearish_english_text(self, analyzer):
        """英語 bearish テキストは負のスコアを返す。"""
        result = analyzer.analyze_text("Company crash and plunge after profit warning and layoffs")
        assert result.score < 0.0
        assert result.label in ("bearish", "very_bearish")

    def test_bullish_japanese_text(self, analyzer):
        """日本語 bullish テキストは正のスコアを返す。"""
        result = analyzer.analyze_text("増収増益で最高益更新、上方修正を発表")
        assert result.score > 0.0
        assert result.label in ("bullish", "very_bullish")

    def test_bearish_japanese_text(self, analyzer):
        """日本語 bearish テキストは負のスコアを返す。"""
        result = analyzer.analyze_text("減収減益で赤字転落、下方修正を余儀なくされる")
        assert result.score < 0.0
        assert result.label in ("bearish", "very_bearish")

    def test_neutral_text(self, analyzer):
        """ニュートラルなテキストはスコア0.0、ラベルneutral。"""
        result = analyzer.analyze_text("The company released its quarterly report today.")
        assert result.score == 0.0
        assert result.label == "neutral"
        assert result.confidence == 0.0

    def test_empty_text(self, analyzer):
        """空文字列はスコア0.0、confidence 0.0。"""
        result = analyzer.analyze_text("")
        assert result.score == 0.0
        assert result.confidence == 0.0
        assert result.label == "neutral"

    def test_whitespace_only_text(self, analyzer):
        """空白のみのテキストは空文字と同じ扱い。"""
        result = analyzer.analyze_text("   \n\t  ")
        assert result.score == 0.0
        assert result.confidence == 0.0

    def test_all_caps_text(self, analyzer):
        """大文字のみのテキストでもキーワードマッチする。"""
        result = analyzer.analyze_text("STOCK MARKET RALLY SURGE RECORD HIGH")
        assert result.score > 0.0

    def test_mixed_language_text(self, analyzer):
        """英日混合テキストを正しくスコアリングする。"""
        result = analyzer.analyze_text("Record high profits 増収増益 best quarter ever")
        # bullish キーワードが混在
        assert result.score > 0.0

    def test_mixed_sentiment_text(self, analyzer):
        """bullish/bearish が混在する場合は差分を正規化する。"""
        result = analyzer.analyze_text("Strong growth but facing bankruptcy risk and layoffs")
        # bullish 1件 vs bearish 2件（近似） → 負寄り
        assert result.score < 0.0
        assert result.confidence > 0.0

    def test_confidence_scales_with_keyword_count(self, analyzer):
        """キーワード数が多いほどconfidenceが高い。"""
        few_keywords = analyzer.analyze_text("rally")
        many_keywords = analyzer.analyze_text(
            "rally surge breakout bullish record high outperform "
            "beat expectations strong growth dividend increase"
        )
        assert many_keywords.confidence >= few_keywords.confidence

    def test_details_contain_counts(self, analyzer):
        """detailsにbull/bear件数が含まれる。"""
        result = analyzer.analyze_text("rally surge record high crash plunge")
        assert "bull_count" in result.details
        assert "bear_count" in result.details
        assert result.details["bull_count"] >= 0
        assert result.details["bear_count"] >= 0

    def test_non_string_input_coerced(self, analyzer):
        """非文字列入力はstrに変換される。"""
        result = analyzer.analyze_text(12345)  # type: ignore
        assert isinstance(result, SentimentScore)

    def test_score_range_valid(self, analyzer):
        """スコアは-1.0から+1.0の範囲内。"""
        texts = [
            "best ever record high rally surge boom",
            "crash plunge bankruptcy scandal fraud loss",
            "neutral quarterly report released today",
        ]
        for text in texts:
            result = analyzer.analyze_text(text)
            assert -1.0 <= result.score <= 1.0
            assert 0.0 <= result.confidence <= 1.0


# ---------------------------------------------------------------------------
# 3. バッチ分析
# ---------------------------------------------------------------------------

class TestBatchAnalysis:
    def test_batch_returns_same_count(self, analyzer):
        """バッチ分析の返却リスト長は入力と同じ。"""
        texts = ["rally", "crash", "neutral report", ""]
        results = analyzer.analyze_batch(texts)
        assert len(results) == len(texts)

    def test_batch_empty_list(self, analyzer):
        """空リストで空リストを返す。"""
        results = analyzer.analyze_batch([])
        assert results == []

    def test_batch_all_same_as_individual(self, analyzer):
        """バッチ結果は個別分析と同じ。"""
        texts = ["rally surge", "crash plunge"]
        batch_results = analyzer.analyze_batch(texts)
        for text, batch_result in zip(texts, batch_results):
            individual = analyzer.analyze_text(text)
            assert batch_result.score == individual.score
            assert batch_result.confidence == individual.confidence

    def test_batch_invalid_method_raises(self, analyzer):
        """不正なmethodはValueErrorを送出。"""
        with pytest.raises(ValueError):
            analyzer.analyze_batch(["text"], method="unknown")


# ---------------------------------------------------------------------------
# 4. スコア集計
# ---------------------------------------------------------------------------

class TestAggregateScores:
    def test_aggregate_empty_list(self, analyzer):
        """空リストは中立スコアを返す。"""
        result = analyzer.aggregate_scores([])
        assert result.score == 0.0
        assert result.confidence == 0.0
        assert result.label == "neutral"
        assert result.method == "aggregate"

    def test_aggregate_single_score(self, analyzer):
        """単一スコアの集計はそのスコアを返す。"""
        score = SentimentScore(0.8, 0.9, "very_bullish", "keyword")
        result = analyzer.aggregate_scores([score])
        assert abs(result.score - 0.8) < 1e-4

    def test_aggregate_weighted_by_confidence(self, analyzer):
        """信頼度で加重平均される。"""
        scores = [
            SentimentScore(1.0, 0.9, "very_bullish", "keyword"),  # 高信頼度
            SentimentScore(-1.0, 0.1, "very_bearish", "keyword"),  # 低信頼度
        ]
        result = analyzer.aggregate_scores(scores)
        # 高信頼度の bullish が支配的
        assert result.score > 0.0

    def test_aggregate_details_has_count(self, analyzer):
        """detailsにcount情報が含まれる。"""
        scores = [
            SentimentScore(0.5, 0.8, "bullish", "keyword"),
            SentimentScore(-0.5, 0.6, "bearish", "keyword"),
        ]
        result = analyzer.aggregate_scores(scores)
        assert result.details["count"] == 2

    def test_aggregate_method_is_aggregate(self, analyzer):
        """集計結果のmethodは'aggregate'。"""
        score = SentimentScore(0.0, 0.5, "neutral", "keyword")
        result = analyzer.aggregate_scores([score])
        assert result.method == "aggregate"

    def test_aggregate_zero_confidence_fallback_to_simple_mean(self, analyzer):
        """全て信頼度0の場合は単純平均にフォールバック。"""
        scores = [
            SentimentScore(0.6, 0.0, "bullish", "keyword"),
            SentimentScore(-0.2, 0.0, "bearish", "keyword"),
        ]
        result = analyzer.aggregate_scores(scores)
        expected = (0.6 + (-0.2)) / 2
        assert abs(result.score - expected) < 1e-3


# ---------------------------------------------------------------------------
# 5. _score_to_label スタティックメソッド
# ---------------------------------------------------------------------------

class TestScoreToLabel:
    @pytest.mark.parametrize("score, expected_label", [
        (-0.9, "very_bearish"),
        (-0.6, "very_bearish"),
        (-0.4, "bearish"),
        (-0.2, "bearish"),
        (-0.1, "neutral"),
        (0.0, "neutral"),
        (0.1, "neutral"),
        (0.2, "bullish"),
        (0.5, "bullish"),
        (0.6, "very_bullish"),
        (1.0, "very_bullish"),
    ])
    def test_label_mapping(self, score, expected_label):
        label = FinancialSentimentAnalyzer._score_to_label(score)
        assert label == expected_label


# ---------------------------------------------------------------------------
# 6. LLMモード（フォールバック確認）
# ---------------------------------------------------------------------------

class TestLLMMode:
    def test_llm_fallback_when_ollama_unavailable(self, analyzer):
        """Ollamaが利用できない場合はキーワードフォールバックが機能する。"""
        result = analyzer.analyze_text("stock rally surge record high", method="llm")
        # フォールバック時もSentimentScoreが返る
        assert isinstance(result, SentimentScore)
        assert result.method == "llm"
        # フォールバック detailsに 'fallback' キーが含まれる
        assert "fallback" in result.details

    def test_invalid_method_raises_value_error(self, analyzer):
        """不正なmethodでValueErrorが送出される。"""
        with pytest.raises(ValueError, match="Unknown method"):
            analyzer.analyze_text("test", method="invalid_method")
