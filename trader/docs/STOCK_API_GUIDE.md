# 株式取引API完全ガイド

> 最終更新: 2026-03-18

---

## 概要

本ガイドは AI Multi-Trader で利用可能な株式・暗号資産取引APIを網羅的に解説します。
各APIの費用、特徴、Python実装例、登録手順を記載しています。

---

## 日本株API

### 1. kabuステーション API（推奨 ★★★★★）

| 項目 | 内容 |
|------|------|
| 提供元 | 三菱UFJ eスマート証券（旧auカブコム証券） |
| 種類 | REST API + WebSocket |
| 費用 | **完全無料**（口座開設のみ） |
| 信用取引手数料 | **無料**（デイトレード） |
| 動作環境 | Windows PC + kabuステーション常時起動 |
| 対応機能 | 発注・照会・資産残高・歩み値・板情報 |

#### 特徴
- **唯一の無料・正式・Pythonフレンドリーな日本株発注API**
- 信用取引のデイトレードが手数料ゼロのため、HFT/スキャルピングに最適
- REST APIは標準的なHTTPリクエストで利用可能
- WebSocketでリアルタイム価格配信

#### 制限・注意点
- **Windowsのみ**: kabuステーション（デスクトップアプリ）が必要
- kabuステーションを常時起動しておく必要がある
- Linux/Mac では動作不可（Windowsサーバーまたはメイン機で稼働）
- API呼び出し回数に制限あり（過剰呼び出しで一時停止）

#### Python実装例

```python
import requests

BASE_URL = "http://localhost:18080/kabusapi"

# APIパスワード取得（起動ごとに必要）
def get_token(password: str) -> str:
    url = f"{BASE_URL}/token"
    res = requests.post(url, json={"APIPassword": password})
    return res.json()["Token"]

# 銘柄情報取得
def get_symbol_info(token: str, symbol: str) -> dict:
    url = f"{BASE_URL}/symbol/{symbol}@1"  # @1 = 東証
    headers = {"X-API-KEY": token}
    return requests.get(url, headers=headers).json()

# 成行注文
def place_market_order(token: str, symbol: str, side: int, qty: int) -> dict:
    """
    side: 1=売, 2=買
    """
    url = f"{BASE_URL}/sendorder"
    headers = {"X-API-KEY": token}
    payload = {
        "Password": "取引パスワード",
        "Symbol": symbol,
        "Exchange": 1,           # 1=東証
        "SecurityType": 1,       # 1=株式
        "Side": str(side),
        "CashMargin": 1,         # 1=現物, 2=信用
        "MarginTradeType": 1,    # 1=制度信用
        "DelivType": 2,          # 2=お預り金
        "AccountType": 4,        # 4=特定
        "Qty": qty,
        "FrontOrderType": 10,    # 10=成行
        "Price": 0,
        "ExpireDay": 0,
    }
    return requests.post(url, headers=headers, json=payload).json()

# WebSocket リアルタイム価格
import websocket
import json

def on_message(ws, message):
    data = json.loads(message)
    print(f"現値: {data.get('CurrentPrice')} 時刻: {data.get('CurrentPriceTime')}")

def subscribe_realtime(token: str, symbol: str):
    ws = websocket.WebSocketApp(
        f"ws://localhost:18080/kabusapi/websocket",
        header={"X-API-KEY": token},
        on_message=on_message
    )
    # 銘柄登録
    requests.put(
        f"http://localhost:18080/kabusapi/register",
        headers={"X-API-KEY": token},
        json={"Symbols": [{"Symbol": symbol, "Exchange": 1}]}
    )
    ws.run_forever()
```

#### 登録手順
1. https://kabu.com/ にアクセス
2. 「口座開設」→ 本人確認書類をアップロード
3. 審査・開設完了（1〜2週間）
4. kabuステーションをダウンロード・インストール
5. 「API申込」メニューからAPIを有効化
6. APIパスワードを設定

---

### 2. J-Quants API（データのみ ★★★★★）

| 項目 | 内容 |
|------|------|
| 提供元 | 日本取引所グループ（JPX） |
| 種類 | REST API |
| 費用 | ¥0〜¥16,500/月 |
| データ | 日足・分足・ティック・財務・空売り |
| 発注機能 | **なし**（データのみ） |

#### プラン詳細

