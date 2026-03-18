"""Tests for report_explainer module.

Covers:
- RSI indicator explanations (overbought / oversold / neutral)
- MACD explanation (bullish / bearish)
- Bollinger Band position explanation
- Beginner summary generation
- Conservative action suggestions
- Empty report fallback
- Full report generation
- to_text() formatting
- Immutability of frozen dataclasses
"""
from __future__ import annotations

import pytest
from trader.report_explainer import (
    ExplainerReport,
    MarketIndicator,
    StrategySignal,
    _calc_rsi,
    _ema,
    _explain_bb_position,
    _explain_macd,
    _explain_rsi,
    _explain_strategy_signal,
    _explain_trend,
    _generate_action_suggestion,
    _generate_beginner_summary,
    generate_explainer_report,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_ohlcv(n: int = 150, base_price: float = 50_000.0) -> list:
    """Deterministic synthetic OHLCV list of length n."""
    import math
    rows = []
    price = base_price
    for i in range(n):
        price = price * (1 + 0.001 * math.sin(i * 0.2))
        rows.append((i, price, price * 1.002, price * 0.998, price, 1000.0))
    return rows


# ---------------------------------------------------------------------------
# Test 1: RSI overbought
# ---------------------------------------------------------------------------

def test_explain_rsi_overbought():
    ind = _explain_rsi(75.0)
    assert ind.signal == "bearish"
    assert "買われすぎ" in ind.explanation_ja
    assert ind.value == 75.0
    assert ind.name == "RSI(14)"


# ---------------------------------------------------------------------------
# Test 2: RSI oversold
# ---------------------------------------------------------------------------

def test_explain_rsi_oversold():
    ind = _explain_rsi(25.0)
    assert ind.signal == "bullish"
    assert "売られすぎ" in ind.explanation_ja
    assert ind.value == 25.0


# ---------------------------------------------------------------------------
# Test 3: RSI neutral above 50
# ---------------------------------------------------------------------------

def test_explain_rsi_neutral_above_50():
    ind = _explain_rsi(55.0)
    assert ind.signal == "bullish"
    assert "中立圏" in ind.explanation_ja


# ---------------------------------------------------------------------------
# Test 4: RSI neutral below 50
# ---------------------------------------------------------------------------

def test_explain_rsi_neutral_below_50():
    ind = _explain_rsi(45.0)
    assert ind.signal == "bearish"
    assert "中立圏" in ind.explanation_ja


# ---------------------------------------------------------------------------
# Test 5: MACD bullish (macd > signal)
# ---------------------------------------------------------------------------

def test_explain_macd_bullish():
    ind = _explain_macd(100.0, 80.0)
    assert ind.signal == "bullish"
    assert "ゴールデンクロス" in ind.explanation_ja
    assert ind.value == pytest.approx(20.0)


# ---------------------------------------------------------------------------
# Test 6: MACD bearish (macd < signal)
# ---------------------------------------------------------------------------

def test_explain_macd_bearish():
    ind = _explain_macd(80.0, 100.0)
    assert ind.signal == "bearish"
    assert "デッドクロス" in ind.explanation_ja
    assert ind.value == pytest.approx(-20.0)


# ---------------------------------------------------------------------------
# Test 7: BB position upper zone (overbought)
# ---------------------------------------------------------------------------

def test_explain_bb_position_upper():
    # price near upper band: position = (upper - 5 - lower) / (upper - lower) ≈ 0.9
    lower, upper = 45_000.0, 55_000.0
    price = lower + 0.9 * (upper - lower)  # position = 0.9
    ind = _explain_bb_position(price, upper, lower, (upper + lower) / 2)
    assert ind.signal == "bearish"
    assert "上部" in ind.explanation_ja


# ---------------------------------------------------------------------------
# Test 8: BB position lower zone (oversold)
# ---------------------------------------------------------------------------

def test_explain_bb_position_lower():
    lower, upper = 45_000.0, 55_000.0
    price = lower + 0.1 * (upper - lower)  # position = 0.1
    ind = _explain_bb_position(price, upper, lower, (upper + lower) / 2)
    assert ind.signal == "bullish"
    assert "下部" in ind.explanation_ja


# ---------------------------------------------------------------------------
# Test 9: BB position neutral (mid zone)
# ---------------------------------------------------------------------------

def test_explain_bb_position_neutral():
    lower, upper = 45_000.0, 55_000.0
    price = (upper + lower) / 2  # position = 0.5
    ind = _explain_bb_position(price, upper, lower, price)
    assert ind.signal == "neutral"
    assert "中央" in ind.explanation_ja


# ---------------------------------------------------------------------------
# Test 10: Beginner summary – large gain with RSI overbought
# ---------------------------------------------------------------------------

def test_generate_beginner_summary_large_gain_overbought():
    summary = _generate_beginner_summary(
        change_pct=3.0, rsi=72.0, buy_count=3, sell_count=1, total=5
    )
    assert "大きく上昇" in summary
    assert "買われすぎ" in summary
    assert "買い" in summary


# ---------------------------------------------------------------------------
# Test 11: Beginner summary – large loss with RSI oversold
# ---------------------------------------------------------------------------

def test_generate_beginner_summary_large_loss_oversold():
    summary = _generate_beginner_summary(
        change_pct=-3.0, rsi=22.0, buy_count=1, sell_count=3, total=5
    )
    assert "大きく下落" in summary
    assert "売られすぎ" in summary
    assert "売り" in summary


# ---------------------------------------------------------------------------
# Test 12: Action suggestion – RSI overbought (conservative: no new buy)
# ---------------------------------------------------------------------------

def test_action_suggestion_rsi_overbought():
    action = _generate_action_suggestion(rsi=78.0, buy_count=4, sell_count=0, total=5, change_pct=2.0)
    # RSI > 75 takes priority; must NOT recommend buying
    assert "新規の買いは控え" in action
    assert "焦らず" in action


# ---------------------------------------------------------------------------
# Test 13: Action suggestion – RSI oversold (conservative: small amounts only)
# ---------------------------------------------------------------------------

def test_action_suggestion_rsi_oversold():
    action = _generate_action_suggestion(rsi=22.0, buy_count=0, sell_count=4, total=5, change_pct=-3.0)
    assert "少額" in action
    assert "段階的" in action


# ---------------------------------------------------------------------------
# Test 14: Action suggestion – neutral / no signal
# ---------------------------------------------------------------------------

def test_action_suggestion_neutral():
    action = _generate_action_suggestion(rsi=50.0, buy_count=2, sell_count=2, total=5, change_pct=0.0)
    assert "様子見" in action


# ---------------------------------------------------------------------------
# Test 15: Action suggestion – strong sell consensus
# ---------------------------------------------------------------------------

def test_action_suggestion_strong_sell():
    action = _generate_action_suggestion(rsi=50.0, buy_count=0, sell_count=5, total=5, change_pct=-1.0)
    assert "売却" in action or "売り" in action
    assert "新規の買いは控え" in action


# ---------------------------------------------------------------------------
# Test 16: Empty report when data is insufficient
# ---------------------------------------------------------------------------

def test_empty_report_when_insufficient_data():
    report = generate_explainer_report(
        symbol="BTCUSDT",
        ohlcv_data=[],  # 空データ
        strategy_results={},
        ensemble_result={},
    )
    assert report.symbol == "BTCUSDT"
    assert report.current_price == 0.0
    assert report.indicators == []
    assert report.strategy_signals == []
    assert "データ不足" in report.ensemble_summary
    assert "データが蓄積" in report.action_suggestion_ja


def test_empty_report_when_too_few_rows():
    ohlcv = _make_ohlcv(50)  # < 100 rows → empty report
    report = generate_explainer_report(
        symbol="ETHUSDT",
        ohlcv_data=ohlcv,
        strategy_results={},
        ensemble_result={},
    )
    assert report.current_price == 0.0
    assert "データが蓄積" in report.action_suggestion_ja


# ---------------------------------------------------------------------------
# Test 17: Full report generation with sufficient data
# ---------------------------------------------------------------------------

def test_full_report_generation():
    ohlcv = _make_ohlcv(150)
    strategy_results = {
        "ma_cross": {"signal": "BUY", "confidence": 0.8},
        "macd_rsi": {"signal": "BUY", "confidence": 0.7},
        "bb_rsi_adx": {"signal": "HOLD", "confidence": 0.5},
        "atr_breakout": {"signal": "SELL", "confidence": 0.6},
    }
    report = generate_explainer_report(
        symbol="BTCUSDT",
        ohlcv_data=ohlcv,
        strategy_results=strategy_results,
        ensemble_result={},
        lightgbm_prediction={"probability": 0.65},
        risk_info={"max_drawdown_pct": -5.0, "daily_loss_remaining": 50_000},
    )

    assert report.symbol == "BTCUSDT"
    assert report.current_price > 0
    assert len(report.indicators) == 4  # RSI, MACD, BB, Trend
    assert len(report.strategy_signals) == 4
    assert "BUY" in report.ensemble_summary or "SELL" in report.ensemble_summary
    assert "LightGBM" in report.ai_prediction
    assert "%" in report.ai_prediction
    assert "5.0" in report.risk_status
    assert report.beginner_summary_ja != ""
    assert report.action_suggestion_ja != ""


# ---------------------------------------------------------------------------
# Test 18: to_text() formatting includes key sections
# ---------------------------------------------------------------------------

def test_to_text_contains_all_sections():
    ohlcv = _make_ohlcv(150)
    strategy_results = {
        "ma_cross": {"signal": "HOLD", "confidence": 0.5},
    }
    report = generate_explainer_report(
        symbol="BTCUSDT",
        ohlcv_data=ohlcv,
        strategy_results=strategy_results,
        ensemble_result={},
    )
    text = report.to_text()

    assert "マーケットレポート" in text
    assert "テクニカル指標" in text
    assert "AI戦略の判断" in text
    assert "アンサンブル投票結果" in text
    assert "AI予測" in text
    assert "リスク状況" in text
    assert "初心者向けまとめ" in text
    assert "今日のアクション" in text
    assert "BTCUSDT" in text


# ---------------------------------------------------------------------------
# Test 19: to_text() on empty report is safe
# ---------------------------------------------------------------------------

def test_to_text_empty_report_no_crash():
    report = generate_explainer_report(
        symbol="BTCUSDT",
        ohlcv_data=[],
        strategy_results={},
        ensemble_result={},
    )
    text = report.to_text()
    assert isinstance(text, str)
    assert len(text) > 0
    assert "BTCUSDT" in text


# ---------------------------------------------------------------------------
# Test 20: Immutability – frozen dataclasses cannot be mutated
# ---------------------------------------------------------------------------

def test_market_indicator_is_frozen():
    ind = MarketIndicator(name="RSI(14)", value=55.0, signal="bullish", explanation_ja="テスト")
    with pytest.raises((AttributeError, TypeError)):
        ind.value = 60.0  # type: ignore[misc]


def test_strategy_signal_is_frozen():
    sig = StrategySignal(strategy_name="ma_cross", signal="BUY", confidence=0.8, explanation_ja="テスト")
    with pytest.raises((AttributeError, TypeError)):
        sig.signal = "SELL"  # type: ignore[misc]


def test_explainer_report_is_frozen():
    ohlcv = _make_ohlcv(150)
    report = generate_explainer_report(
        symbol="BTCUSDT",
        ohlcv_data=ohlcv,
        strategy_results={},
        ensemble_result={},
    )
    with pytest.raises((AttributeError, TypeError)):
        report.symbol = "ETHUSDT"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Test 21: Strategy signal explanations for all known strategies
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name,signal,expected_fragment", [
    ("ma_cross", "BUY", "ゴールデンクロス"),
    ("ma_cross", "SELL", "デッドクロス"),
    ("ma_cross", "HOLD", "継続中"),
    ("macd_rsi", "BUY", "MACD"),
    ("bb_rsi_adx", "BUY", "ボリンジャーバンド"),
    ("atr_breakout", "BUY", "ATR"),
    ("ensemble", "HOLD", "様子見"),
    ("unknown_strategy", "BUY", "買いシグナル"),
])
def test_explain_strategy_signal(name, signal, expected_fragment):
    explanation = _explain_strategy_signal(name, signal, 0.7)
    assert expected_fragment in explanation


