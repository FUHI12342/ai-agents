"""Game mode API endpoints.

GET /api/trader/game/status        - プレイヤー状態・レベル・XP
GET /api/trader/game/achievements  - 実績一覧（アンロック状況付き）
GET /api/trader/game/challenges    - 本日のデイリーチャレンジ
GET /api/trader/game/leaderboard   - 個人ベスト記録
POST /api/trader/game/report-read  - レポート閲覧を記録
"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/game/dashboard", response_class=HTMLResponse)
async def game_dashboard():
    """ゲームモード ダッシュボードHTMLを返す。"""
    html_path = Path(__file__).parent.parent / "game" / "dashboard_game.html"
    if not html_path.exists():
        raise HTTPException(status_code=404, detail="Game dashboard HTML not found")
    return HTMLResponse(html_path.read_text(encoding="utf-8"))

GAME_STATE_PATH = Path("C:/ai-data/trader/game_state.json")


def _get_engine():
    """GameEngineインスタンスを返す。インポートエラーをHTTP 503に変換する。"""
    try:
        from trader.game.engine import GameEngine
        return GameEngine(state_path=GAME_STATE_PATH)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"ゲームエンジン初期化失敗: {e}")


@router.get("/game/status")
async def get_game_status() -> Dict[str, Any]:
    """プレイヤー状態・レベル・XP・称号を取得する。"""
    engine = _get_engine()
    p = engine.player
    win_rate = (p.winning_trades / max(p.total_trades, 1)) * 100
    bar_len = 20
    xp_to_next = max(p.xp_to_next_level, 1)
    progress = min(int(p.xp / xp_to_next * bar_len), bar_len)

    return {
        "username": p.username,
        "level": p.level,
        "title": p.title,
        "xp": p.xp,
        "xp_to_next_level": p.xp_to_next_level,
        "xp_progress_pct": round(p.xp / xp_to_next * 100, 1),
        "xp_bar": "█" * progress + "░" * (bar_len - progress),
        "total_trades": p.total_trades,
        "winning_trades": p.winning_trades,
        "losing_trades": p.losing_trades,
        "win_rate": round(win_rate, 1),
        "total_pnl": round(p.total_pnl, 2),
        "best_trade_pnl": round(p.best_trade_pnl, 2),
        "worst_trade_pnl": round(p.worst_trade_pnl, 2),
        "current_streak": p.current_streak,
        "best_streak": p.best_streak,
        "login_streak": p.login_streak,
        "last_login": p.last_login,
        "portfolio_high_watermark": round(p.portfolio_high_watermark, 2),
        "achievements_unlocked": sum(1 for a in p.achievements if a.get("unlocked")),
        "achievements_total": len(p.achievements),
        "display": engine.get_status_display(),
    }


@router.get("/game/achievements")
async def get_achievements() -> Dict[str, Any]:
    """全実績とアンロック状況を返す。"""
    engine = _get_engine()
    achievements = engine.player.achievements
    unlocked = [a for a in achievements if a.get("unlocked")]
    locked = [a for a in achievements if not a.get("unlocked")]

    return {
        "total": len(achievements),
        "unlocked_count": len(unlocked),
        "locked_count": len(locked),
        "unlocked": unlocked,
        "locked": locked,
    }


@router.get("/game/challenges")
async def get_daily_challenges() -> Dict[str, Any]:
    """本日のデイリーチャレンジを返す。"""
    engine = _get_engine()
    challenges = engine.generate_daily_challenges()
    completed = [c for c in challenges if c.get("completed")]
    pending = [c for c in challenges if not c.get("completed")]

    return {
        "date": engine.player.challenge_date,
        "challenges": challenges,
        "completed_count": len(completed),
        "pending_count": len(pending),
        "all_done": len(completed) == len(challenges),
    }


@router.get("/game/leaderboard")
async def get_leaderboard() -> Dict[str, Any]:
    """個人ベスト記録（リーダーボード）を返す。"""
    engine = _get_engine()
    return engine.get_leaderboard()


@router.post("/game/report-read")
async def mark_report_read() -> Dict[str, Any]:
    """解説レポート閲覧を記録する。実績解除があれば返す。"""
    engine = _get_engine()
    result = engine.mark_report_read()
    return {
        "success": True,
        "reports_read": result["reports_read"],
        "newly_unlocked": result["newly_unlocked"],
    }


@router.post("/game/kill-switch-used")
async def mark_kill_switch_used() -> Dict[str, Any]:
    """キルスイッチ使用を記録する。"""
    engine = _get_engine()
    result = engine.mark_kill_switch_used()
    return {
        "success": True,
        "newly_unlocked": result["newly_unlocked"],
    }
