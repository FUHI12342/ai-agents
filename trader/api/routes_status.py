"""Portfolio status and position endpoints."""
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

# ai-data/trader 配下のレポートディレクトリ
_REPORTS_DIR = Path(r"C:\ai-data\trader\reports")

router = APIRouter()


# --------------------------------------------------------------------------- #
# Pydantic models
# --------------------------------------------------------------------------- #

class PositionInfo(BaseModel):
    symbol: str
    side: str  # "long" or "flat"
    quantity: float
    entry_price: float
    current_price: float
    unrealized_pnl: float
    unrealized_pnl_pct: float


class PortfolioStatus(BaseModel):
    total_equity: float
    cash: float
    positions: List[PositionInfo]
    daily_pnl: float
    daily_pnl_pct: float
    updated_at: str


class GoNoGoStatus(BaseModel):
    can_trade: bool
    reasons: List[str]
    risk_utilization_pct: float
    daily_loss_remaining: float
    kill_switch_active: bool


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _read_balance_snapshots() -> List[Dict[str, Any]]:
    """live_balance_snapshots_history.csv を読み込む。"""
    path = _REPORTS_DIR / "live_balance_snapshots_history.csv"
    if not path.exists():
        return []
    rows: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows


def _latest_snapshot() -> Optional[Dict[str, Any]]:
    """最新のバランススナップショット行を返す。存在しない場合は None。"""
    rows = _read_balance_snapshots()
    if not rows:
        return None
    # timestamp (ms) で降順ソート
    try:
        rows.sort(key=lambda r: int(r.get("timestamp", 0)), reverse=True)
    except (ValueError, TypeError):
        pass
    return rows[0]


def _read_orders_history() -> List[Dict[str, Any]]:
    """live_orders_history.csv を読み込む。"""
    path = _REPORTS_DIR / "live_orders_history.csv"
    if not path.exists():
        return []
    rows: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows


def _is_kill_switch_active() -> bool:
    """KILL_SWITCH ファイルが存在するか確認する。"""
    # trader プロジェクトルートの親に KILL_SWITCH が置かれる設計
    candidates = [
        Path(r"C:\_dev\repos\ai-agents\KILL_SWITCH"),
        Path(r"C:\_dev\repos\ai-agents\trader").parent / "KILL_SWITCH",
    ]
    return any(p.exists() for p in candidates)


def _read_go_nogo_latest() -> Dict[str, Any]:
    """reports/go_nogo_latest.txt をパースして dict で返す。"""
    path = _REPORTS_DIR / "go_nogo_latest.txt"
    result: Dict[str, Any] = {
        "ready": False,
        "checks": {},
        "summary": "",
    }
    if not path.exists():
        return result

    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    for line in content.splitlines():
        line = line.strip()
        if line.startswith("Summary:"):
            result["summary"] = line.replace("Summary:", "").strip()
        elif ":" in line and not line.startswith("-") and not line.startswith("Go"):
            # "  order_management: PASS" 形式
            parts = line.split(":", 1)
            if len(parts) == 2:
                key = parts[0].strip()
                val = parts[1].strip().upper()
                if val in ("PASS", "FAIL"):
                    result["checks"][key] = (val == "PASS")

    summary = result["summary"]
    if "True" in summary:
        result["ready"] = True

    return result


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #

@router.get("/status", response_model=PortfolioStatus)
async def get_portfolio_status() -> PortfolioStatus:
    """現在のポートフォリオ状況（ポジション・資産・PnL）を返す。"""
    snap = _latest_snapshot()

    if snap is None:
        # データがない場合はゼロ値で返す
        return PortfolioStatus(
            total_equity=0.0,
            cash=0.0,
            positions=[],
            daily_pnl=0.0,
            daily_pnl_pct=0.0,
            updated_at=datetime.now(timezone.utc).isoformat(),
        )

    try:
        usdt_total = float(snap.get("USDT_total", 0.0) or 0.0)
        btc_total = float(snap.get("BTC_total", 0.0) or 0.0)
        equity_quote = float(snap.get("equity_quote", usdt_total) or usdt_total)
        ts_ms = int(snap.get("timestamp", int(time.time() * 1000)))
        updated_at = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).isoformat()
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=500, detail=f"スナップショットのパースに失敗: {exc}") from exc

    # 日次 PnL: 今日の最初のスナップショットとの差
    all_snaps = _read_balance_snapshots()
    today_start_ms = int(time.time() // (24 * 3600) * (24 * 3600) * 1000)
    today_snaps = [
        s for s in all_snaps
        if int(s.get("timestamp", 0) or 0) >= today_start_ms
    ]
    today_snaps.sort(key=lambda r: int(r.get("timestamp", 0) or 0))

    daily_pnl = 0.0
    daily_pnl_pct = 0.0
    if len(today_snaps) >= 2:
        try:
            start_eq = float(today_snaps[0].get("equity_quote", 0.0) or 0.0)
            end_eq = float(today_snaps[-1].get("equity_quote", 0.0) or 0.0)
            daily_pnl = end_eq - start_eq
            if start_eq > 0:
                daily_pnl_pct = (daily_pnl / start_eq) * 100.0
        except (ValueError, TypeError):
            pass

    # BTC ポジション（保有していれば long）
    positions: List[PositionInfo] = []
    if btc_total > 1e-8:
        # 直近の買い注文から entry_price を推定
        orders = _read_orders_history()
        buy_orders = [
            o for o in orders
            if o.get("side", "").lower() == "buy"
            and o.get("status", "").lower() in ("closed", "filled")
        ]
        if buy_orders:
            buy_orders.sort(key=lambda o: int(o.get("timestamp", 0) or 0), reverse=True)
            try:
                entry_price = float(buy_orders[0].get("avg_price") or buy_orders[0].get("price") or 0.0)
            except (ValueError, TypeError):
                entry_price = 0.0
        else:
            entry_price = 0.0

        # 現在価格は equity_quote / btc_total から逆算（近似）
        current_price = (equity_quote / btc_total) if btc_total > 0 else 0.0

        unrealized_pnl = (current_price - entry_price) * btc_total if entry_price > 0 else 0.0
        unrealized_pnl_pct = (
            ((current_price - entry_price) / entry_price) * 100.0
            if entry_price > 0
            else 0.0
        )

        positions.append(
            PositionInfo(
                symbol="BTC/USDT",
                side="long",
                quantity=btc_total,
                entry_price=entry_price,
                current_price=current_price,
                unrealized_pnl=unrealized_pnl,
                unrealized_pnl_pct=unrealized_pnl_pct,
            )
        )

    return PortfolioStatus(
        total_equity=equity_quote,
        cash=usdt_total,
        positions=positions,
        daily_pnl=daily_pnl,
        daily_pnl_pct=daily_pnl_pct,
        updated_at=updated_at,
    )


@router.get("/go-nogo", response_model=GoNoGoStatus)
async def get_go_nogo() -> GoNoGoStatus:
    """取引可否状態（Go/No-Go チェック結果）を返す。"""
    go_nogo = _read_go_nogo_latest()
    kill_switch = _is_kill_switch_active()

    can_trade = go_nogo.get("ready", False) and not kill_switch

    # 理由メッセージ収集
    reasons: List[str] = []
    if kill_switch:
        reasons.append("キルスイッチが有効です")
    checks = go_nogo.get("checks", {})
    for check_name, passed in checks.items():
        if not passed:
            reasons.append(f"{check_name}: FAIL")

    summary = go_nogo.get("summary", "")
    if not reasons and not can_trade:
        reasons.append(summary or "詳細情報なし")

    # 日次損失残高を balance snapshot から計算
    all_snaps = _read_balance_snapshots()
    today_start_ms = int(time.time() // (24 * 3600) * (24 * 3600) * 1000)
    today_snaps = [
        s for s in all_snaps
        if int(s.get("timestamp", 0) or 0) >= today_start_ms
    ]
    today_snaps.sort(key=lambda r: int(r.get("timestamp", 0) or 0))

    daily_pnl = 0.0
    if len(today_snaps) >= 2:
        try:
            start_eq = float(today_snaps[0].get("equity_quote", 0.0) or 0.0)
            end_eq = float(today_snaps[-1].get("equity_quote", 0.0) or 0.0)
            daily_pnl = end_eq - start_eq
        except (ValueError, TypeError):
            pass

    # max_daily_loss はデフォルト値（config から読み込めない場合）
    max_daily_loss = 100.0  # USDT
    daily_loss_remaining = max(0.0, max_daily_loss + daily_pnl)
    risk_utilization_pct = max(0.0, (-daily_pnl / max_daily_loss) * 100.0) if daily_pnl < 0 else 0.0

    return GoNoGoStatus(
        can_trade=can_trade,
        reasons=reasons if reasons else ["全チェック通過"],
        risk_utilization_pct=risk_utilization_pct,
        daily_loss_remaining=daily_loss_remaining,
        kill_switch_active=kill_switch,
    )


@router.get("/positions")
async def get_positions() -> Dict[str, Any]:
    """詳細なポジション情報を返す。"""
    status = await get_portfolio_status()
    return {
        "positions": [p.model_dump() for p in status.positions],
        "count": len(status.positions),
        "updated_at": status.updated_at,
    }