# ---------------------------------------------------------------------------
# Test 22: to_dict() returns serialisable dict
# ---------------------------------------------------------------------------

def test_to_dict_is_json_serialisable():
    import json as json_mod
    ohlcv = _make_ohlcv(150)
    report = generate_explainer_report(
        symbol="BTCUSDT",
        ohlcv_data=ohlcv,
        strategy_results={"ma_cross": {"signal": "BUY", "confidence": 0.75}},
        ensemble_result={},
    )
    d = report.to_dict()
    serialised = json_mod.dumps(d)  # must not raise
    assert '"symbol"' in serialised
    assert "BTCUSDT" in serialised


# ---------------------------------------------------------------------------
# Test 23: LightGBM prediction absent → graceful fallback message
# ---------------------------------------------------------------------------

def test_no_lightgbm_prediction_fallback():
    ohlcv = _make_ohlcv(150)
    report = generate_explainer_report(
        symbol="BTCUSDT",
        ohlcv_data=ohlcv,
        strategy_results={},
        ensemble_result={},
        lightgbm_prediction=None,
    )
    assert "データ不足" in report.ai_prediction


# ---------------------------------------------------------------------------
# Test 24: LightGBM high probability → bullish message
# ---------------------------------------------------------------------------

def test_lightgbm_high_probability_bullish():
    ohlcv = _make_ohlcv(150)
    report = generate_explainer_report(
        symbol="BTCUSDT",
        ohlcv_data=ohlcv,
        strategy_results={},
        ensemble_result={},
        lightgbm_prediction={"probability": 0.75},
    )
    assert "上がる可能性が高い" in report.ai_prediction


# ---------------------------------------------------------------------------
# Test 25: Risk info with large drawdown shows warning
# ---------------------------------------------------------------------------

def test_risk_info_large_drawdown_warning():
    ohlcv = _make_ohlcv(150)
    report = generate_explainer_report(
        symbol="BTCUSDT",
        ohlcv_data=ohlcv,
        strategy_results={},
        ensemble_result={},
        risk_info={"max_drawdown_pct": -25.0, "daily_loss_remaining": 10_000},
    )
    assert "大きな含み損" in report.risk_status
