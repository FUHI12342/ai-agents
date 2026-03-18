"""Trading results and performance endpoints."""
import csv
import json
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from ..report_explainer import generate_explainer_report
from ..data_loader import load_ohlcv
from pydantic import BaseModel

_REPORTS_DIR = Path(r"C:\ai-data\trader\reports")

router = APIRouter()


# --------------------------------------------------------------------------- #
# Pydantic models
# --------------------------------------------------------------------------- #

class TradeRecord(BaseModel):
    timestamp: str
    symbol: str
    side: str
    price: float
    quantity: float
    pnl: Optional[float] = None
    strategy: str


class PerformanceMetrics(BaseModel):
    period: str
    total_return_pct: float
    max_drawdown_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    win_rate: float
    total_trades: int
    best_trade_pnl: float
    worst_trade_pnl: float


class SignalSummary(BaseModel):
    symbol: str
    preset: str
    return_pct: float
    sharpe_like: float
    num_trades: int
    final_equity: float


class DailyReport(BaseModel):
    date: str
    equity: float
    daily_return_pct: float
    positions_summary: str
    signals: List[Dict[str, Any]]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _days_to_cutoff_ms(days: int) -> int:
    return int((time.time() - days * 24 * 3600) * 1000)


def _read_trades_history(days: int = 30, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
    """live_trades_history.csv から指定期間・銘柄のトレードを返す。"""
    path = _REPORTS_DIR / "live_trades_history.csv"
    if not path.exists():
        return []

    cutoff_ms = _days_to_cutoff_ms(days)
    rows: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                ts = int(row.get("timestamp", 0) or 0)
            except (ValueError, TypeError):
                ts = 0
            if ts < cutoff_ms:
                continue
            if symbol and row.get("symbol", "").replace("/", "") != symbol.replace("/", ""):
                continue
            rows.append(row)

    rows.sort(key=lambda r: int(r.get("timestamp", 0) or 0))
    return rows


def _read_balance_snapshots_in_range(days: int) -> List[Dict[str, Any]]:
    """live_balance_snapshots_history.csv から指定期間のスナップショットを返す。"""
    path = _REPORTS_DIR / "live_balance_snapshots_history.csv"
    if not path.exists():
        return []

    cutoff_ms = _days_to_cutoff_ms(days)
    rows: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                ts = int(row.get("timestamp", 0) or 0)
            except (ValueError, TypeError):
                ts = 0
            if ts >= cutoff_ms:
                rows.append(row)

    rows.sort(key=lambda r: int(r.get("timestamp", 0) or 0))
    return rows


def _calc_pnl_per_trade(trades: List[Dict[str, Any]]) -> List[float]:
    """
    売り注文のコストから手数料を差し引いた PnL リストを返す（近似値）。
    ペアでの正確な計算は困難なため、sell side のみを win/loss 判定に使用。
    """
    pnl_list: List[float] = []
    buy_cost: Optional[float] = None

    for trade in trades:
        side = trade.get("side", "").lower()
        try:
            cost = float(trade.get("cost", 0.0) or 0.0)
            fee = float(trade.get("fee", 0.0) or 0.0)
        except (ValueError, TypeError):
            continue

        if side == "buy":
            buy_cost = cost + fee
        elif side == "sell":
            proceeds = cost - fee
            if buy_cost is not None:
                pnl_list.append(proceeds - buy_cost)
                buy_cost = None
            else:
                # 対応する buy がない場合はスキップ
                pass

    return pnl_list


def _sharpe(returns: List[float]) -> float:
    """年率シャープ比（簡易計算）。"""
    if len(returns) < 2:
        return 0.0
    mean = sum(returns) / len(returns)
    variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    std = math.sqrt(variance) if variance > 0 else 0.0
    if std == 0:
        return 0.0
    # 日次リターンと仮定して年率換算 (√252)
    return (mean / std) * math.sqrt(252)


def _sortino(returns: List[float]) -> float:
    """ソルティノレシオ（簡易計算）。"""
    if len(returns) < 2:
        return 0.0
    mean = sum(returns) / len(returns)
    downside = [r for r in returns if r < 0]
    if not downside:
        return 0.0
    downside_var = sum(r ** 2 for r in downside) / len(downside)
    downside_std = math.sqrt(downside_var)
    if downside_std == 0:
        return 0.0
    return (mean / downside_std) * math.sqrt(252)


def _max_drawdown(equity_curve: List[float]) -> float:
    """最大ドローダウン（%）。"""
    if len(equity_curve) < 2:
        return 0.0
    peak = equity_curve[0]
    max_dd = 0.0
    for eq in equity_curve:
        if eq > peak:
            peak = eq
        if peak > 0:
            dd = (eq - peak) / peak * 100.0
            if dd < max_dd:
                max_dd = dd
    return max_dd  # 負の値


def _period_to_days(period: str) -> int:
    mapping = {"7d": 7, "30d": 30, "90d": 90, "1y": 365, "all": 3650}
    return mapping.get(period, 30)


def _load_latest_snapshot_json() -> Optional[Dict[str, Any]]:
    """reports/snapshots/morning/<preset>/<symbols>/<date>.json から最新を返す。"""
    snapshots_base = _REPORTS_DIR / "snapshots"
    if not snapshots_base.exists():
        return None

    latest_file: Optional[Path] = None
    latest_mtime = 0.0

    for json_file in snapshots_base.rglob("*.json"):
        try:
            mtime = json_file.stat().st_mtime
        except OSError:
            continue
        if mtime > latest_mtime:
            latest_mtime = mtime
            latest_file = json_file

    if latest_file is None:
        return None

    try:
        with open(latest_file, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #

@router.get("/results/trades", response_model=List[TradeRecord])
async def get_trade_history(
    days: int = Query(default=30, ge=1, le=365),
    symbol: Optional[str] = Query(default=None),
) -> List[TradeRecord]:
    """過去 N 日間のトレード履歴を返す。"""
    raw = _read_trades_history(days=days, symbol=symbol)
    records: List[TradeRecord] = []

    for row in raw:
        try:
            ts_ms = int(row.get("timestamp", 0) or 0)
            ts_str = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).isoformat()
            price = float(row.get("price", 0.0) or 0.0)
            quantity = float(row.get("amount", 0.0) or 0.0)
            cost = float(row.get("cost", 0.0) or 0.0)
            fee = float(row.get("fee", 0.0) or 0.0)
            side = row.get("side", "unknown")
            sym = row.get("symbol", "UNKNOWN")
            pnl = (cost - fee) if side == "sell" else None
        except (ValueError, TypeError):
            continue

        records.append(
            TradeRecord(
                timestamp=ts_str,
                symbol=sym,
                side=side,
                price=price,
                quantity=quantity,
                pnl=pnl,
                strategy="ma_cross",  # 現在は MA クロス戦略のみ
            )
        )

    return records


@router.get("/results/performance", response_model=PerformanceMetrics)
async def get_performance(
    period: str = Query(default="30d", pattern=r"^(7d|30d|90d|1y|all)$"),
) -> PerformanceMetrics:
    """指定期間のパフォーマンス指標を返す。"""
    days = _period_to_days(period)

    # トレード履歴から PnL リストを計算
    trades = _read_trades_history(days=days)
    pnl_list = _calc_pnl_per_trade(trades)

    # エクイティカーブから総リターン・最大ドローダウンを計算
    snaps = _read_balance_snapshots_in_range(days)
    equity_curve = []
    for s in snaps:
        try:
            eq = float(s.get("equity_quote", 0.0) or 0.0)
            if eq > 0:
                equity_curve.append(eq)
        except (ValueError, TypeError):
            pass

    total_return_pct = 0.0
    if len(equity_curve) >= 2 and equity_curve[0] > 0:
        total_return_pct = (equity_curve[-1] - equity_curve[0]) / equity_curve[0] * 100.0

    max_dd = _max_drawdown(equity_curve) if equity_curve else 0.0

    # ログリターン列（シャープ用）
    log_returns: List[float] = []
    for i in range(1, len(equity_curve)):
        if equity_curve[i - 1] > 0:
            try:
                log_returns.append(math.log(equity_curve[i] / equity_curve[i - 1]))
            except (ValueError, ZeroDivisionError):
                pass

    sharpe = _sharpe(log_returns)
    sortino = _sortino(log_returns)

    wins = [p for p in pnl_list if p > 0]
    win_rate = (len(wins) / len(pnl_list) * 100.0) if pnl_list else 0.0
    best = max(pnl_list) if pnl_list else 0.0
    worst = min(pnl_list) if pnl_list else 0.0

    return PerformanceMetrics(
        period=period,
        total_return_pct=total_return_pct,
        max_drawdown_pct=max_dd,
        sharpe_ratio=sharpe,
        sortino_ratio=sortino,
        win_rate=win_rate,
        total_trades=len(pnl_list),
        best_trade_pnl=best,
        worst_trade_pnl=worst,
    )


@router.get("/results/daily-report", response_model=DailyReport)
async def get_daily_report(
    date: Optional[str] = Query(default=None, description="YYYY-MM-DD 形式。省略時は当日"),
) -> DailyReport:
    """日次レポートを返す。snapshot JSON から読み込む。"""
    if date is None:
        target_date = datetime.now().strftime("%Y%m%d")
    else:
        # YYYY-MM-DD → YYYYMMDD
        target_date = date.replace("-", "")

    # snapshots/<session>/<preset>/<symbols>/<date>.json を探す
    snapshots_base = _REPORTS_DIR / "snapshots"
    found_file: Optional[Path] = None

    if snapshots_base.exists():
        for json_file in snapshots_base.rglob(f"{target_date}.json"):
            found_file = json_file
            break

    if found_file is None:
        # 最新の JSON にフォールバック
        snapshot_data = _load_latest_snapshot_json()
    else:
        try:
            with open(found_file, "r", encoding="utf-8") as f:
                snapshot_data = json.load(f)
        except (json.JSONDecodeError, OSError):
            snapshot_data = None

    # エクイティ
    snaps_today = _read_balance_snapshots_in_range(days=1)
    equity = 0.0
    daily_return_pct = 0.0
    if snaps_today:
        try:
            equity = float(snaps_today[-1].get("equity_quote", 0.0) or 0.0)
            if len(snaps_today) >= 2:
                start_eq = float(snaps_today[0].get("equity_quote", 0.0) or 0.0)
                if start_eq > 0:
                    daily_return_pct = (equity - start_eq) / start_eq * 100.0
        except (ValueError, TypeError):
            pass

    # シグナル一覧
    signals: List[Dict[str, Any]] = []
    if snapshot_data:
        metrics = snapshot_data.get("metrics", {})
        for sym, m in metrics.items():
            signals.append({
                "symbol": sym,
                "return_pct": m.get("return_pct", 0.0),
                "sharpe_like": m.get("sharpe_like", 0.0),
                "num_trades": m.get("num_trades_est", 0),
                "final_equity": m.get("final_equity", 0.0),
            })

    date_display = f"{target_date[:4]}-{target_date[4:6]}-{target_date[6:]}"

    # ポジション概要
    positions_summary = "ポジションなし"
    if snaps_today:
        try:
            latest = snaps_today[-1]
            btc = float(latest.get("BTC_total", 0.0) or 0.0)
            if btc > 1e-8:
                positions_summary = f"BTC/USDT ロング {btc:.6f} BTC"
        except (ValueError, TypeError):
            pass

    return DailyReport(
        date=date_display,
        equity=equity,
        daily_return_pct=daily_return_pct,
        positions_summary=positions_summary,
        signals=signals,
    )


@router.get("/results/equity-curve")
async def get_equity_curve(
    days: int = Query(default=90, ge=1, le=365),
) -> Dict[str, Any]:
    """エクイティカーブデータを返す（チャート用）。"""
    snaps = _read_balance_snapshots_in_range(days=days)

    curve = []
    for s in snaps:
        try:
            ts_ms = int(s.get("timestamp", 0) or 0)
            eq = float(s.get("equity_quote", 0.0) or 0.0)
            curve.append({"timestamp": ts_ms, "equity": eq})
        except (ValueError, TypeError):
            pass

    # 日次集計（1日1点に圧縮）
    daily: Dict[str, float] = {}
    for point in curve:
        date_key = datetime.fromtimestamp(
            point["timestamp"] / 1000.0, tz=timezone.utc
        ).strftime("%Y-%m-%d")
        daily[date_key] = point["equity"]  # 最後の値で上書き

    daily_curve = [
        {"date": d, "equity": e}
        for d, e in sorted(daily.items())
    ]

    return {
        "period_days": days,
        "data_points": len(daily_curve),
        "curve": daily_curve,
    }


@router.get("/results/explainer-report")
async def get_explainer_report(
    symbol: str = Query(default="BTCUSDT", description="取得する銘柄シンボル（例: BTCUSDT）"),
) -> Dict[str, Any]:
    """初心者向けマーケット説明レポートを返す。

    OHLCVデータを読み込み、テクニカル指標・戦略シグナル・AI予測を
    日本語の自然言語で説明した ExplainerReport を JSON として返す。
    """
    try:
        df = load_ohlcv(symbol)
    except Exception as exc:
        raise HTTPException(
            status_code=404,
            detail=f"銘柄 '{symbol}' のデータを読み込めませんでした: {exc}",
        ) from exc

    # DataFrame を (ts, o, h, l, c, v) タプルのリストに変換
    try:
        ohlcv_tuples = [
            (
                row["timestamp"],
                float(row["open"]),
                float(row["high"]),
                float(row["low"]),
                float(row["close"]),
                float(row["volume"]),
            )
            for _, row in df.iterrows()
        ]
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"OHLCVデータの変換中にエラーが発生しました: {exc}",
        ) from exc

    # 最新のスナップショットから戦略シグナルを簡易推定
    strategy_results: Dict[str, Dict[str, Any]] = {}
    snapshot = _load_latest_snapshot_json()
    if snapshot:
        metrics_map: Dict[str, Any] = snapshot.get("metrics", {})
        sym_metrics = metrics_map.get(symbol, {})
        ret = float(sym_metrics.get("return_pct", 0.0))
        simple_signal = "BUY" if ret > 0.5 else "SELL" if ret < -0.5 else "HOLD"
        simple_conf = min(1.0, abs(ret) / 10.0 + 0.5)
        strategy_results = {
            "ma_cross": {"signal": simple_signal, "confidence": simple_conf},
        }

    try:
        report = generate_explainer_report(
            symbol=symbol,
            ohlcv_data=ohlcv_tuples,
            strategy_results=strategy_results,
            ensemble_result={},
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"レポート生成中にエラーが発生しました: {exc}",
        ) from exc

    return report.to_dict()
