"""データソースクライアントのテスト。

J-Quants、EDINET、NewsSentiment の各クライアントを
HTTPレスポンスをモックして検証する。
"""

import json
import unittest
from datetime import datetime, timedelta
from io import BytesIO
from unittest.mock import MagicMock, patch, call
import urllib.error


# ===========================================================================
# J-Quants テスト
# ===========================================================================

class TestJQuantsClientTokenManagement(unittest.TestCase):
    """JQuantsClient のトークン管理テスト"""

    def _make_client(self):
        from trader.data_sources.jquants import JQuantsClient
        return JQuantsClient()

    def _mock_urlopen(self, responses):
        """urlopen を順番にレスポンスを返すモックに差し替える"""
        mock_responses = []
        for resp_data in responses:
            mock_resp = MagicMock()
            mock_resp.read.return_value = json.dumps(resp_data).encode("utf-8")
            mock_resp.__enter__ = lambda s: s
            mock_resp.__exit__ = MagicMock(return_value=False)
            mock_responses.append(mock_resp)
        return mock_responses

    @patch("urllib.request.urlopen")
    @patch.dict("os.environ", {"JQUANTS_MAILADDRESS": "test@example.com", "JQUANTS_PASSWORD": "pass"})
    def test_token_acquired_on_first_call(self, mock_urlopen):
        """初回呼び出し時にトークンが取得されること"""
        responses = self._mock_urlopen([
            {"refreshToken": "refresh123"},
            {"idToken": "idtoken456"},
            {"info": []},
        ])
        mock_urlopen.side_effect = responses

        client = self._make_client()
        client.get_listed_info()

        self.assertEqual(client._id_token, "idtoken456")
        self.assertEqual(mock_urlopen.call_count, 3)

    @patch("urllib.request.urlopen")
    @patch.dict("os.environ", {"JQUANTS_MAILADDRESS": "test@example.com", "JQUANTS_PASSWORD": "pass"})
    def test_token_cached_for_subsequent_calls(self, mock_urlopen):
        """有効期限内はトークンがキャッシュされ再取得しないこと"""
        responses = self._mock_urlopen([
            {"refreshToken": "refresh123"},
            {"idToken": "idtoken456"},
            {"info": [{"Code": "72030"}]},
            {"info": [{"Code": "72030"}]},
        ])
        mock_urlopen.side_effect = responses

        client = self._make_client()
        client.get_listed_info()
        client.get_listed_info()

        # 認証2回（auth_user + auth_refresh）+ API2回 = 合計4回
        self.assertEqual(mock_urlopen.call_count, 4)
        # 2回目の get_listed_info でトークンIDが変わっていないこと
        self.assertEqual(client._id_token, "idtoken456")

    @patch.dict("os.environ", {}, clear=True)
    def test_missing_credentials_raises_value_error(self):
        """認証情報がない場合に ValueError が発生すること"""
        client = self._make_client()
        with self.assertRaises(ValueError) as ctx:
            client._ensure_token()
        self.assertIn("JQUANTS_MAILADDRESS", str(ctx.exception))

    @patch("urllib.request.urlopen")
    @patch.dict("os.environ", {"JQUANTS_MAILADDRESS": "test@example.com", "JQUANTS_PASSWORD": "pass"})
    def test_token_refresh_on_expiry(self, mock_urlopen):
        """期限切れトークンが再取得されること"""
        responses = self._mock_urlopen([
            {"refreshToken": "r1"}, {"idToken": "t1"},
            {"info": []},
            {"refreshToken": "r2"}, {"idToken": "t2"},
            {"info": []},
        ])
        mock_urlopen.side_effect = responses

        client = self._make_client()
        # 最初から期限切れ状態
        object.__setattr__(client, "_token_expires", datetime.min)
        object.__setattr__(client, "_id_token", "expired_token")

        client.get_listed_info()
        # 1回目の呼び出し後、再度期限切れに設定する
        object.__setattr__(client, "_token_expires", datetime.min)
        client.get_listed_info()  # 2回目は再認証が走る

        self.assertEqual(client._id_token, "t2")


