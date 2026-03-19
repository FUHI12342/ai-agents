"""Financial sentiment analyzer with keyword-based and LLM-based scoring.

Two modes:
1. Keyword-based (fast, no API needed) - default
2. Local LLM via Ollama (high accuracy, requires Ollama running)

Score range: -1.0 (very bearish) to +1.0 (very bullish)
"""
from __future__ import annotations

import json
import re
import urllib.request
import urllib.error
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class SentimentScore:
    """イミュータブルなセンチメントスコア。"""
    score: float          # -1.0 to +1.0
    confidence: float     # 0.0 to 1.0
    label: str            # "very_bearish" | "bearish" | "neutral" | "bullish" | "very_bullish"
    method: str           # "keyword" | "llm" | "aggregate"
    details: Dict[str, Any] = field(default_factory=dict)


class FinancialSentimentAnalyzer:
    """金融テキストのセンチメントを分析するクラス。

    2モード:
    - keyword: キーワードマッチング（高速、APIなし）
    - llm: Ollama経由のローカルLLM（高精度、Ollama要）
    """

    # --- 英語 Bullish キーワード ---
    BULLISH_KEYWORDS_EN: List[str] = [
        "beat expectations", "record high", "strong growth", "outperform",
        "upgraded", "buy rating", "bullish", "breakout", "rally", "surge",
        "profit increase", "revenue growth", "expansion", "dividend increase",
        "share buyback", "partnership", "acquisition", "innovation",
        "positive outlook", "exceeded", "momentum", "all-time high",
        "soar", "jump", "spike", "boom", "robust", "upbeat", "rebound",
        "recovery", "opportunity", "guidance raised", "strong demand",
        "market share gain", "record revenue", "accelerating",
    ]

    # --- 英語 Bearish キーワード ---
    BEARISH_KEYWORDS_EN: List[str] = [
        "miss expectations", "record low", "decline", "underperform",
        "downgraded", "sell rating", "bearish", "crash", "plunge", "slump",
        "profit warning", "revenue decline", "layoffs", "bankruptcy",
        "dividend cut", "lawsuit", "investigation", "default",
        "negative outlook", "disappointed", "selloff", "correction",
        "guidance cut", "restructuring", "debt concern", "loss widened",
        "market share loss", "recall", "fraud", "scandal", "downside risk",
    ]

    # --- 日本語 Bullish キーワード ---
    BULLISH_KEYWORDS_JA: List[str] = [
        "増収増益", "最高益", "上方修正", "好決算", "買い推奨",
        "反発", "続伸", "急騰", "高値更新", "自社株買い",
        "増配", "業績好調", "市場予想上回る", "需要拡大",
        "黒字転換", "最高値", "好業績", "成長加速", "新高値",
        "業績上振れ", "強気", "投資判断引き上げ",
    ]

    # --- 日本語 Bearish キーワード ---
    BEARISH_KEYWORDS_JA: List[str] = [
        "減収減益", "赤字転落", "下方修正", "業績悪化", "売り推奨",
        "反落", "続落", "急落", "安値更新", "減配",
        "リストラ", "不祥事", "訴訟", "倒産", "経営危機",
        "赤字拡大", "弱気", "投資判断引き下げ", "損失計上",
        "業績下振れ", "懸念", "警戒",
    ]

    # Ollama デフォルト設定
    _OLLAMA_URL: str = "http://localhost:11434/api/generate"
    _OLLAMA_MODEL: str = "mistral"
    _OLLAMA_TIMEOUT: int = 30

    def analyze_text(self, text: str, method: str = "keyword") -> SentimentScore:
        """テキスト1件のセンチメントを分析する。

        Parameters
        ----------
        text : str
            分析対象テキスト。
        method : str
            "keyword" または "llm"。

        Returns
        -------
        SentimentScore
        """
        if not isinstance(text, str):
            text = str(text)

        if method == "keyword":
            return self._keyword_analysis(text)
        elif method == "llm":
            return self._llm_analysis(text)
        else:
            raise ValueError(f"Unknown method: {method!r}. Use 'keyword' or 'llm'.")

    def analyze_batch(
        self,
        texts: List[str],
        method: str = "keyword",
    ) -> List[SentimentScore]:
        """複数テキストを一括分析する。

        Parameters
        ----------
        texts : List[str]
        method : str

        Returns
        -------
        List[SentimentScore]
        """
        return [self.analyze_text(t, method) for t in texts]

    def aggregate_scores(self, scores: List[SentimentScore]) -> SentimentScore:
        """複数スコアを加重平均で集計する。

        信頼度(confidence)を重みとして加重平均を取る。
        信頼度がすべて0の場合は単純平均にフォールバック。

        Parameters
        ----------
        scores : List[SentimentScore]

        Returns
        -------
        SentimentScore (method="aggregate")
        """
        if not scores:
            return SentimentScore(0.0, 0.0, "neutral", "aggregate", {"count": 0})

        total_weight = sum(s.confidence for s in scores)
        if total_weight > 0.0:
            avg_score = sum(s.score * s.confidence for s in scores) / total_weight
        else:
            avg_score = sum(s.score for s in scores) / len(scores)

        avg_conf = sum(s.confidence for s in scores) / len(scores)
        label = self._score_to_label(avg_score)

        return SentimentScore(
            score=round(avg_score, 4),
            confidence=round(avg_conf, 4),
            label=label,
            method="aggregate",
            details={"count": len(scores)},
        )

    # ------------------------------------------------------------------
    # 内部メソッド
    # ------------------------------------------------------------------

    def _keyword_analysis(self, text: str) -> SentimentScore:
        """キーワードマッチングによるセンチメント分析。"""
        if not text or not text.strip():
            return SentimentScore(0.0, 0.0, "neutral", "keyword",
                                  {"reason": "empty_text"})

        # 大文字小文字を無視するため小文字化（日本語は影響なし）
        lower = text.lower()

        # EN キーワードカウント
        bull_en = sum(1 for kw in self.BULLISH_KEYWORDS_EN if kw in lower)
        bear_en = sum(1 for kw in self.BEARISH_KEYWORDS_EN if kw in lower)

        # JA キーワードカウント（原文で検索）
        bull_ja = sum(1 for kw in self.BULLISH_KEYWORDS_JA if kw in text)
        bear_ja = sum(1 for kw in self.BEARISH_KEYWORDS_JA if kw in text)

        bull_total = bull_en + bull_ja
        bear_total = bear_en + bear_ja
        total = bull_total + bear_total

        if total == 0:
            return SentimentScore(
                score=0.0,
                confidence=0.0,
                label="neutral",
                method="keyword",
                details={
                    "bull_count": 0,
                    "bear_count": 0,
                    "total_keywords": 0,
                },
            )

        raw_score = (bull_total - bear_total) / total  # -1.0 ~ +1.0
        # 信頼度: キーワード数が多いほど高い（対数スケール、最大1.0）
        confidence = min(1.0, total / 10.0)

        return SentimentScore(
            score=round(raw_score, 4),
            confidence=round(confidence, 4),
            label=self._score_to_label(raw_score),
            method="keyword",
            details={
                "bull_count": bull_total,
                "bear_count": bear_total,
                "total_keywords": total,
                "bull_en": bull_en,
                "bear_en": bear_en,
                "bull_ja": bull_ja,
                "bear_ja": bear_ja,
            },
        )

    def _llm_analysis(self, text: str) -> SentimentScore:
        """Ollama経由のローカルLLMによるセンチメント分析。

        Ollamaが利用できない場合はキーワード分析にフォールバックする。
        """
        if not text or not text.strip():
            return SentimentScore(0.0, 0.0, "neutral", "llm",
                                  {"reason": "empty_text"})

        prompt = (
            "You are a financial sentiment analyzer. "
            "Analyze the following financial text and respond with a JSON object only. "
            "The JSON must have:\n"
            '- "score": float between -1.0 (very bearish) and +1.0 (very bullish)\n'
            '- "confidence": float between 0.0 and 1.0\n'
            '- "reason": brief explanation (max 20 words)\n\n'
            f"Text: {text[:500]}\n\n"
            "Respond with JSON only, no markdown:"
        )

        payload = json.dumps({
            "model": self._OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
        }).encode("utf-8")

        try:
            req = urllib.request.Request(
                self._OLLAMA_URL,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=self._OLLAMA_TIMEOUT) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
                response_text = raw.get("response", "")

            # JSON部分を抽出
            json_match = re.search(r"\{[^}]+\}", response_text, re.DOTALL)
            if not json_match:
                raise ValueError("No JSON found in LLM response")

            parsed = json.loads(json_match.group())
            score = float(parsed.get("score", 0.0))
            confidence = float(parsed.get("confidence", 0.5))
            reason = str(parsed.get("reason", ""))

            # 範囲クランプ
            score = max(-1.0, min(1.0, score))
            confidence = max(0.0, min(1.0, confidence))

            return SentimentScore(
                score=round(score, 4),
                confidence=round(confidence, 4),
                label=self._score_to_label(score),
                method="llm",
                details={"reason": reason, "model": self._OLLAMA_MODEL},
            )

        except (urllib.error.URLError, ConnectionRefusedError, OSError):
            # Ollama未起動 → キーワードフォールバック
            fallback = self._keyword_analysis(text)
            return SentimentScore(
                score=fallback.score,
                confidence=fallback.confidence * 0.7,  # 信頼度を下げる
                label=fallback.label,
                method="llm",
                details={**fallback.details, "fallback": "ollama_unavailable"},
            )
        except Exception as exc:
            fallback = self._keyword_analysis(text)
            return SentimentScore(
                score=fallback.score,
                confidence=fallback.confidence * 0.7,
                label=fallback.label,
                method="llm",
                details={**fallback.details, "fallback": str(exc)},
            )

    @staticmethod
    def _score_to_label(score: float) -> str:
        """数値スコアをラベルに変換する。"""
        if score <= -0.6:
            return "very_bearish"
        elif score <= -0.2:
            return "bearish"
        elif score < 0.2:
            return "neutral"
        elif score < 0.6:
            return "bullish"
        else:
            return "very_bullish"