| プラン | 月額 | 日足 | 分足 | ティック | 財務 | 板情報 |
|--------|------|------|------|---------|------|--------|
| Free | ¥0 | ○（15年） | - | - | - | - |
| Light | ¥1,100 | ○ | - | - | ○ | - |
| Standard | ¥3,300 | ○ | ○（5年） | - | ○ | ○ |
| Premium | ¥16,500 | ○ | ○ | ○ | ○ | ○ |

#### Python実装例

```python
import jquantsapi
import pandas as pd

# クライアント初期化（メールアドレス・パスワードで認証）
client = jquantsapi.Client(
    mail_address="your@email.com",
    password="your_password"
)

# 日足データ取得
def get_daily_prices(code: str, from_date: str, to_date: str) -> pd.DataFrame:
    df = client.get_prices_daily_quotes(
        code=code,
        from_yyyymmdd=from_date,
        to_yyyymmdd=to_date
    )
    return df

# 全銘柄一覧取得
def get_all_stocks() -> pd.DataFrame:
    return client.get_listed_info()

# 財務データ取得（Light以上）
def get_financial_statements(code: str) -> pd.DataFrame:
    return client.get_fins_statements(code=code)

# 使用例
prices = get_daily_prices("7203", "20240101", "20261231")  # トヨタ
print(prices.head())
```

- 公式: https://jpx-jquants.com/
- SDK: `pip install jquants-api-client`

---

### 3. EDINET API（開示情報 ★★★★☆）

| 項目 | 内容 |
|------|------|
| 提供元 | 金融庁 |
| 費用 | **完全無料** |
| データ | 有価証券報告書、決算短信、大量保有報告書 |
| 形式 | JSON / XBRL / PDF |

```python
import requests

EDINET_BASE = "https://disclosure.edinet-fsa.go.jp/api/v2"

def get_documents(date: str) -> list:
    """指定日の提出書類一覧を取得"""
    url = f"{EDINET_BASE}/documents.json"
    params = {"date": date, "type": 2}  # type=2: 有価証券報告書
    res = requests.get(url, params=params)
    return res.json()["results"]

def download_document(doc_id: str, file_type: int = 5) -> bytes:
    """書類本文をダウンロード（file_type=5: CSVデータ）"""
    url = f"{EDINET_BASE}/documents/{doc_id}"
    params = {"type": file_type}
    return requests.get(url, params=params).content
```

---

### 4. 楽天証券 RSS（非推奨 ★★☆☆☆）

| 項目 | 内容 |
|------|------|
| 種類 | Excelアドイン（REST APIではない）|
| Python連携 | xlwings経由で間接的に可能 |
| 安定性 | 低（Excelプロセス依存） |
| 評価 | 自動売買には不推奨 |

```python
# xlwings経由（参考のみ・非推奨）
import xlwings as xw

def get_price_via_rss(symbol: str) -> float:
    """RSSワークシートから現値を取得（極めて不安定）"""
    wb = xw.Book("RSS_Template.xlsx")
    ws = wb.sheets["Sheet1"]
    ws["A1"].value = f"=RssInfo({symbol},現値)"
    xw.apps[0].calculate()
    return ws["A1"].value
```

**なぜ非推奨か**: Excelプロセスが必要、応答が遅い、クラッシュリスクが高い、本格的なHFTには耐えられない。

---

### 5. SBI証券 / マネックス / GMO / 松井（API非対応）

現時点でこれらの証券会社は**個人向け株式取引APIを提供していません**。
スクレイピングは利用規約違反のため不可。

---

## 米国株API

### 1. Alpaca Markets（推奨 ★★★★★）

| 項目 | 内容 |
|------|------|
| 提供元 | Alpaca Securities LLC（米SEC登録）|
| 費用 | **完全無料**（手数料ゼロ） |
| 機能 | 発注・ヒストリカルデータ・リアルタイム（無料版は遅延15分）|
| ペーパートレード | **あり**（本番環境と同一API）|

```python
import alpaca_trade_api as tradeapi

api = tradeapi.REST(
    key_id="APCA_API_KEY_ID",
    secret_key="APCA_API_SECRET_KEY",
    base_url="https://paper-api.alpaca.markets"  # ペーパートレード
    # base_url="https://api.alpaca.markets"     # 本番
)

# 残高確認
account = api.get_account()
print(f"資産: ${account.equity}")

# 成行注文
order = api.submit_order(
    symbol="AAPL",
    qty=10,
    side="buy",
    type="market",
    time_in_force="gtc"
)

# ヒストリカルデータ
bars = api.get_bars("AAPL", "1Day", start="2024-01-01", end="2024-12-31").df
```