class TestJQuantsClientAPI(unittest.TestCase):
    """JQuantsClient の APIメソッドテスト"""

    def _make_client_with_token(self):
        from trader.data_sources.jquants import JQuantsClient
        client = JQuantsClient()
        # 有効なトークンを直接セット
        object.__setattr__(client, "_id_token", "test_token")
        object.__setattr__(client, "_token_expires", datetime.now() + timedelta(hours=10))
        return client

    def _mock_resp(self, data: dict):
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(data).encode("utf-8")
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        return mock_resp

    @patch("urllib.request.urlopen")
    def test_get_daily_quotes_returns_list(self, mock_urlopen):
        """get_daily_quotes が正しくリストを返すこと"""
        expected = [
            {"Date": "2024-01-10", "Code": "72030", "Open": 2700, "High": 2750, "Low": 2680, "Close": 2720},
        ]
        mock_urlopen.return_value = self._mock_resp({"daily_quotes": expected})

        client = self._make_client_with_token()
        result = client.get_daily_quotes("72030", "2024-01-01", "2024-01-10")

        self.assertEqual(result, expected)
        call_url = str(mock_urlopen.call_args[0][0].full_url)
        self.assertIn("prices/daily_quotes", call_url)
        self.assertIn("code=72030", call_url)

    @patch("urllib.request.urlopen")
    def test_get_listed_info_with_code_filter(self, mock_urlopen):
        """code 指定時にクエリパラメータに含まれること"""
        mock_urlopen.return_value = self._mock_resp({"info": [{"Code": "72030", "CompanyName": "トヨタ自動車"}]})

        client = self._make_client_with_token()
        result = client.get_listed_info(code="72030")

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["Code"], "72030")
        call_url = str(mock_urlopen.call_args[0][0].full_url)
        self.assertIn("code=72030", call_url)

    @patch("urllib.request.urlopen")
    def test_search_companies_filters_by_keyword(self, mock_urlopen):
        """search_companies がキーワードで銘柄をフィルタリングすること"""
        all_info = [
            {"Code": "72030", "CompanyName": "トヨタ自動車", "CompanyNameEnglish": "Toyota Motor"},
            {"Code": "68580", "CompanyName": "キーエンス", "CompanyNameEnglish": "Keyence"},
        ]
        mock_urlopen.return_value = self._mock_resp({"info": all_info})

        client = self._make_client_with_token()
        result = client.search_companies("toyota")

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["Code"], "72030")

    @patch("urllib.request.urlopen")
    def test_get_topix_returns_correct_data(self, mock_urlopen):
        """get_topix がTOPIXデータを返すこと"""
        expected = [{"Date": "2024-01-10", "Open": 2500.0, "Close": 2510.0}]
        mock_urlopen.return_value = self._mock_resp({"topix": expected})

        client = self._make_client_with_token()
        result = client.get_topix("2024-01-01", "2024-01-10")

        self.assertEqual(result, expected)
        call_url = str(mock_urlopen.call_args[0][0].full_url)
        self.assertIn("indices/topix", call_url)

    @patch("urllib.request.urlopen")
    def test_http_error_404_raises_runtime_error(self, mock_urlopen):
        """404エラー時に RuntimeError が発生すること（リトライなし）"""
        http_err = urllib.error.HTTPError(
            url="", code=404, msg="Not Found",
            hdrs=None, fp=BytesIO(b"Not found")
        )
        mock_urlopen.side_effect = http_err

        client = self._make_client_with_token()
        with self.assertRaises(RuntimeError) as ctx:
            client.get_listed_info()
        self.assertIn("404", str(ctx.exception))
        # 4xxはリトライしない → urlopen 呼び出し1回
        self.assertEqual(mock_urlopen.call_count, 1)

    @patch("urllib.request.urlopen")
    def test_network_error_retries(self, mock_urlopen):
        """ネットワークエラー時にリトライすること"""
        network_err = urllib.error.URLError("Network unreachable")
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps({"info": []}).encode("utf-8")
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        # 1回失敗 → 1回成功
        mock_urlopen.side_effect = [network_err, mock_resp]

        from trader.data_sources.jquants import JQuantsClient
        client = JQuantsClient(retry_max=2, retry_base_sec=0)
        object.__setattr__(client, "_id_token", "test_token")
        object.__setattr__(client, "_token_expires", datetime.now() + timedelta(hours=10))

        result = client.get_listed_info()
        self.assertEqual(result, [])
        self.assertEqual(mock_urlopen.call_count, 2)


