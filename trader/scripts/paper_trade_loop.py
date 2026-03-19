"""Autonomous paper trading loop.

Run: python -m trader.scripts.paper_trade_loop
     python -m trader.scripts.paper_trade_loop --interval 6h --symbols BTCUSDT,ETHUSDT

Runs continuously, executing paper trades based on ensemble strategy signals.
Safe to leave running unattended.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
LOG_DIR = Path("C:/ai-data/trader/logs")
LOG_DIR.mkdir(parents=True, exist_ok=True)

STATE_FILE_DEFAULT = Path("C:/ai-data/trader/paper_trade_state.json")
DATA_DIR_DEFAULT = Path("C:/ai-data/trader/data")

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TradeDecision:
    timestamp: str
    symbol: str
    signal: int          # 1=BUY, 0=SELL/CASH, -1=HOLD/NO_SIGNAL
    confidence: float
    strategy_votes: Dict[str, int]
    risk_score: float
    action_taken: str    # "BUY", "SELL", "HOLD", "BLOCKED_BY_RISK"
    reason: str
    price: float
    portfolio_value: float


@dataclass(frozen=True)
class CycleResult:
    timestamp: str
    cycle_num: int
    symbols_processed: List[str]
    decisions: List[Dict[str, Any]]
    portfolio_value: float
    daily_pnl: float
    errors: List[str]


# ---------------------------------------------------------------------------
# CSV loader
# ---------------------------------------------------------------------------

def _load_csv_ohlcv(csv_path: Path, limit: int = 500) -> List[Tuple]:
    """Binance形式CSV（1行目URL、2行目ヘッダー）を読み込んでOHLCVタプルのリストを返す。

    Returns list of (unix_ms, open, high, low, close, volume) in ascending order.
    """
    if not csv_path.exists():
        return []
    df = pd.read_csv(csv_path, skiprows=1, header=0)
    # 必要なカラムを確認
    required = {"Unix", "Open", "High", "Low", "Close"}
    if not required.issubset(df.columns):
        return []
    df = df.sort_values("Unix", ascending=True).tail(limit).reset_index(drop=True)
    volume_col = "Volume BTC" if "Volume BTC" in df.columns else "volume"
    ohlcv = [
        (
            int(row["Unix"]),
            float(row["Open"]),
            float(row["High"]),
            float(row["Low"]),
            float(row["Close"]),
            float(row.get(volume_col, 0)),
        )
        for _, row in df.iterrows()
    ]
    return ohlcv


def _latest_close(ohlcv: List[Tuple]) -> Optional[float]:
    """最新終値を返す。"""
    if not ohlcv:
        return None
    return float(ohlcv[-1][4])


# ---------------------------------------------------------------------------
# Internal paper broker
# ---------------------------------------------------------------------------

class InternalBroker:
    """シンプルな内部ペーパーブローカー。状態dictを直接更新する。"""

    def __init__(self, fee_rate: float = 0.001):
        self.fee_rate = fee_rate

    def buy(
        self,
        state: Dict[str, Any],
        symbol: str,
        price: float,
        risk_pct: float = 0.9,
    ) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
        """現金の risk_pct を使って購入。イミュータブルに新しいstateを返す。"""
        cash = float(state.get("cash", 0.0))
        positions = dict(state.get("positions", {}))
        trade_history = list(state.get("trade_history", []))

        if cash <= 0 or price <= 0:
            return state, None

        # 既にポジションがある場合はスキップ
        if symbol in positions and positions[symbol].get("qty", 0) > 0:
            return state, None

        spend = cash * risk_pct
        fee = spend * self.fee_rate
        spend_net = spend - fee
        qty = spend_net / price

        new_cash = cash - spend
        new_positions = {
            **positions,
            symbol: {"qty": qty, "avg_price": price, "entry_time": datetime.now().isoformat()},
        }

        trade = {
            "time": datetime.now().isoformat(),
            "symbol": symbol,
            "side": "BUY",
            "qty": qty,
            "price": price,
            "cost": spend,
            "fee": fee,
        }
        new_history = trade_history + [trade]

        new_state = {
            **state,
            "cash": new_cash,
            "positions": new_positions,
            "trade_history": new_history,
        }
        return new_state, trade

    def sell(
        self,
        state: Dict[str, Any],
        symbol: str,
        price: float,
    ) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
        """全ポジションを売却。"""
        positions = dict(state.get("positions", {}))
        trade_history = list(state.get("trade_history", []))

        pos = positions.get(symbol)
        if not pos or pos.get("qty", 0) <= 0:
            return state, None

        qty = float(pos["qty"])
        proceeds = qty * price
        fee = proceeds * self.fee_rate
        net_proceeds = proceeds - fee
        avg_price = float(pos.get("avg_price", price))
        pnl = (price - avg_price) * qty - fee

        new_positions = {k: v for k, v in positions.items() if k != symbol}

        trade = {
            "time": datetime.now().isoformat(),
            "symbol": symbol,
            "side": "SELL",
            "qty": qty,
            "price": price,
            "proceeds": net_proceeds,
            "fee": fee,
            "pnl": pnl,
        }
        new_history = trade_history + [trade]

        new_state = {
            **state,
            "cash": float(state.get("cash", 0.0)) + net_proceeds,
            "positions": new_positions,
            "trade_history": new_history,
        }
        return new_state, trade


# ---------------------------------------------------------------------------
# Main loop class
# ---------------------------------------------------------------------------

class PaperTradeLoop:
    """自律ペーパートレードループ。"""

    def __init__(
        self,
        symbols: List[str] = None,
        interval_seconds: int = 21600,    # デフォルト 6時間
        strategy_name: str = "regime_ensemble",
        initial_capital: float = 10000.0,
        fee_rate: float = 0.001,
        state_file: Path = STATE_FILE_DEFAULT,
        data_dir: Path = DATA_DIR_DEFAULT,
        use_alpaca: bool = False,
        risk_score_limit: float = 80.0,   # これ以上はBLOCKED
    ):
        self.symbols = [s.replace("/", "") for s in (symbols or ["BTCUSDT", "ETHUSDT"])]
        self.interval = interval_seconds
        self.strategy_name = strategy_name
        self.initial_capital = initial_capital
        self.fee_rate = fee_rate
        self.state_file = state_file
        self.data_dir = data_dir
        self.use_alpaca = use_alpaca
        self.risk_score_limit = risk_score_limit
        self.cycle_count = 0
        self.state = self._load_state()
        self.broker = InternalBroker(fee_rate=fee_rate)
        self.logger = self._setup_logging()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def _setup_logging(self) -> logging.Logger:
        logger = logging.getLogger("paper_trade_loop")
        if logger.handlers:
            return logger
        logger.setLevel(logging.INFO)
        fh = logging.FileHandler(LOG_DIR / "paper_trade_loop.log", encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(fh)
        ch = logging.StreamHandler()
        ch.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(ch)
        return logger

    def _load_state(self) -> Dict[str, Any]:
        if self.state_file.exists():
            try:
                return json.loads(self.state_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                pass
        return {
            "cash": self.initial_capital,
            "positions": {},            # symbol -> {"qty": float, "avg_price": float}
            "trade_history": [],
            "equity_history": [],
            "strategy_states": {},      # symbol -> prev_state for strategy
            "created_at": datetime.now().isoformat(),
        }

    def _save_state(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(
            json.dumps(self.state, indent=2, default=str), encoding="utf-8"
        )

    # ------------------------------------------------------------------
    # Portfolio value
    # ------------------------------------------------------------------

    def _portfolio_value(self, prices: Dict[str, float]) -> float:
        """現在のポートフォリオ価値（現金 + ポジション時価）を計算。"""
        total = float(self.state.get("cash", 0.0))
        for sym, pos in self.state.get("positions", {}).items():
            qty = float(pos.get("qty", 0))
            price = prices.get(sym, float(pos.get("avg_price", 0)))
            total += qty * price
        return total

    # ------------------------------------------------------------------
    # Strategy runner
    # ------------------------------------------------------------------

    def _run_strategy(self, symbol: str, ohlcv: List[Tuple]) -> Tuple[int, str, float, Dict]:
        """指定シンボルのストラテジーを実行してシグナルを返す。

        Returns: (signal, reason, confidence, strategy_votes_dict)
        """
        if not ohlcv or len(ohlcv) < 30:
            return -1, "データ不足", 0.0, {}

        prev_state = self.state.get("strategy_states", {}).get(symbol, {})

        try:
            from trader.strategies.regime_ensemble import RegimeEnsembleStrategy
            target, reason, new_state = RegimeEnsembleStrategy.calculate_signal(
                ohlcv, prev_state=prev_state
            )
            # strategy_states を更新（新しいstateで）
            strat_states = dict(self.state.get("strategy_states", {}))
            strat_states[symbol] = new_state
            self.state = {**self.state, "strategy_states": strat_states}

            # confidenceを regime の確率から取得
            confidence = float(new_state.get("regime_probability", 0.5))

            # strategy_votes: sub_signalsがあれば取得
            votes = new_state.get("sub_signals", {})

            return target, reason, confidence, votes

        except Exception as e:
            self.logger.warning(f"ストラテジー実行エラー ({symbol}): {e}")
            return -1, f"strategy_error:{e}", 0.0, {}

    # ------------------------------------------------------------------
    # Risk check
    # ------------------------------------------------------------------

    def _risk_check(self, prices: Dict[str, float]) -> Tuple[float, List[str]]:
        """リスクスナップショットを取得してリスクスコアとアラートを返す。"""
        try:
            from trader.risk.realtime_monitor import RealtimeRiskMonitor

            monitor = RealtimeRiskMonitor()
            portfolio_value = self._portfolio_value(prices)

            # ポジションの時価
            positions_value: Dict[str, float] = {}
            for sym, pos in self.state.get("positions", {}).items():
                qty = float(pos.get("qty", 0))
                price = prices.get(sym, float(pos.get("avg_price", 0)))
                positions_value[sym] = qty * price

            # リターン履歴（equity_historyから計算）
            eq_hist = self.state.get("equity_history", [])
            returns_history: Dict[str, np.ndarray] = {}
            if len(eq_hist) > 5:
                values = [float(e.get("value", portfolio_value)) for e in eq_hist[-60:]]
                arr = np.array(values)
                ret = np.diff(arr) / np.maximum(arr[:-1], 1.0)
                for sym in (positions_value or {sym: 0 for sym in self.symbols}):
                    returns_history[sym] = ret

            snapshot = monitor.take_snapshot(
                portfolio_value=portfolio_value,
                positions=positions_value,
                returns_history=returns_history,
            )
            return snapshot.risk_score, snapshot.alerts

        except Exception as e:
            self.logger.warning(f"リスクチェック失敗: {e}")
            return 0.0, []

    # ------------------------------------------------------------------
    # Report generation
    # ------------------------------------------------------------------

    def _generate_report(self, cycle_result: CycleResult) -> str:
        """サイクル結果の解説レポートを生成してファイルに保存。"""
        report_dir = Path("C:/ai-data/trader/reports")
        report_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_path = report_dir / f"paper_trade_cycle_{ts}.json"

        report = {
            "cycle": cycle_result.cycle_num,
            "timestamp": cycle_result.timestamp,
            "portfolio_value": cycle_result.portfolio_value,
            "daily_pnl": cycle_result.daily_pnl,
            "decisions": cycle_result.decisions,
            "errors": cycle_result.errors,
            "cash": self.state.get("cash"),
            "positions": self.state.get("positions"),
            "trade_count": len(self.state.get("trade_history", [])),
        }
        report_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        return str(report_path)

    # ------------------------------------------------------------------
    # Core cycle
    # ------------------------------------------------------------------

    def run_cycle(self) -> CycleResult:
        """1サイクル分のトレードを実行する。"""
        self.cycle_count += 1
        ts_now = datetime.now().isoformat()
        self.logger.info(f"=== サイクル {self.cycle_count} 開始 ===")
        errors: List[str] = []
        decisions: List[Dict[str, Any]] = []

        # ── Step 1: データ更新 ─────────────────────────────────────────
        for sym in self.symbols:
            try:
                from trader.data_updater import update_data
                old_dt, new_dt, added = update_data(sym, "1d", self.data_dir)
                self.logger.info(f"データ更新 {sym}: {old_dt} → {new_dt} (+{added}行)")
            except Exception as e:
                errors.append(f"data_update_{sym}:{e}")
                self.logger.warning(f"データ更新失敗 ({sym}): {e}")

        # ── Step 2: 各シンボルのOHLCVロード & 最新価格収集 ────────────
        ohlcv_map: Dict[str, List[Tuple]] = {}
        prices: Dict[str, float] = {}

        for sym in self.symbols:
            csv_path = self.data_dir / f"Binance_{sym}_d.csv"
            ohlcv = _load_csv_ohlcv(csv_path, limit=500)
            ohlcv_map[sym] = ohlcv
            close = _latest_close(ohlcv)
            if close:
                prices[sym] = close

        # ── Step 3: ポートフォリオ価値（前回） ────────────────────────
        prev_equity_hist = list(self.state.get("equity_history", []))
        pv_before = self._portfolio_value(prices)

        # ── Step 4: リスクチェック ─────────────────────────────────────
        risk_score, risk_alerts = self._risk_check(prices)
        if risk_alerts:
            self.logger.warning(f"リスクアラート: {risk_alerts}")

        # ── Step 5: 各シンボルのシグナル & 取引判断 ───────────────────
        for sym in self.symbols:
            try:
                ohlcv = ohlcv_map.get(sym, [])
                price = prices.get(sym)
                if not ohlcv or not price:
                    errors.append(f"no_data_{sym}")
                    continue

                signal, reason, confidence, votes = self._run_strategy(sym, ohlcv)

                # リスクスコアが高い場合はBLOCK
                if risk_score >= self.risk_score_limit:
                    action = "BLOCKED_BY_RISK"
                    trade = None
                else:
                    # 取引判断: 1=BUY, 0=SELL/CASH, -1=HOLD
                    if signal == 1:
                        new_state, trade = self.broker.buy(
                            self.state, sym, price, risk_pct=0.9
                        )
                        action = "BUY" if trade else "HOLD"
                        self.state = new_state
                    elif signal == 0:
                        new_state, trade = self.broker.sell(self.state, sym, price)
                        action = "SELL" if trade else "HOLD"
                        self.state = new_state
                    else:
                        action = "HOLD"
                        trade = None

                # PnLを計算（取引があった場合）
                pnl_from_trade = float(trade.get("pnl", 0.0)) if (trade and "pnl" in trade) else 0.0

                decision = TradeDecision(
                    timestamp=ts_now,
                    symbol=sym,
                    signal=signal,
                    confidence=confidence,
                    strategy_votes=votes,
                    risk_score=risk_score,
                    action_taken=action,
                    reason=reason,
                    price=price,
                    portfolio_value=pv_before,
                )
                decisions.append(asdict(decision))
                self.logger.info(
                    f"{sym}: signal={signal} action={action} price={price:.2f} "
                    f"confidence={confidence:.2f} reason={reason[:60]}"
                )

                # ── ゲームエンジンに記録 ───────────────────────────────
                if trade:
                    try:
                        from trader.game.engine import GameEngine
                        engine = GameEngine()
                        events = engine.record_trade(
                            symbol=sym,
                            side=action,
                            pnl=pnl_from_trade,
                            strategy=self.strategy_name,
                        )
                        if events:
                            for ev in events.get("events", []):
                                if ev.get("leveled_up"):
                                    self.logger.info(
                                        f"🎮 レベルアップ! Lv.{ev['new_level']} {ev['new_title']}"
                                    )
                                newly = ev.get("newly_unlocked", [])
                                for ach in newly:
                                    self.logger.info(
                                        f"🏆 実績解除: {ach.get('icon','')} {ach.get('name','')}"
                                    )
                    except Exception as ge:
                        self.logger.debug(f"ゲームエンジンエラー（無視）: {ge}")

            except Exception as e:
                errors.append(f"cycle_error_{sym}:{e}")
                self.logger.error(f"シンボル {sym} の処理中にエラー: {e}", exc_info=True)

        # ── Step 6: エクイティ履歴を更新 ──────────────────────────────
        pv_after = self._portfolio_value(prices)
        equity_entry = {"time": ts_now, "value": pv_after}
        self.state = {
            **self.state,
            "equity_history": prev_equity_hist + [equity_entry],
        }

        # ── Step 7: 状態を保存 ────────────────────────────────────────
        self._save_state()

        daily_pnl = pv_after - pv_before

        result = CycleResult(
            timestamp=ts_now,
            cycle_num=self.cycle_count,
            symbols_processed=self.symbols,
            decisions=decisions,
            portfolio_value=pv_after,
            daily_pnl=daily_pnl,
            errors=errors,
        )

        # ── Step 8: レポート生成 ──────────────────────────────────────
        try:
            report_path = self._generate_report(result)
            self.logger.info(f"レポート保存: {report_path}")
        except Exception as e:
            self.logger.warning(f"レポート生成失敗: {e}")

        return result

    # ------------------------------------------------------------------
    # Forever loop
    # ------------------------------------------------------------------

    def run_forever(self) -> None:
        """トレードループを無限に実行する。"""
        self.logger.info(
            f"ペーパートレードループ開始 | 間隔: {self.interval}秒 | "
            f"シンボル: {self.symbols} | 戦略: {self.strategy_name} | "
            f"初期資本: {self.initial_capital:,.2f}"
        )

        while True:
            try:
                result = self.run_cycle()
                self.logger.info(
                    f"サイクル {result.cycle_num} 完了 | "
                    f"ポートフォリオ: {result.portfolio_value:,.2f} | "
                    f"損益: {result.daily_pnl:+.2f}"
                )
                if result.errors:
                    self.logger.warning(f"エラー: {result.errors}")
            except KeyboardInterrupt:
                self.logger.info("グレースフルシャットダウン中...")
                self._save_state()
                break
            except Exception as e:
                self.logger.error(f"サイクル実行エラー: {e}", exc_info=True)

            next_run = datetime.now() + timedelta(seconds=self.interval)
            self.logger.info(f"次回実行: {next_run.strftime('%Y-%m-%d %H:%M:%S')}")
            time.sleep(self.interval)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="自律ペーパートレードループ")
    parser.add_argument("--symbols", default="BTCUSDT,ETHUSDT", help="カンマ区切りのシンボル")
    parser.add_argument("--interval", default="6h", help="実行間隔 (例: 1h, 6h, 1d)")
    parser.add_argument("--strategy", default="regime_ensemble", help="使用戦略名")
    parser.add_argument("--capital", type=float, default=10000.0, help="初期資金")
    parser.add_argument("--alpaca", action="store_true", help="Alpacaペーパートレードを使用")
    parser.add_argument("--once", action="store_true", help="1サイクルのみ実行して終了")
    parser.add_argument("--risk-limit", type=float, default=80.0, help="リスクスコア上限 (0-100)")
    args = parser.parse_args()

    # インターバルパース
    interval_map = {"m": 60, "h": 3600, "d": 86400}
    interval_str = args.interval.lower().strip()
    unit = interval_str[-1]
    multiplier = interval_map.get(unit, 3600)
    try:
        interval_seconds = int(interval_str[:-1]) * multiplier
    except ValueError:
        interval_seconds = 21600

    loop = PaperTradeLoop(
        symbols=args.symbols.split(","),
        interval_seconds=interval_seconds,
        strategy_name=args.strategy,
        initial_capital=args.capital,
        use_alpaca=args.alpaca,
        risk_score_limit=args.risk_limit,
    )

    if args.once:
        result = loop.run_cycle()
        print(json.dumps(asdict(result), indent=2, default=str))
    else:
        loop.run_forever()


if __name__ == "__main__":
    main()