- 公式: https://alpaca.markets/
- SDK: `pip install alpaca-trade-api`
- 登録: メールアドレスのみ（米国居住者以外もペーパートレードは可能）

---

### 2. moomoo（フィラテル証券）（推奨 ★★★★☆）

| 項目 | 内容 |
|------|------|
| 提供元 | Futu Holdings（NASDAQ上場）|
| 費用 | 口座開設のみ（$0手数料） |
| 機能 | 米国株・香港株・日本株の発注 |
| API | OpenD経由のローカルAPI |

```python
from moomoo import OpenSecTradeContext, TradeSide, OrderType, TrdEnv

# OpenD（デスクトップアプリ）が起動している必要あり
with OpenSecTradeContext(
    filter_trd_mkt=TrdMarket.US,
    host="127.0.0.1",
    port=11111,
    trd_env=TrdEnv.REAL
) as trd_ctx:
    ret, data = trd_ctx.place_order(
        price=150.0,
        qty=100,
        code="US.AAPL",
        trd_side=TradeSide.BUY,
        order_type=OrderType.MARKET,
        trd_env=TrdEnv.REAL,
    )
```

- 公式: https://www.moomoo.com/
- SDK: `pip install futu-api`

---

### 3. Interactive Brokers TWS API（上級者向け ★★★★☆）

| 項目 | 内容 |
|------|------|
| 提供元 | Interactive Brokers Group |
| 費用 | 口座開設のみ（最低入金$0〜）|
| 機能 | 全市場（株・オプション・先物・FX・債券）|
| 難易度 | 高い（TWS常時起動、複雑なAPI）|

```python
from ib_insync import IB, Stock, MarketOrder

ib = IB()
ib.connect("127.0.0.1", 7497, clientId=1)  # TWS/IBGateway起動が必要

# AAPL成行買い
contract = Stock("AAPL", "SMART", "USD")
order = MarketOrder("BUY", 100)
trade = ib.placeOrder(contract, order)
ib.sleep(2)
print(trade.orderStatus.status)

ib.disconnect()
```

- SDK: `pip install ib_insync`
- 公式API: https://interactivebrokers.github.io/tws-api/

---

## 暗号資産API

### 1. CCXT（統合ライブラリ ★★★★★）

| 項目 | 内容 |
|------|------|
| 対応取引所 | 100以上（Binance, Bybit, OKX, Coinbase等）|
| 費用 | **完全無料**（各取引所のAPIキーが必要）|
| 機能 | 現物・先物・オプション発注、ヒストリカルデータ |

```python
import ccxt

# Binance
exchange = ccxt.binance({
    "apiKey": "YOUR_API_KEY",
    "secret": "YOUR_SECRET",
    "options": {"defaultType": "future"}  # 先物
})

# OHLCVデータ取得
ohlcv = exchange.fetch_ohlcv("BTC/USDT", "1h", limit=200)
df = pd.DataFrame(ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"])

# 成行買い
order = exchange.create_market_buy_order("BTC/USDT", 0.001)

# 指値売り
order = exchange.create_limit_sell_order("BTC/USDT", 0.001, 75000.0)

# 全取引所共通インターフェース（Bybitに切り替えも同じコード）
exchange = ccxt.bybit({
    "apiKey": "BYBIT_KEY",
    "secret": "BYBIT_SECRET"
})
```

- SDK: `pip install ccxt`
- 公式: https://github.com/ccxt/ccxt

---

### 2. Binance 直接API（高頻度向け ★★★★☆）

```python
from binance.client import Client
from binance.streams import ThreadedWebsocketManager

client = Client(api_key="KEY", api_secret="SECRET")

# WebSocketでリアルタイムティック
twm = ThreadedWebsocketManager(api_key="KEY", api_secret="SECRET")
twm.start()

def handle_socket_message(msg):
    print(f"価格: {msg['p']} 数量: {msg['q']}")

twm.start_trade_socket(callback=handle_socket_message, symbol="BTCUSDT")
```

- SDK: `pip install python-binance`

---

## 為替・コモディティAPI

