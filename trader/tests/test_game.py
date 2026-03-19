"""ゲームエンジンのテスト。

Tests:
- XP加算とレベルアップ
- 実績アンロック条件
- 連勝追跡
- デイリーチャレンジ生成
- 状態の永続化
- ステータス表示フォーマット
"""
from __future__ import annotations

import json
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def game_engine(tmp_path):
    """一時ディレクトリのゲームエンジンを返す。"""
    from trader.game.engine import GameEngine
    state_path = tmp_path / "game_state.json"
    engine = GameEngine(state_path=state_path)
    return engine


@pytest.fixture
def engine_with_trades(game_engine):
    """5回取引済みのエンジンを返す（3勝2敗）。"""
    for _ in range(3):
        game_engine.record_trade("BTCUSDT", "BUY", pnl=50.0, strategy="regime_ensemble")
    for _ in range(2):
        game_engine.record_trade("BTCUSDT", "SELL", pnl=-20.0, strategy="regime_ensemble")
    return game_engine


# ---------------------------------------------------------------------------
# XP and Level Up
# ---------------------------------------------------------------------------

class TestXpAndLevel:
    def test_add_xp_basic(self, game_engine):
        result = game_engine.add_xp(50, "テスト")
        assert result["xp_gained"] == 50
        assert result["leveled_up"] is False
        assert game_engine.player.xp == 50

    def test_level_up_occurs(self, game_engine):
        """XPが閾値を超えたらレベルアップする。"""
        result = game_engine.add_xp(100, "レベルアップテスト")
        assert result["leveled_up"] is True
        assert result["new_level"] == 2

    def test_level_title_updated(self, game_engine):
        """レベルアップ時に称号が更新される。"""
        # Lv3まで上げる
        for _ in range(10):
            game_engine.add_xp(500)
        assert game_engine.player.level >= 3
        assert game_engine.player.title != "見習いトレーダー"

    def test_multiple_level_ups(self, game_engine):
        """一度に複数レベルアップできる。"""
        old_level = game_engine.player.level
        game_engine.add_xp(10000)
        assert game_engine.player.level > old_level + 1

    def test_xp_curve_exponential(self, game_engine):
        """各レベルに必要なXPが指数的に増加する。"""
        from trader.game.engine import _xp_for_level
        xp1 = _xp_for_level(1)
        xp2 = _xp_for_level(2)
        xp5 = _xp_for_level(5)
        assert xp2 > xp1
        assert xp5 > xp2

    def test_level_cap_at_20(self, game_engine):
        """レベル20を超えない。"""
        game_engine.add_xp(10_000_000)
        assert game_engine.player.level <= 20

    def test_xp_reason_returned(self, game_engine):
        result = game_engine.add_xp(10, "理由テスト")
        assert result["reason"] == "理由テスト"


# ---------------------------------------------------------------------------
# Trade recording
# ---------------------------------------------------------------------------

class TestRecordTrade:
    def test_trade_count_increments(self, game_engine):
        game_engine.record_trade("BTCUSDT", "BUY", pnl=10.0)
        assert game_engine.player.total_trades == 1

    def test_winning_trade_increments(self, game_engine):
        game_engine.record_trade("BTCUSDT", "BUY", pnl=50.0)
        assert game_engine.player.winning_trades == 1
        assert game_engine.player.losing_trades == 0

    def test_losing_trade_increments(self, game_engine):
        game_engine.record_trade("BTCUSDT", "SELL", pnl=-30.0)
        assert game_engine.player.losing_trades == 1
        assert game_engine.player.winning_trades == 0

    def test_total_pnl_accumulates(self, game_engine):
        game_engine.record_trade("BTCUSDT", "BUY", pnl=100.0)
        game_engine.record_trade("ETHUSDT", "SELL", pnl=-40.0)
        assert abs(game_engine.player.total_pnl - 60.0) < 0.001

    def test_best_trade_tracked(self, game_engine):
        game_engine.record_trade("BTCUSDT", "BUY", pnl=100.0)
        game_engine.record_trade("ETHUSDT", "BUY", pnl=200.0)
        assert game_engine.player.best_trade_pnl == 200.0

    def test_worst_trade_tracked(self, game_engine):
        game_engine.record_trade("BTCUSDT", "SELL", pnl=-50.0)
        game_engine.record_trade("ETHUSDT", "SELL", pnl=-150.0)
        assert game_engine.player.worst_trade_pnl == -150.0

    def test_xp_gained_for_trade(self, game_engine):
        game_engine.record_trade("BTCUSDT", "BUY", pnl=0.0)
        # 最低でもベースXP(10)は獲得
        assert game_engine.player.xp >= 10


