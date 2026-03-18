"""Trading control endpoints - approve, pause, configure."""
import json
import time
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

# trader プロジェクトルート
_TRADER_DIR = Path(r"C:\_dev\repos\ai-agents\trader")
_REPORTS_DIR = Path(r"C:\ai-data\trader\reports")
_SIGNALS_DIR = _REPORTS_DIR / "pending_signals"
_KILL_SWITCH_PATH = _TRADER_DIR.parent / "KILL_SWITCH"
_MODE_FILE = _REPORTS_DIR / "trading_mode.json"

router = APIRouter()

# 有効なトレーディングモード
_VALID_MODES = frozenset({"paper", "testnet", "live", "pause"})


# --------------------------------------------------------------------------- #
# Pydantic models
# --------------------------------------------------------------------------- #

class TradeApproval(BaseModel):
    signal_id: str
    approved: bool
    reason: Optional[str] = None

    @field_validator("signal_id")
    @classmethod
    def signal_id_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("signal_id は空にできません")
        return v.strip()


class TradingModeRequest(BaseModel):
    mode: str

    @field_validator("mode")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        if v not in _VALID_MODES:
            raise ValueError(f"mode は {sorted(_VALID_MODES)} のいずれかである必要があります")
        return v


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _read_pending_signal(signal_id: str) -> Optional[Dict[str, Any]]:
    """pending_signals/<signal_id>.json を読み込む。"""
    _SIGNALS_DIR.mkdir(parents=True, exist_ok=True)
    path = _SIGNALS_DIR / f"{signal_id}.json"
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None


def _write_signal_decision(signal_id: str, approved: bool, reason: Optional[str]) -> None:
    """pending_signals/<signal_id>_decision.json に承認結果を書き込む。"""
    _SIGNALS_DIR.mkdir(parents=True, exist_ok=True)
    path = _SIGNALS_DIR / f"{signal_id}_decision.json"
    payload = {
        "signal_id": signal_id,
        "approved": approved,
        "reason": reason,
        "decided_at": int(time.time() * 1000),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def _read_current_mode() -> str:
    """trading_mode.json からモードを読む。ファイルがなければ 'paper' を返す。"""
    if not _MODE_FILE.exists():
        return "paper"
    try:
        with open(_MODE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("mode", "paper")
    except (json.JSONDecodeError, OSError):
        return "paper"


def _write_current_mode(mode: str) -> None:
    """trading_mode.json にモードを書き込む。"""
    _REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "mode": mode,
        "updated_at": int(time.time() * 1000),
    }
    with open(_MODE_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #

@router.post("/approve")
async def approve_trade(approval: TradeApproval) -> Dict[str, Any]:
    """保留中のトレードシグナルを承認または拒否する（ヒューマン・イン・ザ・ループ）。"""
    signal = _read_pending_signal(approval.signal_id)

    if signal is None:
        # signal ファイルが存在しない場合でも決定を記録する
        # （signal が API 外で生成された場合や再送などを考慮）
        pass

    _write_signal_decision(
        signal_id=approval.signal_id,
        approved=approval.approved,
        reason=approval.reason,
    )

    action = "承認" if approval.approved else "拒否"
    return {
        "signal_id": approval.signal_id,
        "action": action,
        "approved": approval.approved,
        "reason": approval.reason,
        "decided_at": int(time.time() * 1000),
        "signal_details": signal,
    }


@router.post("/mode")
async def set_trading_mode(request: TradingModeRequest) -> Dict[str, Any]:
    """取引モードを変更する（paper / testnet / live / pause）。"""
    prev_mode = _read_current_mode()

    # live モードへの変更は追加確認を要求
    if request.mode == "live" and prev_mode != "live":
        # 安全のため live への直接切り替えは拒否し、
        # 環境変数 TRADER_LIVE_CONFIRM の設定を案内する
        raise HTTPException(
            status_code=400,
            detail=(
                "live モードへの切り替えには環境変数 TRADER_LIVE_CONFIRM="
                "I_UNDERSTAND_LIVE_TRADING_RISK が必要です。"
                "API から直接 live モードに切り替えることはできません。"
            ),
        )

    _write_current_mode(request.mode)

    return {
        "previous_mode": prev_mode,
        "current_mode": request.mode,
        "updated_at": int(time.time() * 1000),
        "message": f"取引モードを {prev_mode} から {request.mode} に変更しました",
    }


@router.post("/kill-switch")
async def activate_kill_switch() -> Dict[str, Any]:
    """緊急停止 — すべての取引を即時停止する。"""
    already_active = _KILL_SWITCH_PATH.exists()

    if not already_active:
        _KILL_SWITCH_PATH.parent.mkdir(parents=True, exist_ok=True)
        _KILL_SWITCH_PATH.write_text(
            f"KILL_SWITCH activated at {int(time.time() * 1000)}\n",
            encoding="utf-8",
        )

    return {
        "kill_switch_active": True,
        "already_was_active": already_active,
        "path": str(_KILL_SWITCH_PATH),
        "activated_at": int(time.time() * 1000),
        "message": (
            "キルスイッチは既に有効でした" if already_active
            else "緊急停止しました。全取引を停止します"
        ),
    }


@router.delete("/kill-switch")
async def deactivate_kill_switch() -> Dict[str, Any]:
    """キルスイッチを解除する（取引再開）。"""
    if not _KILL_SWITCH_PATH.exists():
        return {
            "kill_switch_active": False,
            "message": "キルスイッチはすでに無効です",
        }

    try:
        _KILL_SWITCH_PATH.unlink()
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"キルスイッチファイルの削除に失敗しました: {exc}",
        ) from exc

    return {
        "kill_switch_active": False,
        "deactivated_at": int(time.time() * 1000),
        "message": "キルスイッチを解除しました。取引を再開できます",
    }


@router.get("/mode")
async def get_trading_mode() -> Dict[str, Any]:
    """現在の取引モードを返す。"""
    mode = _read_current_mode()
    kill_switch = _KILL_SWITCH_PATH.exists()
    return {
        "mode": mode,
        "kill_switch_active": kill_switch,
        "effectively_trading": mode not in ("pause",) and not kill_switch,
    }
