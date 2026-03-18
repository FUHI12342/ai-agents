from typing import Optional
from pathlib import Path

from ..config import TraderConfig, load_config
from .base import Broker
from .paper import PaperBroker

# 対応ブローカー一覧（遅延インポートで依存パッケージを任意インストールにする）
_BROKER_REGISTRY = {
    "bitflyer": ("trader.brokers.bitflyer", "BitflyerBroker"),
    "kabu_station": ("trader.brokers.kabu_station", "KabuStationBroker"),
    "moomoo": ("trader.brokers.moomoo_broker", "MoomooBroker"),
    "alpaca": ("trader.brokers.alpaca_broker", "AlpacaBroker"),
}


def create_broker(config: Optional[TraderConfig] = None) -> Broker:
    """設定に応じたブローカーインスタンスを生成する。

    trader_mode:
        'paper'   → PaperBroker（シミュレーション）
        'testnet' → テストネット対応ブローカー
        'live'    → 本番取引ブローカー

    ccxt_exchange (live/testnet時):
        'bitflyer'     → BitflyerBroker (bitFlyer Lightning API)
        'kabu_station' → KabuStationBroker (kabuステーション® API)
        'moomoo'       → MoomooBroker (moomoo OpenAPI)
        'alpaca'       → AlpacaBroker (Alpaca API)
        その他          → CCXTBroker (CCXT経由)
    """
    if config is None:
        config = load_config()

    if config.trader_mode == 'paper':
        return PaperBroker(config)

    elif config.trader_mode in ('testnet', 'live'):
        if not config.is_live_capable:
            raise ValueError(
                "Live trading not configured properly. "
                "Check TRADER_LIVE_CONFIRM and API keys."
            )

        exchange = getattr(config, 'ccxt_exchange', 'binance')

        if exchange == 'kabu_station':
            from .kabu_station import KabuStationBroker
            return KabuStationBroker(config)
        elif exchange == 'moomoo':
            from .moomoo_broker import MoomooBroker
            return MoomooBroker(config)
        elif exchange == 'alpaca':
            from .alpaca_broker import AlpacaBroker
            return AlpacaBroker(config)
        elif exchange == 'bitflyer':
            from .bitflyer import BitflyerBroker
            return BitflyerBroker(config)
        else:
            from .ccxt_live import CCXTBroker
            return CCXTBroker(config)

    else:
        raise ValueError(f"Unknown trader_mode: {config.trader_mode}")