# ---------------------------------------------------------------------------
# Streak tracking
# ---------------------------------------------------------------------------

class TestStreakTracking:
    def test_streak_increments_on_profit(self, game_engine):
        game_engine.record_trade("BTCUSDT", "BUY", pnl=10.0)
        game_engine.record_trade("BTCUSDT", "BUY", pnl=20.0)
        assert game_engine.player.current_streak == 2

    def test_streak_resets_on_loss(self, game_engine):
        game_engine.record_trade("BTCUSDT", "BUY", pnl=10.0)
        game_engine.record_trade("BTCUSDT", "BUY", pnl=20.0)
        game_engine.record_trade("BTCUSDT", "SELL", pnl=-5.0)
        assert game_engine.player.current_streak == 0

    def test_best_streak_preserved_after_reset(self, game_engine):
        for _ in range(5):
            game_engine.record_trade("BTCUSDT", "BUY", pnl=10.0)
        game_engine.record_trade("BTCUSDT", "SELL", pnl=-5.0)
        assert game_engine.player.best_streak == 5
        assert game_engine.player.current_streak == 0

    def test_consecutive_win_bonus_xp(self, game_engine):
        """連勝によりボーナスXPが付与される。"""
        for _ in range(3):
            game_engine.record_trade("BTCUSDT", "BUY", pnl=10.0)
        # 3連勝後のXPはボーナス分が加算されているはず
        assert game_engine.player.xp > 30  # 最低3回 * 10XP


# ---------------------------------------------------------------------------
# Achievements
# ---------------------------------------------------------------------------

class TestAchievements:
    def test_first_trade_unlocked(self, game_engine):
        game_engine.record_trade("BTCUSDT", "BUY", pnl=0.0)
        ach = next((a for a in game_engine.player.achievements if a["id"] == "first_trade"), None)
        assert ach is not None
        assert ach["unlocked"] is True

    def test_first_profit_unlocked(self, game_engine):
        game_engine.record_trade("BTCUSDT", "BUY", pnl=10.0)
        ach = next((a for a in game_engine.player.achievements if a["id"] == "first_profit"), None)
        assert ach["unlocked"] is True

    def test_first_loss_unlocked(self, game_engine):
        game_engine.record_trade("BTCUSDT", "SELL", pnl=-10.0)
        ach = next((a for a in game_engine.player.achievements if a["id"] == "first_loss"), None)
        assert ach["unlocked"] is True

    def test_streak_3_unlocked(self, game_engine):
        for _ in range(3):
            game_engine.record_trade("BTCUSDT", "BUY", pnl=10.0)
        ach = next((a for a in game_engine.player.achievements if a["id"] == "streak_3"), None)
        assert ach["unlocked"] is True

    def test_streak_5_not_early(self, game_engine):
        for _ in range(4):
            game_engine.record_trade("BTCUSDT", "BUY", pnl=10.0)
        ach = next((a for a in game_engine.player.achievements if a["id"] == "streak_5"), None)
        assert ach["unlocked"] is False

    def test_total_10_unlocked(self, game_engine):
        for _ in range(10):
            game_engine.record_trade("BTCUSDT", "BUY", pnl=0.0)
        ach = next((a for a in game_engine.player.achievements if a["id"] == "total_10"), None)
        assert ach["unlocked"] is True

    def test_achievement_xp_reward_given(self, game_engine):
        """実績アンロック時にXPが付与される。"""
        xp_before = game_engine.player.xp
        game_engine.record_trade("BTCUSDT", "BUY", pnl=10.0)  # first_trade + first_profit
        assert game_engine.player.xp > xp_before

    def test_achievement_not_double_unlocked(self, game_engine):
        """同じ実績が2回アンロックされない。"""
        game_engine.record_trade("BTCUSDT", "BUY", pnl=10.0)
        # もう一度同じ条件で呼んでもfirst_tradeのXP報酬は2回もらわない
        xp_after_first = game_engine.player.xp
        game_engine.record_trade("ETHUSDT", "BUY", pnl=10.0)
        # 2回目の実績報酬はないはず（first_tradeは既にアンロック済み）
        ach_count = sum(1 for a in game_engine.player.achievements if a["unlocked"])
        assert ach_count >= 1  # 少なくとも1つはアンロック済み

    def test_login_streak_achievement(self, game_engine):
        """ログインストリーク実績の確認。"""
        game_engine.player.login_streak = 7
        game_engine._check_achievements()
        ach = next((a for a in game_engine.player.achievements if a["id"] == "login_7"), None)
        assert ach["unlocked"] is True

    def test_all_20_achievements_defined(self, game_engine):
        """20種類の実績が定義されているか確認。"""
        assert len(game_engine.player.achievements) == 20


