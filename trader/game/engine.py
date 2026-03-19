"""Investment learning game engine.

取引を楽しいゲームに変える。
- XP（経験値）とレベルシステム（Lv.1〜Lv.20）
- 実績/バッジ（20種類）
- デイリーチャレンジ（毎日3種類）
- 連勝ボーナス
- ログインストリーク

ペーパートレードシステムの上で動作する。
"""
from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

GAME_STATE_PATH = Path("C:/ai-data/trader/game_state.json")

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class Achievement:
    id: str
    name: str
    description: str
    icon: str               # emoji
    xp_reward: int
    unlocked: bool = False
    unlocked_at: Optional[str] = None


@dataclass
class DailyChallenge:
    id: str
    description: str
    target: Any
    current: Any = 0
    completed: bool = False
    xp_reward: int = 50


@dataclass
class PlayerState:
    username: str = "Trader"
    level: int = 1
    xp: int = 0
    xp_to_next_level: int = 100
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    total_pnl: float = 0.0
    best_trade_pnl: float = 0.0
    worst_trade_pnl: float = 0.0
    current_streak: int = 0
    best_streak: int = 0
    title: str = "見習いトレーダー"
    last_login: Optional[str] = None
    login_streak: int = 0
    portfolio_high_watermark: float = 10000.0
    strategies_used: List[str] = field(default_factory=list)
    reports_read: int = 0
    kill_switch_used: bool = False
    drawdown_recovered: bool = False
    achievements: List[Dict[str, Any]] = field(default_factory=list)
    daily_challenges: List[Dict[str, Any]] = field(default_factory=list)
    challenge_date: Optional[str] = None


# ---------------------------------------------------------------------------
# Achievement catalogue (20種類)
# ---------------------------------------------------------------------------

ACHIEVEMENTS_CATALOG: List[Achievement] = [
    Achievement("first_trade",       "初めての一歩",    "最初の取引を実行した",                 "🎯", 50),
    Achievement("first_profit",      "初利益",          "初めて利益を出した",                   "💰", 100),
    Achievement("first_loss",        "授業料",          "初めて損失を経験した（学びの機会！）",  "📚", 30),
    Achievement("streak_3",          "3連勝",           "3回連続で利益を出した",                "🔥", 150),
    Achievement("streak_5",          "5連勝",           "5回連続で利益を出した",                "⚡", 300),
    Achievement("streak_10",         "無敵モード",       "10回連続で利益を出した",               "🏆", 1000),
    Achievement("total_10",          "10取引達成",       "累計10回の取引を実行した",             "📊", 100),
    Achievement("total_50",          "ベテラン",         "累計50回の取引を実行した",             "🎖️", 500),
    Achievement("total_100",         "マスタートレーダー","累計100回の取引を実行した",           "👑", 1000),
    Achievement("profit_1pct",       "1%突破",          "ポートフォリオが1%成長した",           "📈", 100),
    Achievement("profit_5pct",       "5%突破",          "ポートフォリオが5%成長した",           "🚀", 300),
    Achievement("profit_10pct",      "二桁成長",         "ポートフォリオが10%成長した",         "🌟", 500),
    Achievement("survive_drawdown",  "不屈の精神",       "-5%ドローダウンから回復した",          "💪", 200),
    Achievement("use_all_strategies","万能トレーダー",    "全戦略を1回以上試した",               "🧠", 300),
    Achievement("read_report",       "勉強家",           "解説レポートを10回確認した",           "📖", 100),
    Achievement("risk_manager",      "リスク管理マスター","キルスイッチを適切に使用した",        "🛡️", 150),
    Achievement("login_7",           "週間ログイン",     "7日連続でログインした",                "📅", 200),
    Achievement("login_30",          "月間ログイン",     "30日連続でログインした",               "🗓️", 500),
    Achievement("new_high",          "最高値更新",       "ポートフォリオが過去最高を更新した",   "🏔️", 200),
    Achievement("sentiment_trade",   "感情マスター",     "センチメント分析を使って取引した",     "🧐", 150),
]