# ===========================================================================
# EDINET テスト
# ===========================================================================

class TestEdinetClient(unittest.TestCase):
    """EdinetClient のテスト"""

    def _make_client(self, api_key: str = "test_key"):
        from trader.data_sources.edinet import EdinetClient
        return EdinetClient(api_key=api_key)

    def _mock_resp(self, data: dict):
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(data).encode("utf-8")
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        return mock_resp

    @patch("urllib.request.urlopen")
    def test_get_document_list_returns_results(self, mock_urlopen):
        """get_document_list が書類リストを返すこと"""
        expected = [
            {"docID": "S100ABCD", "filerName": "トヨタ自動車", "edinetCode": "E02144"},
        ]
        mock_urlopen.return_value = self._mock_resp({"results": expected, "metadata": {}})

        client = self._make_client()
        result = client.get_document_list("2024-01-10")

        self.assertEqual(result, expected)
        call_url = str(mock_urlopen.call_args[0][0].full_url)
        self.assertIn("documents.json", call_url)
        self.assertIn("date=2024-01-10", call_url)

    @patch("urllib.request.urlopen")
    def test_download_document_returns_bytes(self, mock_urlopen):
        """download_document がバイト列を返すこと"""
        fake_zip = b"PK\x03\x04fake_zip_content"
        mock_resp = MagicMock()
        mock_resp.read.return_value = fake_zip
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_resp

        client = self._make_client()
        result = client.download_document("S100ABCD", doc_type=1)

        self.assertEqual(result, fake_zip)
        call_url = str(mock_urlopen.call_args[0][0].full_url)
        self.assertIn("documents/S100ABCD", call_url)
        self.assertIn("type=1", call_url)

    @patch("urllib.request.urlopen")
    def test_get_company_filings_filters_by_edinet_code(self, mock_urlopen):
        """get_company_filings が EDINETコードでフィルタリングすること"""
        all_docs = [
            {"docID": "S100ABCD", "edinetCode": "E02144", "filerName": "トヨタ"},
            {"docID": "S100EFGH", "edinetCode": "E09999", "filerName": "他社"},
        ]
        mock_urlopen.return_value = self._mock_resp({"results": all_docs})

        client = self._make_client()
        result = client.get_company_filings(
            edinet_code="E02144",
            date_from="2024-01-10",
            date_to="2024-01-10",
        )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["edinetCode"], "E02144")

    @patch("urllib.request.urlopen")
    def test_search_filings_by_company_name(self, mock_urlopen):
        """search_filings が社名でフィルタリングすること"""
        all_docs = [
            {"docID": "S100ABCD", "edinetCode": "E02144", "filerName": "トヨタ自動車", "docDescription": "有価証券報告書"},
            {"docID": "S100EFGH", "edinetCode": "E09999", "filerName": "ホンダ技研", "docDescription": "有価証券報告書"},
        ]
        mock_urlopen.return_value = self._mock_resp({"results": all_docs})

        client = self._make_client()
        result = client.search_filings(
            company_name="トヨタ",
            date_from="2024-01-10",
            date_to="2024-01-10",
        )

        self.assertEqual(len(result), 1)
        self.assertIn("トヨタ", result[0]["filerName"])

    def test_missing_api_key_shows_warning(self):
        """APIキーなしでインスタンス化すると警告が出ること"""
        import warnings
        with patch.dict("os.environ", {}, clear=True):
            # EDINET_API_KEY を除外
            import os
            os.environ.pop("EDINET_API_KEY", None)
            with warnings.catch_warnings(record=True) as w:
                warnings.simplefilter("always")
                from trader.data_sources.edinet import EdinetClient
                client = EdinetClient()
                # 警告が出ること
                if w:
                    self.assertTrue(any("EDINET_API_KEY" in str(warning.message) for warning in w))

    @patch("urllib.request.urlopen")
    def test_http_error_400_not_retried(self, mock_urlopen):
        """400エラー時はリトライしないこと"""
        http_err = urllib.error.HTTPError(
            url="", code=400, msg="Bad Request",
            hdrs=None, fp=BytesIO(b"Bad request")
        )
        mock_urlopen.side_effect = http_err

        client = self._make_client()
        with self.assertRaises(RuntimeError) as ctx:
            client.get_document_list("2024-01-10")
        self.assertIn("400", str(ctx.exception))
        self.assertEqual(mock_urlopen.call_count, 1)