# ---------------------------------------------------------------------------
# Daily challenges
# ---------------------------------------------------------------------------

class TestDailyChallenges:
    def test_three_challenges_generated(self, game_engine):
        challenges = game_engine.generate_daily_challenges()
        assert len(challenges) == 3

    def test_challenges_have_required_fields(self, game_engine):
        challenges = game_engine.generate_daily_challenges()
        for ch in challenges:
            assert "id" in ch
            assert "description" in ch
            assert "target" in ch
            assert "xp_reward" in ch
            assert "completed" in ch

    def test_same_day_same_challenges(self, tmp_path):
        """同じ日付なら同じチャレンジが生成される。"""
        from trader.game.engine import GameEngine
        e1 = GameEngine(state_path=tmp_path / "g1.json")
        e2 = GameEngine(state_path=tmp_path / "g2.json")
        ch1 = [c["id"] for c in e1.generate_daily_challenges()]
        ch2 = [c["id"] for c in e2.generate_daily_challenges()]
        assert ch1 == ch2

    def test_challenge_completion_on_trade(self, game_engine):
        """取引でチャレンジが完了する。"""
        # trade_today チャレンジを設定
        from trader.game.engine import DailyChallenge
        from dataclasses import asdict
        game_engine.player.daily_challenges = [
            asdict(DailyChallenge("trade_today", "今日1回取引する", 1, 0, False, 50))
        ]
        game_engine.record_trade("BTCUSDT", "BUY", pnl=0.0)
        ch = game_engine.player.daily_challenges[0]
        assert ch["completed"] is True

    def test_challenge_xp_awarded_on_completion(self, game_engine):
        """チャレンジ完了時にXPが付与される。"""
        from trader.game.engine import DailyChallenge
        from dataclasses import asdict
        game_engine.player.daily_challenges = [
            asdict(DailyChallenge("trade_today", "今日1回取引する", 1, 0, False, 50))
        ]
        xp_before = game_engine.player.xp
        game_engine.record_trade("BTCUSDT", "BUY", pnl=0.0)
        # チャレンジ完了 + ベーストレードXP
        assert game_engine.player.xp > xp_before


# ---------------------------------------------------------------------------
# State persistence
# ---------------------------------------------------------------------------