### 1. OANDA（FX ★★★★☆）

```python
import oandapyV20
import oandapyV20.endpoints.orders as orders

client = oandapyV20.API(access_token="OANDA_TOKEN")

# USDJPY成行買い
order_data = {
    "order": {
        "type": "MARKET",
        "instrument": "USD_JPY",
        "units": "10000",  # 正=買い, 負=売り
        "timeInForce": "FOK",
    }
}
r = orders.OrderCreate("ACCOUNT_ID", data=order_data)
client.request(r)
```

- 公式: https://developer.oanda.com/
- SDK: `pip install oandapyV20`

---

## 本システムでの推奨組み合わせ

| 用途 | 推奨API | 費用 | 備考 |
|------|--------|------|------|
| 日本株 価格データ | J-Quants | ¥0〜¥16,500/月 | 段階的にアップグレード |
| 日本株 発注 | kabuステーション | ¥0 | Windows必須 |
| 米国株 データ+発注 | Alpaca Markets | ¥0 | 最初はペーパー推奨 |
| 米国株 高機能 | IBKR TWS | ¥0 | 経験者向け |
| 暗号資産 統合 | CCXT + Binance | ¥0 | デファクトスタンダード |
| 日本株 開示情報 | EDINET | ¥0 | NLP分析に利用 |
| 米国株補助データ | yfinance | ¥0 | 非公式・安定性注意 |
| ニュース | NewsAPI | ¥0 | 月100件まで無料 |

---

## APIキー登録手順

### kabuステーション API
1. [三菱UFJ eスマート証券](https://kabu.com/) にアクセス
2. 「口座開設を申し込む」→ 個人情報入力
3. 本人確認書類（運転免許証 or マイナンバー）アップロード
4. 審査完了メール受信（1〜2週間）
5. ログイン → 「取引ツール」→「kabuステーション」ダウンロード
6. kabuステーション起動 → 設定 → 「kabu STATION API」→「API申込」
7. APIパスワードを設定（8文字以上、英数字記号混在）

### J-Quants
1. [jpx-jquants.com](https://jpx-jquants.com/) にアクセス
2. 「無料ではじめる」→ メールアドレスとパスワードで登録
3. メール確認後、ダッシュボードから `refresh_token` を取得
4. `pip install jquants-api-client`
5. 初回認証:
```python
import jquantsapi
client = jquantsapi.Client(mail_address="your@email.com", password="pass")
```

### Alpaca Markets
1. [alpaca.markets](https://alpaca.markets/) → 「Get Started」
2. メールアドレスで登録（本人確認書類不要でペーパートレード可能）
3. ダッシュボード → 「Paper Trading」→ 「API Keys」
4. `APCA-API-KEY-ID` と `APCA-API-SECRET-KEY` をメモ
5. 本番口座は米国在住または対応国の確認が必要

### Binance
1. [binance.com](https://www.binance.com/) → 「アカウント登録」
2. メールアドレス → KYC（本人確認）完了
3. アカウント → セキュリティ → API管理 → 「APIを作成」
4. IP制限を設定（セキュリティ強化）
5. Read / Spot Trade / Futures Trade 権限を付与

### EDINET
- 登録不要。APIキー不要。
- ただし大量アクセスは控えること（1秒1リクエスト程度）

---

## セキュリティベストプラクティス

### APIキー管理
```bash
# .env ファイルに保存（.gitignore に必ず追加）
KABU_API_PASSWORD=your_password
JQUANTS_EMAIL=your@email.com
JQUANTS_PASSWORD=your_pass
ALPACA_API_KEY=PKXXXXXXXXXXXXXXXX
ALPACA_SECRET_KEY=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
BINANCE_API_KEY=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
BINANCE_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

```python
# Python で読み込む
from dotenv import load_dotenv
import os

load_dotenv()
api_key = os.getenv("BINANCE_API_KEY")
```

### IP制限（推奨）
- Binance: APIキー作成時に `許可されたIPアドレス` を設定
- Alpaca: ダッシュボードでIP制限可能
- 自宅の固定IPがある場合は必ず設定

### 権限最小化
- データ取得専用のキーと、発注可能なキーを分ける
- ペーパートレード中は本番APIキーを使わない

---

*本文書は2026年3月時点の情報に基づきます。各APIの仕様・価格は変更される場合があります。*
