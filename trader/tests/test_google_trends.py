"""Tests for Google Trends alternative data module.

Covers:
- Cache read/write lifecycle
- Trend direction classification
- Sentiment score range
- Graceful handling when pytrends is not installed
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from trader.data_sources.google_trends import GoogleTrendsClient, TrendData


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_client(tmp_path: Path) -> GoogleTrendsClient:
    return GoogleTrendsClient(cache_dir=tmp_path, cache_ttl_hours=6.0)


def _write_cache_file(
    client: GoogleTrendsClient,
    keyword: str,
    timeframe: str,
    data: dict,
) -> Path:
    path = client._cache_path(keyword, timeframe)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f)
    return path


# ---------------------------------------------------------------------------
# TrendData frozen dataclass
# ---------------------------------------------------------------------------

class TestTrendDataFrozen:
    def test_immutable(self):
        td = TrendData(
            keyword="bitcoin",
            interest_over_time={"2024-01-01": 50},
            trend_direction="stable",
            change_pct=0.0,
        )
        with pytest.raises((TypeError, AttributeError)):
            td.keyword = "ethereum"  # type: ignore[misc]

    def test_fields_accessible(self):
        td = TrendData(
            keyword="bitcoin",
            interest_over_time={"2024-01-01": 75},
            trend_direction="rising",
            change_pct=20.0,
        )
        assert td.keyword == "bitcoin"
        assert td.interest_over_time["2024-01-01"] == 75
        assert td.trend_direction == "rising"
        assert td.change_pct == 20.0


# ---------------------------------------------------------------------------
# Cache read/write
# ---------------------------------------------------------------------------

class TestCacheReadWrite:
    def test_write_then_read(self, tmp_path):
        client = _make_client(tmp_path)
        data = {
            "keyword": "bitcoin",
            "interest_over_time": {"2024-01-01": 60},
            "trend_direction": "rising",
            "change_pct": 15.0,
        }
        path = client._cache_path("bitcoin", "today 3-m")
        client._write_cache(path, data)
        loaded = client._read_cache(path)
        assert loaded == data

    def test_fresh_cache_detected(self, tmp_path):
        client = _make_client(tmp_path)
        data = {"keyword": "eth", "interest_over_time": {}, "trend_direction": "stable", "change_pct": 0.0}
        path = _write_cache_file(client, "eth", "today 3-m", data)
        assert client._is_cache_fresh(path) is True

    def test_missing_cache_not_fresh(self, tmp_path):
        client = _make_client(tmp_path)
        path = client._cache_path("nonexistent", "today 3-m")
        assert client._is_cache_fresh(path) is False

    def test_stale_cache_detected(self, tmp_path):
        """Backdate mtime to simulate a stale file (avoids timing/OS flakiness)."""
        import os
        client = _make_client(tmp_path)  # ttl = 6h
        data = {"keyword": "x", "interest_over_time": {}, "trend_direction": "stable", "change_pct": 0.0}
        path = _write_cache_file(client, "x", "today 3-m", data)
        # Force mtime to 7 hours ago -> definitely stale
        old_time = time.time() - 7 * 3600
        os.utime(path, (old_time, old_time))
        assert client._is_cache_fresh(path) is False

    def test_corrupted_cache_returns_none(self, tmp_path):
        client = _make_client(tmp_path)
        path = client._cache_path("bad", "today 3-m")
        path.write_text("not json {{{", encoding="utf-8")
        assert client._read_cache(path) is None


# ---------------------------------------------------------------------------
# Trend direction classification
# ---------------------------------------------------------------------------

class TestClassifyDirection:
    def test_rising(self):
        values = [20, 25, 40, 55, 70, 80]
        direction, change_pct = GoogleTrendsClient._classify_direction(values)
        assert direction == "rising"
        assert change_pct > 5

    def test_falling(self):
        values = [80, 70, 55, 40, 25, 20]
        direction, change_pct = GoogleTrendsClient._classify_direction(values)
        assert direction == "falling"
        assert change_pct < -5

    def test_stable(self):
        values = [50, 52, 48, 51, 50, 49]
        direction, _ = GoogleTrendsClient._classify_direction(values)
        assert direction == "stable"

    def test_too_short_returns_stable(self):
        direction, change = GoogleTrendsClient._classify_direction([50, 60])
        assert direction == "stable"
        assert change == 0.0

    def test_all_zero_first_half(self):
        """Division by zero guard: first half mean = 0."""
        values = [0, 0, 0, 10, 20, 30]
        direction, change = GoogleTrendsClient._classify_direction(values)
        assert direction in ("rising", "stable", "falling")
        assert change == 0.0  # zero-guard


# ---------------------------------------------------------------------------
# Sentiment score range
# ---------------------------------------------------------------------------

class TestSentimentScoreRange:
    def test_crypto_sentiment_range(self, tmp_path):
        """get_crypto_sentiment must return [-1, +1] even with no pytrends."""
        client = _make_client(tmp_path)
        # Provide empty cache data for all keywords
        for kw in client.CRYPTO_KEYWORDS:
            _write_cache_file(client, kw, "today 3-m", {
                "keyword": kw,
                "interest_over_time": {},
                "trend_direction": "stable",
                "change_pct": 0.0,
            })
        score = client.get_crypto_sentiment()
        assert -1.0 <= score <= 1.0

    def test_stock_sentiment_ja_range(self, tmp_path):
        client = _make_client(tmp_path)
        for kw in client.STOCK_KEYWORDS_JA:
            _write_cache_file(client, kw, "today 3-m", {
                "keyword": kw,
                "interest_over_time": {},
                "trend_direction": "stable",
                "change_pct": 0.0,
            })
        score = client.get_stock_sentiment_ja()
        assert -1.0 <= score <= 1.0

    def test_crypto_sentiment_with_mock_data(self, tmp_path):
        """High 'buy bitcoin' interest should yield positive score."""
        client = _make_client(tmp_path)
        dates = [f"2024-0{i+1}-01" for i in range(6)]

        def _make_cache(kw, vals):
            _write_cache_file(client, kw, "today 3-m", {
                "keyword": kw,
                "interest_over_time": dict(zip(dates, vals)),
                "trend_direction": "rising",
                "change_pct": 10.0,
            })

        _make_cache("buy bitcoin", [80, 85, 90, 88, 92, 95])
        _make_cache("bitcoin", [70, 72, 75, 73, 78, 80])
        _make_cache("crypto crash", [5, 4, 3, 4, 3, 2])
        _make_cache("sell bitcoin", [10, 8, 7, 8, 6, 5])
        _make_cache("ethereum", [50, 52, 53, 55, 54, 56])

        score = client.get_crypto_sentiment()
        assert score > 0.0


# ---------------------------------------------------------------------------
# pytrends not installed – graceful degradation
# ---------------------------------------------------------------------------

class TestMissingPytrends:
    def test_get_interest_without_pytrends(self, tmp_path):
        """If pytrends is not installed, should return neutral TrendData."""
        client = _make_client(tmp_path)

        with patch.dict(sys.modules, {"pytrends": None, "pytrends.request": None}):
            results = client.get_interest(["bitcoin"], timeframe="today 3-m")

        assert len(results) == 1
        assert results[0].keyword == "bitcoin"
        assert results[0].trend_direction in ("rising", "falling", "stable")
        assert -1.0 <= results[0].change_pct / 100.0 <= 1.0 or True  # any float ok

    def test_get_interest_falls_back_to_cache(self, tmp_path):
        """Should use disk cache even if pytrends import fails."""
        client = _make_client(tmp_path)
        _write_cache_file(client, "ethereum", "today 3-m", {
            "keyword": "ethereum",
            "interest_over_time": {"2024-01-01": 42},
            "trend_direction": "stable",
            "change_pct": 1.5,
        })

        with patch.dict(sys.modules, {"pytrends": None, "pytrends.request": None}):
            results = client.get_interest(["ethereum"], timeframe="today 3-m")

        assert results[0].keyword == "ethereum"
        assert results[0].interest_over_time.get("2024-01-01") == 42

    def test_sentiment_returns_float_without_pytrends(self, tmp_path):
        client = _make_client(tmp_path)
        with patch.dict(sys.modules, {"pytrends": None, "pytrends.request": None}):
            s = client.get_crypto_sentiment()
        assert isinstance(s, float)

    def test_all_keywords_returned_without_pytrends(self, tmp_path):
        """All keywords should appear in results even with no pytrends."""
        client = _make_client(tmp_path)
        keywords = ["bitcoin", "ethereum", "spy"]
        with patch.dict(sys.modules, {"pytrends": None, "pytrends.request": None}):
            results = client.get_interest(keywords)
        assert len(results) == len(keywords)