_ACH_IDS = {a.id: a for a in ACHIEVEMENTS_CATALOG}

# ---------------------------------------------------------------------------
# Level system
# ---------------------------------------------------------------------------

LEVEL_TITLES: Dict[int, str] = {
    1:  "見習いトレーダー",
    3:  "初級トレーダー",
    5:  "中級トレーダー",
    8:  "上級トレーダー",
    10: "プロトレーダー",
    13: "エキスパート",
    15: "マスタートレーダー",
    18: "レジェンド",
    20: "投資の神様",
}

# XP curve: level N requires floor(100 * 1.5^(N-1)) XP
def _xp_for_level(level: int) -> int:
    return int(100 * (1.5 ** (level - 1)))


def _level_title(level: int) -> str:
    title = "見習いトレーダー"
    for lvl in sorted(LEVEL_TITLES.keys()):
        if level >= lvl:
            title = LEVEL_TITLES[lvl]
    return title


# ---------------------------------------------------------------------------
# Daily challenges pool
# ---------------------------------------------------------------------------

CHALLENGE_POOL = [
    ("trade_today",   "今日1回取引する",          1,  50),
    ("trade_3_today", "今日3回取引する",           3,  120),
    ("win_today",     "今日1回利益を出す",          1,  80),
    ("check_report",  "解説レポートを確認する",      1,  60),
    ("streak_start",  "連勝ストリークを1以上にする",  1,  70),
    ("trade_btc",     "BTCUSDTで取引する",          1,  60),
    ("trade_eth",     "ETHUSDTで取引する",          1,  60),
    ("no_loss_today", "今日の損失を0にする",         0,  100),
    ("login_bonus",   "ログインボーナスを受け取る",   1,  30),
    ("read_risk",     "リスク状況を確認する",         1,  40),
]


def _generate_three_challenges(today: str) -> List[Dict[str, Any]]:
    """本日の3つのデイリーチャレンジをランダムに生成（シード=日付）。"""
    rng = random.Random(today)
    chosen = rng.sample(CHALLENGE_POOL, min(3, len(CHALLENGE_POOL)))
    challenges = []
    for cid, desc, target, reward in chosen:
        challenges.append(asdict(DailyChallenge(
            id=cid,
            description=desc,
            target=target,
            current=0,
            completed=False,
            xp_reward=reward,
        )))
    return challenges


# ---------------------------------------------------------------------------
# Game Engine
# ---------------------------------------------------------------------------