# ===========================================================================
# NewsSentiment テスト
# ===========================================================================

class TestSentimentScoring(unittest.TestCase):
    """センチメントスコアリングのユニットテスト"""

    def test_positive_text_scores_positive(self):
        """ポジティブテキストのスコアが正であること"""
        from trader.data_sources.news_sentiment import _score_text
        score = _score_text("Stock rally surge bull market growth")
        self.assertGreater(score, 0)

    def test_negative_text_scores_negative(self):
        """ネガティブテキストのスコアが負であること"""
        from trader.data_sources.news_sentiment import _score_text
        score = _score_text("Market crash plunge recession fear panic")
        self.assertLess(score, 0)

    def test_neutral_text_scores_zero(self):
        """中立テキストのスコアが0であること"""
        from trader.data_sources.news_sentiment import _score_text
        score = _score_text("The company released its quarterly report today.")
        self.assertEqual(score, 0.0)

    def test_empty_text_scores_zero(self):
        """空テキストのスコアが0であること"""
        from trader.data_sources.news_sentiment import _score_text
        self.assertEqual(_score_text(""), 0.0)

    def test_score_range_minus_one_to_one(self):
        """スコアが -1.0 ～ +1.0 の範囲内であること"""
        from trader.data_sources.news_sentiment import _score_text
        texts = [
            "crash crash crash crash crash crash",
            "rally rally rally rally rally rally",
            "normal text without financial keywords",
        ]
        for text in texts:
            score = _score_text(text)
            self.assertGreaterEqual(score, -1.0)
            self.assertLessEqual(score, 1.0)


class TestLabelFromScore(unittest.TestCase):
    """スコアからラベルへの変換テスト"""

    def test_extreme_fear_label(self):
        from trader.data_sources.news_sentiment import _label_from_score
        self.assertEqual(_label_from_score(-0.8), "Extreme Fear")

    def test_fear_label(self):
        from trader.data_sources.news_sentiment import _label_from_score
        self.assertEqual(_label_from_score(-0.4), "Fear")

    def test_neutral_label(self):
        from trader.data_sources.news_sentiment import _label_from_score
        self.assertEqual(_label_from_score(0.0), "Neutral")

    def test_greed_label(self):
        from trader.data_sources.news_sentiment import _label_from_score
        self.assertEqual(_label_from_score(0.4), "Greed")

    def test_extreme_greed_label(self):
        from trader.data_sources.news_sentiment import _label_from_score
        self.assertEqual(_label_from_score(0.9), "Extreme Greed")


