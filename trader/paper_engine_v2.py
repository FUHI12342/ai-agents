"""
paper_engine_v2.py — 任意の戦略に対応した汎用バックテストエンジン

使用例:
    from trader.paper_engine_v2 import run_backtest
    result = run_backtest(
        ohlcv=candles,
        strategy_name="macd_rsi",
        params={"macd_fast": 12, "macd_slow": 26},
        initial_cash=10000.0,
        fee_rate=0.001,
        slippage_bps=5,
        symbol="BTC/USDT",
    )
    print(result.total_return_pct, result.sharpe_ratio)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .paper_engine import OHLCV
from .strategies import get_strategy


# ---------------------------------------------------------------------------
# データクラス
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TradeRecord:
    """1 回のトレード記録（イミュータブル）。"""
    time_ms: int
    symbol: str
    side: str          # "BUY" | "SELL"
    price: float
    qty: float
    notional_quote: float
    fee_quote: float
    cash_after: float
    pos_after: float
    reason: str


@dataclass(frozen=True)
class BacktestResult:
    """バックテスト結果（イミュータブル）。"""
    strategy_name: str
    symbol: str
    initial_cash: float
    final_equity: float
    total_return_pct: float
    max_drawdown_pct: float
    sharpe_ratio: float
    num_trades: int
    win_rate: float
    avg_trade_return_pct: float
    equity_curve: Tuple[Tuple[int, float], ...]   # (ts_ms, equity)
    trades: Tuple[TradeRecord, ...]
    params: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "strategy": self.strategy_name,
            "symbol": self.symbol,
            "initial_cash": self.initial_cash,
            "final_equity": self.final_equity,
            "total_return_pct": self.total_return_pct,
            "max_drawdown_pct": self.max_drawdown_pct,
            "sharpe_ratio": self.sharpe_ratio,
            "num_trades": self.num_trades,
            "win_rate": self.win_rate,
            "avg_trade_return_pct": self.avg_trade_return_pct,
            "params": self.params,
        }


# ---------------------------------------------------------------------------
# 内部ヘルパー
# ---------------------------------------------------------------------------

def _slip_factor(slippage_bps: float) -> float:
    return float(slippage_bps) / 10_000.0


def _calc_metrics(
    equity_curve: List[Tuple[int, float]],
    trades: List[TradeRecord],
    initial_cash: float,
) -> Tuple[float, float, float, float, float]:
    """
    (total_return_pct, max_drawdown_pct, sharpe, win_rate, avg_trade_ret_pct) を返す。
    """
    if not equity_curve:
        return 0.0, 0.0, 0.0, 0.0, 0.0

    final_eq = equity_curve[-1][1]
    total_return = (final_eq / initial_cash - 1.0) * 100.0 if initial_cash > 0 else 0.0

    # 最大ドローダウン
    peak = initial_cash
    max_dd = 0.0
    for _, eq in equity_curve:
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0 if peak > 0 else 0.0
        if dd < max_dd:
            max_dd = dd

    # Sharpe（日次リターンの系列から計算、年率換算 252 日）
    equities = [eq for _, eq in equity_curve]
    rets = [
        (equities[i] / equities[i - 1] - 1.0)
        for i in range(1, len(equities))
        if equities[i - 1] > 0
    ]
    if len(rets) >= 2:
        mean_r = sum(rets) / len(rets)
        var_r = sum((r - mean_r) ** 2 for r in rets) / len(rets)
        std_r = math.sqrt(var_r) if var_r > 0 else 0.0
        sharpe = (mean_r / std_r * math.sqrt(252)) if std_r > 0 else 0.0
    else:
        sharpe = 0.0

    # 勝率・平均トレードリターン（ペアリング: BUY→SELL）
    win_count = 0
    trade_rets: List[float] = []
    buy_price: Optional[float] = None
    for t in trades:
        if t.side == "BUY":
            buy_price = t.price
        elif t.side == "SELL" and buy_price is not None and buy_price > 0:
            ret = (t.price / buy_price - 1.0) * 100.0
            trade_rets.append(ret)
            if ret > 0:
                win_count += 1
            buy_price = None

    win_rate = win_count / len(trade_rets) if trade_rets else 0.0
    avg_trade_ret = sum(trade_rets) / len(trade_rets) if trade_rets else 0.0

    return total_return, max_dd, sharpe, win_rate, avg_trade_ret


# ---------------------------------------------------------------------------
# メインエンジン
# ---------------------------------------------------------------------------

def run_backtest(
    ohlcv: Sequence[OHLCV],
    strategy_name: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    initial_cash: float = 10_000.0,
    risk_pct: float = 1.0,
    fee_rate: float = 0.001,
    slippage_bps: float = 5.0,
    symbol: str = "ASSET/QUOTE",
    window_size: Optional[int] = None,
) -> BacktestResult:
    """
    任意の戦略でバックテストを実行する。

    Parameters
    ----------
    ohlcv : Sequence[OHLCV]
        OHLCV ローソク足データ（時系列昇順）
    strategy_name : str
        STRATEGY_REGISTRY に登録された戦略名
    params : dict, optional
        戦略パラメータ。省略時はデフォルト値を使用
    initial_cash : float
        初期キャッシュ（QUOTE 通貨建て）
    risk_pct : float
        1 トレードあたりのリスク割合（0.0–1.0）
    fee_rate : float
        手数料率（0.001 = 0.1%）
    slippage_bps : float
        スリッページ（BPS）
    symbol : str
        銘柄名（ログ用）
    window_size : int, optional
        ローリングウィンドウサイズ。指定すると直近 N 本のみ戦略に渡す。
        None の場合は全データを一括渡し。

    Returns
    -------
    BacktestResult
    """
    if initial_cash <= 0:
        raise ValueError("initial_cash must be > 0")
    if not 0.0 < risk_pct <= 1.0:
        raise ValueError("risk_pct must be in (0, 1]")
    if fee_rate < 0:
        raise ValueError("fee_rate must be >= 0")
    if not ohlcv:
        raise ValueError("ohlcv must not be empty")

    strategy_cls = get_strategy(strategy_name)
    resolved_params = {**strategy_cls.get_default_params(), **(params or {})}
    slip = _slip_factor(slippage_bps)

    # 可変状態（イミュータブルパターン: 変更箇所のみで新オブジェクト生成）
    cash = initial_cash
    pos = 0.0
    prev_state: Optional[Dict[str, Any]] = None
    trades: List[TradeRecord] = []
    equity_curve: List[Tuple[int, float]] = []
    last_ts: Optional[int] = None

    ohlcv_list = list(ohlcv)

    for i, (ts, o, h, l, c, v) in enumerate(ohlcv_list):
        ts = int(ts)
        close = float(c)

        # 重複 ts をスキップ
        if last_ts is not None and ts <= last_ts:
            continue

        # 戦略に渡すウィンドウ決定
        if window_size is not None:
            window_start = max(0, i - window_size + 1)
            candle_window = ohlcv_list[window_start : i + 1]
        else:
            candle_window = ohlcv_list[: i + 1]

        # シグナル取得
        try:
            target, reason, new_state = strategy_cls.calculate_signal(
                candle_window,
                prev_state=prev_state,
                **resolved_params,
            )
        except Exception as e:
            # シグナル計算エラーは無視してホールド継続
            target = -1
            reason = f"signal_error:{e}"
            new_state = prev_state or {}

        prev_state = new_state

        # --- ポジション執行 ---
        if target == 1 and cash > 0.0 and pos == 0.0:
            # BUY
            invest = cash * risk_pct
            exec_price = close * (1.0 + slip)
            if exec_price > 0:
                qty = invest / exec_price
                notional = qty * exec_price
                fee = notional * fee_rate
                cash = cash - notional - fee
                pos = qty
                trades.append(TradeRecord(
                    time_ms=ts,
                    symbol=symbol,
                    side="BUY",
                    price=exec_price,
                    qty=qty,
                    notional_quote=notional,
                    fee_quote=fee,
                    cash_after=cash,
                    pos_after=pos,
                    reason=reason,
                ))

        elif target == 0 and pos > 0.0:
            # SELL (全量)
            exec_price = close * (1.0 - slip)
            qty = pos
            notional = qty * exec_price
            fee = notional * fee_rate
            cash = cash + notional - fee
            pos = 0.0
            trades.append(TradeRecord(
                time_ms=ts,
                symbol=symbol,
                side="SELL",
                price=exec_price,
                qty=qty,
                notional_quote=notional,
                fee_quote=fee,
                cash_after=cash,
                pos_after=pos,
                reason=reason,
            ))

        equity = cash + pos * close
        equity_curve.append((ts, equity))
        last_ts = ts

    # 最終清算（未決済ポジションがあれば終値で決済）
    if pos > 0.0 and ohlcv_list:
        last_close = float(ohlcv_list[-1][4])
        exec_price = last_close * (1.0 - slip)
        notional = pos * exec_price
        fee = notional * fee_rate
        cash = cash + notional - fee
        trades.append(TradeRecord(
            time_ms=int(ohlcv_list[-1][0]),
            symbol=symbol,
            side="SELL",
            price=exec_price,
            qty=pos,
            notional_quote=notional,
            fee_quote=fee,
            cash_after=cash,
            pos_after=0.0,
            reason="backtest_end_liquidation",
        ))
        # 最終エクイティを更新
        if equity_curve:
            equity_curve[-1] = (equity_curve[-1][0], cash)
        pos = 0.0

    total_ret, max_dd, sharpe, win_rate, avg_tr = _calc_metrics(
        equity_curve, trades, initial_cash
    )
    final_equity = equity_curve[-1][1] if equity_curve else initial_cash

    return BacktestResult(
        strategy_name=strategy_name,
        symbol=symbol,
        initial_cash=initial_cash,
        final_equity=final_equity,
        total_return_pct=total_ret,
        max_drawdown_pct=max_dd,
        sharpe_ratio=sharpe,
        num_trades=len(trades),
        win_rate=win_rate,
        avg_trade_return_pct=avg_tr,
        equity_curve=tuple(equity_curve),
        trades=tuple(trades),
        params=resolved_params,
    )


def run_backtest_multi(
    ohlcv: Sequence[OHLCV],
    strategy_configs: List[Dict[str, Any]],
    *,
    initial_cash: float = 10_000.0,
    fee_rate: float = 0.001,
    slippage_bps: float = 5.0,
    symbol: str = "ASSET/QUOTE",
) -> List[BacktestResult]:
    """
    複数の戦略設定を一括バックテスト。

    Parameters
    ----------
    strategy_configs : list of dict
        各要素: {"strategy_name": str, "params": dict, ...}

    Returns
    -------
    list of BacktestResult (strategy_configs と同順)
    """
    results = []
    for cfg in strategy_configs:
        name = cfg["strategy_name"]
        params = cfg.get("params")
        risk = cfg.get("risk_pct", 1.0)
        result = run_backtest(
            ohlcv,
            strategy_name=name,
            params=params,
            initial_cash=initial_cash,
            risk_pct=risk,
            fee_rate=fee_rate,
            slippage_bps=slippage_bps,
            symbol=symbol,
        )
        results.append(result)
    return results