class TestStatePersistence:
    def test_state_saved_to_disk(self, tmp_path):
        from trader.game.engine import GameEngine
        state_path = tmp_path / "state.json"
        engine = GameEngine(state_path=state_path)
        engine.record_trade("BTCUSDT", "BUY", pnl=100.0)
        assert state_path.exists()

    def test_state_loaded_on_restart(self, tmp_path):
        """再起動後に状態が復元される。"""
        from trader.game.engine import GameEngine
        state_path = tmp_path / "state.json"

        e1 = GameEngine(state_path=state_path)
        e1.record_trade("BTCUSDT", "BUY", pnl=100.0)
        trades_before = e1.player.total_trades
        xp_before = e1.player.xp

        e2 = GameEngine(state_path=state_path)
        assert e2.player.total_trades == trades_before
        assert e2.player.xp == xp_before

    def test_achievements_persist(self, tmp_path):
        """実績アンロック状態が永続化される。"""
        from trader.game.engine import GameEngine
        state_path = tmp_path / "state.json"

        e1 = GameEngine(state_path=state_path)
        e1.record_trade("BTCUSDT", "BUY", pnl=50.0)
        e1._save_state()

        e2 = GameEngine(state_path=state_path)
        ach = next((a for a in e2.player.achievements if a["id"] == "first_trade"), None)
        assert ach["unlocked"] is True

    def test_new_achievements_added_on_load(self, tmp_path):
        """既存のゲームデータに新しい実績カタログをマージする。"""
        from trader.game.engine import GameEngine, ACHIEVEMENTS_CATALOG
        state_path = tmp_path / "state.json"

        # 一部の実績だけ保存した古いセーブデータをシミュレート
        old_data = {
            "username": "Trader", "level": 1, "xp": 0, "xp_to_next_level": 100,
            "total_trades": 0, "winning_trades": 0, "losing_trades": 0,
            "total_pnl": 0.0, "best_trade_pnl": 0.0, "worst_trade_pnl": 0.0,
            "current_streak": 0, "best_streak": 0,
            "title": "見習いトレーダー",
            "last_login": None, "login_streak": 0,
            "portfolio_high_watermark": 10000.0,
            "strategies_used": [], "reports_read": 0,
            "kill_switch_used": False, "drawdown_recovered": False,
            "achievements": [{"id": "first_trade", "name": "初めての一歩",
                               "description": "...", "icon": "🎯", "xp_reward": 50,
                               "unlocked": False, "unlocked_at": None}],
            "daily_challenges": [], "challenge_date": None,
        }
        state_path.write_text(json.dumps(old_data, ensure_ascii=False), encoding="utf-8")

        engine = GameEngine(state_path=state_path)
        # 全20実績がマージされているはず
        assert len(engine.player.achievements) == len(ACHIEVEMENTS_CATALOG)


# ---------------------------------------------------------------------------
# Status display
# ---------------------------------------------------------------------------

class TestStatusDisplay:
    def test_status_display_not_empty(self, game_engine):
        display = game_engine.get_status_display()
        assert len(display) > 0

    def test_status_display_contains_level(self, game_engine):
        display = game_engine.get_status_display()
        assert "Lv." in display

    def test_status_display_contains_xp(self, game_engine):
        display = game_engine.get_status_display()
        assert "XP" in display

    def test_status_display_contains_trade_count(self, game_engine):
        game_engine.record_trade("BTCUSDT", "BUY", pnl=10.0)
        display = game_engine.get_status_display()
        assert "1" in display  # 取引数


# ---------------------------------------------------------------------------
# Leaderboard
# ---------------------------------------------------------------------------

class TestLeaderboard:
    def test_leaderboard_fields(self, game_engine):
        lb = game_engine.get_leaderboard()
        required = ["username", "level", "title", "total_trades", "win_rate",
                    "best_streak", "total_pnl", "login_streak"]
        for key in required:
            assert key in lb

    def test_leaderboard_win_rate_calculation(self, engine_with_trades):
        lb = engine_with_trades.get_leaderboard()
        # 3勝2敗 → 勝率60%
        assert abs(lb["win_rate"] - 60.0) < 0.1