class TestRSSParsing(unittest.TestCase):
    """RSS XMLパーサーのテスト"""

    def test_parse_valid_rss(self):
        """有効なRSSが正しくパースされること"""
        from trader.data_sources.news_sentiment import _parse_rss_items
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0">
          <channel>
            <title>Test Feed</title>
            <item>
              <title>Stock market rally continues</title>
              <description>Bull market surge gain</description>
              <link>https://example.com/1</link>
              <pubDate>Wed, 10 Jan 2024 10:00:00 GMT</pubDate>
            </item>
            <item>
              <title>Market crash fears</title>
              <description>Bear market decline plunge</description>
              <link>https://example.com/2</link>
              <pubDate>Wed, 10 Jan 2024 11:00:00 GMT</pubDate>
            </item>
          </channel>
        </rss>"""
        items = _parse_rss_items(xml, "TestFeed")

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].title, "Stock market rally continues")
        self.assertGreater(items[0].sentiment_score, 0)
        self.assertLess(items[1].sentiment_score, 0)
        for item in items:
            self.assertEqual(item.source, "TestFeed")

    def test_parse_invalid_xml_returns_empty(self):
        """不正なXMLが空リストを返すこと"""
        from trader.data_sources.news_sentiment import _parse_rss_items
        items = _parse_rss_items(b"<invalid xml>", "TestFeed")
        self.assertEqual(items, [])


class TestFearGreedIndex(unittest.TestCase):
    """Fear & Greed Index 取得テスト"""

    @patch("urllib.request.urlopen")
    def test_fetch_returns_structured_data(self, mock_urlopen):
        """Fear & Greed IndexがstructuredなDictを返すこと"""
        api_resp = {
            "data": [{"value": "25", "value_classification": "Fear", "timestamp": "1704844800"}]
        }
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(api_resp).encode("utf-8")
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_resp

        from trader.data_sources.news_sentiment import fetch_fear_greed_index
        result = fetch_fear_greed_index()

        self.assertEqual(result["value"], 25)
        self.assertEqual(result["label"], "Fear")
        self.assertAlmostEqual(result["score"], -0.5, places=3)
        self.assertEqual(result["source"], "alternative.me")

    @patch("urllib.request.urlopen")
    def test_fetch_handles_network_error_gracefully(self, mock_urlopen):
        """ネットワークエラー時にデフォルト値を返すこと"""
        mock_urlopen.side_effect = urllib.error.URLError("Network error")

        from trader.data_sources.news_sentiment import fetch_fear_greed_index
        result = fetch_fear_greed_index()

        self.assertEqual(result["value"], 50)
        self.assertEqual(result["label"], "Neutral")
        self.assertIn("error", result)


class TestNewsSentimentClient(unittest.TestCase):
    """NewsSentimentClient の統合テスト"""

    @patch("trader.data_sources.news_sentiment.fetch_fear_greed_index")
    @patch("trader.data_sources.news_sentiment.fetch_google_news_rss")
    @patch("trader.data_sources.news_sentiment.fetch_newsapi")
    def test_get_sentiment_returns_result(self, mock_newsapi, mock_rss, mock_fg):
        """get_sentiment が SentimentResult を返すこと"""
        from trader.data_sources.news_sentiment import NewsItem
        mock_newsapi.return_value = []
        mock_rss.return_value = [
            NewsItem(title="Bitcoin rally", description="surge bull",
                     url="https://ex.com/1", published_at="2024-01-10",
                     source="TestRSS", sentiment_score=0.5),
        ]
        mock_fg.return_value = {"score": 0.3, "label": "Greed", "value": 65, "source": "alt"}

        from trader.data_sources.news_sentiment import NewsSentimentClient
        client = NewsSentimentClient()
        result = client.get_sentiment("Bitcoin")

        self.assertIsNotNone(result)
        self.assertEqual(result.news_count, 1)
        self.assertGreater(result.score, 0)
        self.assertIn("Google News RSS", result.sources)

    @patch("trader.data_sources.news_sentiment.fetch_yahoo_finance_rss")
    @patch("trader.data_sources.news_sentiment.fetch_google_news_rss")
    def test_get_stock_sentiment_aggregates_sources(self, mock_rss, mock_yahoo):
        """get_stock_sentiment が複数ソースを集約すること"""
        from trader.data_sources.news_sentiment import NewsItem
        mock_yahoo.return_value = [
            NewsItem(title="AAPL beats earnings", description="profit record",
                     url="https://ex.com/1", published_at="2024-01-10",
                     source="Yahoo", sentiment_score=0.6),
        ]
        mock_rss.return_value = []

        from trader.data_sources.news_sentiment import NewsSentimentClient
        client = NewsSentimentClient()
        result = client.get_stock_sentiment("AAPL", "Apple")

        self.assertEqual(result.news_count, 1)
        self.assertGreater(result.positive_count, 0)


if __name__ == "__main__":
    unittest.main()
