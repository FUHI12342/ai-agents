"""Google Trends data for alternative sentiment signals.

Uses pytrends library (free, no API key needed).
Fetches search interest for trading-related keywords.

NOTE: pytrends has rate limits – results are cached aggressively to disk.
      If pytrends is not installed, cached data is returned (or neutral scores).
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Minimum seconds between live pytrends requests (rate-limit guard)
_MIN_REQUEST_INTERVAL_SEC = 60.0
_last_request_time: float = 0.0

# ---------------------------------------------------------------------------
# Dataclasses (frozen = immutable)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TrendData:
    keyword: str
    interest_over_time: Dict[str, int]   # ISO-date string -> interest (0-100)
    trend_direction: str                 # "rising", "falling", "stable"
    change_pct: float                    # % change vs previous period


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

class GoogleTrendsClient:
    """Fetch Google Trends data with aggressive disk caching.

    Cache files are stored as JSON in `cache_dir`.
    A file is considered fresh for `cache_ttl_hours` hours (default: 6h).
    """

    CRYPTO_KEYWORDS: List[str] = [
        "bitcoin", "ethereum", "crypto crash", "buy bitcoin", "sell bitcoin"
    ]
    STOCK_KEYWORDS_JA: List[str] = [
        "株 買い時", "株価 暴落", "日経平均", "NISA", "投資信託"
    ]

    def __init__(
        self,
        cache_dir: Path = Path("C:/ai-data/trader/cache/trends"),
        cache_ttl_hours: float = 6.0,
    ):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl_hours = cache_ttl_hours

    # ------------------------------------------------------------------
    # Cache helpers
    # ------------------------------------------------------------------

    def _cache_path(self, keyword: str, timeframe: str) -> Path:
        safe = keyword.replace(" ", "_").replace("/", "-")
        tf_safe = timeframe.replace(" ", "_")
        return self.cache_dir / f"{safe}__{tf_safe}.json"

    def _is_cache_fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        age = datetime.now(tz=timezone.utc) - mtime
        return age < timedelta(hours=self.cache_ttl_hours)

    def _read_cache(self, path: Path) -> Optional[Dict]:
        try:
            with path.open(encoding="utf-8") as f:
                return json.load(f)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Cache read failed for %s: %s", path, exc)
            return None

    def _write_cache(self, path: Path, data: Dict) -> None:
        try:
            with path.open("w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cache write failed for %s: %s", path, exc)

    # ------------------------------------------------------------------
    # Trend direction classification
    # ------------------------------------------------------------------

    @staticmethod
    def _classify_direction(values: List[int]) -> Tuple[str, float]:
        """Classify trend direction and compute % change.

        Splits the series into two halves and compares means.
        Returns (direction, change_pct).
        """
        if len(values) < 4:
            return "stable", 0.0

        mid = len(values) // 2
        first_half = values[:mid]
        second_half = values[mid:]

        mean_first = sum(first_half) / len(first_half)
        mean_second = sum(second_half) / len(second_half)

        if mean_first == 0:
            change_pct = 0.0
        else:
            change_pct = ((mean_second - mean_first) / mean_first) * 100.0

        if change_pct > 5:
            direction = "rising"
        elif change_pct < -5:
            direction = "falling"
        else:
            direction = "stable"

        return direction, float(change_pct)

    # ------------------------------------------------------------------
    # Live fetch via pytrends
    # ------------------------------------------------------------------

    def _fetch_live(self, keywords: List[str], timeframe: str) -> Optional[Dict[str, Dict[str, int]]]:
        """Attempt to fetch live data from Google Trends via pytrends.

        Returns dict keyword -> {date_str: interest} or None on failure.
        """
        global _last_request_time
        try:
            from pytrends.request import TrendReq  # type: ignore
        except ImportError:
            logger.debug("pytrends not installed – using cached/neutral data only")
            return None

        # Rate limiting
        elapsed = time.monotonic() - _last_request_time
        if elapsed < _MIN_REQUEST_INTERVAL_SEC:
            wait = _MIN_REQUEST_INTERVAL_SEC - elapsed
            logger.debug("pytrends rate limit: waiting %.1fs", wait)
            time.sleep(wait)

        # Fetch in batches of 5 (pytrends limit)
        batch_size = 5
        result: Dict[str, Dict[str, int]] = {}

        for i in range(0, len(keywords), batch_size):
            batch = keywords[i : i + batch_size]
            try:
                pytrends = TrendReq(hl="en-US", tz=0, timeout=(10, 25), retries=2)
                pytrends.build_payload(batch, timeframe=timeframe)
                df = pytrends.interest_over_time()
                _last_request_time = time.monotonic()

                if df.empty:
                    continue

                for kw in batch:
                    if kw not in df.columns:
                        continue
                    series = df[kw].to_dict()
                    result[kw] = {
                        str(k.date()): int(v)
                        for k, v in series.items()
                    }

            except Exception as exc:  # noqa: BLE001
                logger.warning("pytrends fetch failed for batch %s: %s", batch, exc)
                _last_request_time = time.monotonic()  # still count as a request

        return result if result else None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_interest(
        self,
        keywords: List[str],
        timeframe: str = "today 3-m",
    ) -> List[TrendData]:
        """Fetch interest over time for keywords.

        Strategy:
        1. Check disk cache – return immediately if fresh.
        2. Try live pytrends fetch.
        3. Fall back to stale cache if live fetch fails.
        4. Return neutral TrendData if nothing is available.

        Args:
            keywords: list of search keywords.
            timeframe: pytrends timeframe string (e.g. "today 3-m", "today 12-m").

        Returns:
            List of immutable TrendData objects.
        """
        # Separate keywords into cached vs needs-fetch
        cached_results: Dict[str, TrendData] = {}
        needs_fetch: List[str] = []

        for kw in keywords:
            path = self._cache_path(kw, timeframe)
            if self._is_cache_fresh(path):
                data = self._read_cache(path)
                if data is not None:
                    cached_results[kw] = TrendData(**data)
                    continue
            needs_fetch.append(kw)

        # Fetch missing keywords
        if needs_fetch:
            live_data = self._fetch_live(needs_fetch, timeframe)
            for kw in needs_fetch:
                if live_data and kw in live_data:
                    iot = live_data[kw]
                    vals = list(iot.values())
                    direction, change_pct = self._classify_direction(vals)
                    td = TrendData(
                        keyword=kw,
                        interest_over_time=iot,
                        trend_direction=direction,
                        change_pct=change_pct,
                    )
                    # Persist to cache
                    path = self._cache_path(kw, timeframe)
                    self._write_cache(path, {
                        "keyword": td.keyword,
                        "interest_over_time": td.interest_over_time,
                        "trend_direction": td.trend_direction,
                        "change_pct": td.change_pct,
                    })
                    cached_results[kw] = td
                else:
                    # Try stale cache before giving up
                    path = self._cache_path(kw, timeframe)
                    stale = self._read_cache(path)
                    if stale:
                        cached_results[kw] = TrendData(**stale)
                    else:
                        # Neutral fallback
                        cached_results[kw] = TrendData(
                            keyword=kw,
                            interest_over_time={},
                            trend_direction="stable",
                            change_pct=0.0,
                        )

        # Return in original keyword order
        return [cached_results[kw] for kw in keywords if kw in cached_results]

    # ------------------------------------------------------------------
    # Sentiment score helpers
    # ------------------------------------------------------------------

    def get_crypto_sentiment(self) -> float:
        """Get crypto market sentiment from search trends.

        Scoring logic:
          - High "buy bitcoin" / "buy ethereum" interest -> bullish (+)
          - High "crypto crash" / "sell bitcoin"         -> bearish (-)

        Returns: score in [-1.0, +1.0].
        """
        trends = self.get_interest(self.CRYPTO_KEYWORDS)
        trend_map: Dict[str, TrendData] = {t.keyword: t for t in trends}

        def _latest_avg(kw: str) -> float:
            td = trend_map.get(kw)
            if td is None or not td.interest_over_time:
                return 50.0  # neutral
            vals = list(td.interest_over_time.values())
            return sum(vals[-4:]) / max(len(vals[-4:]), 1)

        bullish = (_latest_avg("buy bitcoin") + _latest_avg("bitcoin") * 0.5) / 1.5
        bearish = _latest_avg("crypto crash") * 1.2 + _latest_avg("sell bitcoin") * 0.8

        # Normalize to [-1, +1]: 50 = neutral baseline
        score = (bullish - bearish) / 100.0
        return float(max(-1.0, min(1.0, score)))

    def get_stock_sentiment_ja(self) -> float:
        """Get Japanese stock market sentiment from search trends.

        Scoring logic:
          - High "NISA" / "投資信託" interest          -> bullish (retail buying)
          - High "株価 暴落" (stock crash) interest    -> bearish

        Returns: score in [-1.0, +1.0].
        """
        trends = self.get_interest(self.STOCK_KEYWORDS_JA)
        trend_map: Dict[str, TrendData] = {t.keyword: t for t in trends}

        def _latest_avg(kw: str) -> float:
            td = trend_map.get(kw)
            if td is None or not td.interest_over_time:
                return 50.0
            vals = list(td.interest_over_time.values())
            return sum(vals[-4:]) / max(len(vals[-4:]), 1)

        bullish = (
            _latest_avg("NISA") * 0.4
            + _latest_avg("投資信託") * 0.3
            + _latest_avg("株 買い時") * 0.3
        )
        bearish = _latest_avg("株価 暴落") * 1.0

        score = (bullish - bearish) / 100.0
        return float(max(-1.0, min(1.0, score)))