class GameEngine:
    """ゲームエンジン本体。"""

    def __init__(self, state_path: Path = GAME_STATE_PATH):
        self.state_path = state_path
        self.player = self._load_state()
        self._check_daily_login()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load_state(self) -> PlayerState:
        if self.state_path.exists():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                # プリミティブフィールドを先に復元
                known = {k: v for k, v in data.items()
                         if k in PlayerState.__dataclass_fields__
                         and k not in ("achievements", "daily_challenges", "strategies_used")}
                player = PlayerState(**known)

                # achievements: catalogとマージ（新実績を追加）
                saved_ach_map: Dict[str, Dict] = {
                    a["id"]: a for a in data.get("achievements", [])
                }
                merged: List[Dict[str, Any]] = []
                for ach in ACHIEVEMENTS_CATALOG:
                    saved = saved_ach_map.get(ach.id)
                    if saved:
                        merged.append(saved)
                    else:
                        merged.append(asdict(ach))
                player.achievements = merged

                # daily_challenges
                player.daily_challenges = data.get("daily_challenges", [])
                player.challenge_date = data.get("challenge_date")

                # strategies_used
                player.strategies_used = data.get("strategies_used", [])

                return player
            except Exception:
                pass

        # 新規プレイヤー
        player = PlayerState()
        player.achievements = [asdict(a) for a in ACHIEVEMENTS_CATALOG]
        return player

    def _save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(
            json.dumps(asdict(self.player), indent=2, default=str),
            encoding="utf-8",
        )

    # ------------------------------------------------------------------
    # Daily login
    # ------------------------------------------------------------------

    def _check_daily_login(self) -> None:
        today = date.today().isoformat()
        last = self.player.last_login

        if last != today:
            if last:
                last_date = date.fromisoformat(last)
                delta = (date.today() - last_date).days
                if delta == 1:
                    self.player.login_streak += 1
                elif delta > 1:
                    self.player.login_streak = 1
            else:
                self.player.login_streak = 1
            self.player.last_login = today
            self._save_state()

        # デイリーチャレンジ生成（日付が変わったら再生成）
        if self.player.challenge_date != today:
            self.player.daily_challenges = _generate_three_challenges(today)
            self.player.challenge_date = today
            self._save_state()

    # ------------------------------------------------------------------
    # XP & Level
    # ------------------------------------------------------------------

    def add_xp(self, amount: int, reason: str = "") -> Dict[str, Any]:
        """XPを加算してレベルアップを確認する。"""
        old_level = self.player.level
        self.player.xp += amount
        newly_unlocked: List[Dict] = []

        while self.player.xp >= self.player.xp_to_next_level and self.player.level < 20:
            self.player.xp -= self.player.xp_to_next_level
            self.player.level += 1
            self.player.xp_to_next_level = _xp_for_level(self.player.level + 1)
            self.player.title = _level_title(self.player.level)

        leveled_up = self.player.level > old_level
        self._save_state()
        return {
            "xp_gained": amount,
            "reason": reason,
            "leveled_up": leveled_up,
            "new_level": self.player.level if leveled_up else None,
            "new_title": self.player.title if leveled_up else None,
            "newly_unlocked": newly_unlocked,
        }

    # ------------------------------------------------------------------
    # Achievement
    # ------------------------------------------------------------------

    def _unlock_achievement(self, ach_id: str) -> Optional[Dict[str, Any]]:
        """実績をアンロック。既にアンロック済みなら None を返す。"""
        for i, ach in enumerate(self.player.achievements):
            if ach["id"] == ach_id and not ach["unlocked"]:
                self.player.achievements[i] = {
                    **ach,
                    "unlocked": True,
                    "unlocked_at": datetime.now().isoformat(),
                }
                return self.player.achievements[i]
        return None

    def _check_achievements(
        self,
        strategy: str = "",
        portfolio_value: float = 0.0,
    ) -> List[Dict[str, Any]]:
        """実績条件をチェックして新たにアンロックされた実績リストを返す。"""
        p = self.player
        unlocked = []

        def _check(cond: bool, ach_id: str) -> None:
            if cond:
                result = self._unlock_achievement(ach_id)
                if result:
                    unlocked.append(result)

        _check(p.total_trades >= 1,   "first_trade")
        _check(p.winning_trades >= 1, "first_profit")
        _check(p.losing_trades >= 1,  "first_loss")
        _check(p.current_streak >= 3, "streak_3")
        _check(p.current_streak >= 5, "streak_5")
        _check(p.current_streak >= 10,"streak_10")
        _check(p.total_trades >= 10,  "total_10")
        _check(p.total_trades >= 50,  "total_50")
        _check(p.total_trades >= 100, "total_100")
        _check(p.login_streak >= 7,   "login_7")
        _check(p.login_streak >= 30,  "login_30")
        _check(p.reports_read >= 10,  "read_report")
        _check(p.kill_switch_used,    "risk_manager")
        _check(p.drawdown_recovered,  "survive_drawdown")

        # ポートフォリオ成長
        if portfolio_value > 0 and p.portfolio_high_watermark > 0:
            growth = (portfolio_value - 10000.0) / 10000.0 * 100
            _check(growth >= 1.0,  "profit_1pct")
            _check(growth >= 5.0,  "profit_5pct")
            _check(growth >= 10.0, "profit_10pct")
            if portfolio_value > p.portfolio_high_watermark:
                self.player.portfolio_high_watermark = portfolio_value
                result = self._unlock_achievement("new_high")
                if result:
                    unlocked.append(result)

        # 戦略チェック
        if strategy and strategy not in p.strategies_used:
            p.strategies_used.append(strategy)
        # センチメント戦略
        if "sentiment" in strategy.lower():
            _check(True, "sentiment_trade")

        # 全戦略使用（11種類のうち5種以上で解除）
        _check(len(p.strategies_used) >= 5, "use_all_strategies")

        return unlocked

    # ------------------------------------------------------------------
    # Daily challenge update
    # ------------------------------------------------------------------

    def _update_daily_challenges(
        self,
        side: str,
        symbol: str,
        pnl: float,
    ) -> List[Dict[str, Any]]:
        """デイリーチャレンジの進捗を更新して完了したチャレンジを返す。"""
        completed = []
        challenges = self.player.daily_challenges

        for i, ch in enumerate(challenges):
            if ch["completed"]:
                continue
            cid = ch["id"]
            updated = dict(ch)

            if cid == "trade_today":
                updated["current"] = int(ch["current"]) + 1
            elif cid == "trade_3_today":
                updated["current"] = int(ch["current"]) + 1
            elif cid == "win_today" and pnl > 0:
                updated["current"] = int(ch["current"]) + 1
            elif cid == "trade_btc" and "BTC" in symbol.upper():
                updated["current"] = int(ch["current"]) + 1
            elif cid == "trade_eth" and "ETH" in symbol.upper():
                updated["current"] = int(ch["current"]) + 1
            elif cid == "streak_start" and self.player.current_streak >= 1:
                updated["current"] = 1
            elif cid == "login_bonus":
                updated["current"] = 1

            # 完了チェック
            if not updated["completed"] and int(updated["current"]) >= int(ch["target"]):
                updated["completed"] = True
                completed.append(updated)

            challenges[i] = updated

        self.player.daily_challenges = challenges
        return completed

    # ------------------------------------------------------------------
    # Public: record_trade
    # ------------------------------------------------------------------

    def record_trade(
        self,
        symbol: str,
        side: str,
        pnl: float,
        strategy: str = "",
        portfolio_value: float = 0.0,
    ) -> Dict[str, Any]:
        """取引を記録してXP/実績を更新する。"""
        events: List[Dict[str, Any]] = []
        p = self.player

        p.total_trades += 1
        p.total_pnl += pnl

        # 勝敗判定
        if pnl > 0:
            p.winning_trades += 1
            p.current_streak += 1
            if p.best_trade_pnl == 0 or pnl > p.best_trade_pnl:
                p.best_trade_pnl = pnl
        elif pnl < 0:
            p.losing_trades += 1
            if p.current_streak > p.best_streak:
                p.best_streak = p.current_streak
            p.current_streak = 0
            if p.worst_trade_pnl == 0 or pnl < p.worst_trade_pnl:
                p.worst_trade_pnl = pnl
        # pnl == 0 はストリーク不変

        # XP計算
        xp = 10  # 取引ベースXP
        if pnl > 0:
            xp += min(int(pnl * 0.5), 100)  # 利益ボーナス（上限100）
        if p.current_streak >= 3:
            xp += 5 * p.current_streak  # 連勝ボーナス

        xp_event = self.add_xp(xp, f"{side} {symbol}")
        events.append(xp_event)

        # 実績チェック
        newly = self._check_achievements(strategy, portfolio_value)
        for ach in newly:
            ach_xp_event = self.add_xp(ach["xp_reward"], f"実績解除: {ach['name']}")
            ach_xp_event["newly_unlocked"] = [ach]
            events.append(ach_xp_event)

        # デイリーチャレンジ更新
        completed_challenges = self._update_daily_challenges(side, symbol, pnl)
        for ch in completed_challenges:
            ch_xp = self.add_xp(ch["xp_reward"], f"チャレンジ完了: {ch['description']}")
            events.append(ch_xp)

        self._save_state()
        return {"trade_recorded": True, "events": events}

    # ------------------------------------------------------------------
    # Public: mark_report_read
    # ------------------------------------------------------------------

    def mark_report_read(self) -> Dict[str, Any]:
        """解説レポートを読んだことを記録する。"""
        self.player.reports_read += 1
        newly = self._check_achievements()
        self._save_state()
        return {"reports_read": self.player.reports_read, "newly_unlocked": newly}

    # ------------------------------------------------------------------
    # Public: mark_kill_switch_used
    # ------------------------------------------------------------------

    def mark_kill_switch_used(self) -> Dict[str, Any]:
        """キルスイッチ使用を記録する。"""
        self.player.kill_switch_used = True
        newly = self._check_achievements()
        self._save_state()
        return {"kill_switch_used": True, "newly_unlocked": newly}

    # ------------------------------------------------------------------
    # Public: generate_daily_challenges
    # ------------------------------------------------------------------

    def generate_daily_challenges(self) -> List[Dict[str, Any]]:
        """本日のデイリーチャレンジを返す。"""
        return self.player.daily_challenges

    # ------------------------------------------------------------------
    # Public: get_leaderboard (personal bests)
    # ------------------------------------------------------------------

    def get_leaderboard(self) -> Dict[str, Any]:
        """個人ベスト記録を返す。"""
        p = self.player
        win_rate = (p.winning_trades / max(p.total_trades, 1)) * 100
        return {
            "username": p.username,
            "level": p.level,
            "title": p.title,
            "total_trades": p.total_trades,
            "win_rate": round(win_rate, 1),
            "best_streak": p.best_streak,
            "best_trade_pnl": round(p.best_trade_pnl, 2),
            "worst_trade_pnl": round(p.worst_trade_pnl, 2),
            "total_pnl": round(p.total_pnl, 2),
            "portfolio_high_watermark": round(p.portfolio_high_watermark, 2),
            "login_streak": p.login_streak,
            "achievements_count": sum(1 for a in p.achievements if a.get("unlocked")),
        }

    # ------------------------------------------------------------------
    # Public: get_status_display
    # ------------------------------------------------------------------

    def get_status_display(self) -> str:
        """RPGスタイルのステータス表示文字列を返す。"""
        p = self.player
        bar_len = 20
        xp_to_next = max(p.xp_to_next_level, 1)
        progress = min(int(p.xp / xp_to_next * bar_len), bar_len)
        bar = "█" * progress + "░" * (bar_len - progress)
        win_rate = (p.winning_trades / max(p.total_trades, 1)) * 100
        unlocked = sum(1 for a in p.achievements if a.get("unlocked"))
        total_ach = len(p.achievements)

        motivational = _motivational_message(win_rate, p.current_streak, p.total_pnl)

        return (
            f"\n╔══════════════════════════════════════╗\n"
            f"║  {p.title} Lv.{p.level}\n"
            f"║  [{bar}] {p.xp}/{xp_to_next} XP\n"
            f"║\n"
            f"║  取引: {p.total_trades}回 (勝率: {win_rate:.0f}%)\n"
            f"║  損益: {p.total_pnl:+.2f} USDT\n"
            f"║  連勝: {p.current_streak} (最高: {p.best_streak})\n"
            f"║  実績: {unlocked}/{total_ach}\n"
            f"║  ログイン: {p.login_streak}日連続\n"
            f"║\n"
            f"║  {motivational}\n"
            f"╚══════════════════════════════════════╝\n"
        )


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _motivational_message(win_rate: float, streak: int, total_pnl: float) -> str:
    """状況に応じた励ましメッセージを返す。"""
    if streak >= 10:
        return "無敵の連勝中！この調子で行け！🔥🔥🔥"
    if streak >= 5:
        return "絶好調！市場を読み切っている！⚡"
    if streak >= 3:
        return "3連勝！勢いに乗っていこう！🚀"
    if win_rate >= 70:
        return "勝率70%超え！プロ級の実力！💎"
    if win_rate >= 55:
        return "安定した勝率！素晴らしい！👍"
    if total_pnl > 0:
        return "累計プラス！順調に成長中！📈"
    if total_pnl < 0:
        return "今は逆境。でも諦めないで！💪"
    return "マーケットを攻略しよう！🎯"
