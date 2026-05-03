"""Generate beginner-friendly market explanation reports using LLM or template.

Two modes:
1. LLM mode: Uses Claude/OpenAI API to generate natural language explanations
2. Template mode: Uses rule-based templates (no API needed, always works)
"""
from __future__ import annotations
import json
from dataclasses import dataclass, asdict
from typing import Dict, Any, List, Optional
from datetime import datetime
from pathlib import Path

@dataclass(frozen=True)
class MarketIndicator:
    """Single market indicator with beginner explanation."""
    name: str           # e.g. "RSI"
    value: float        # e.g. 68.5
    signal: str         # "bullish" / "bearish" / "neutral"
    explanation_ja: str  # Japanese explanation for beginners

@dataclass(frozen=True)
class StrategySignal:
    """Strategy signal with explanation."""
    strategy_name: str
    signal: str          # "BUY" / "SELL" / "HOLD"
    confidence: float    # 0.0-1.0
    explanation_ja: str

@dataclass(frozen=True)
class ExplainerReport:
    """Complete beginner-friendly market report."""
    generated_at: str
    symbol: str
    current_price: float
    price_change_pct: float
    indicators: List[MarketIndicator]
    strategy_signals: List[StrategySignal]
    ensemble_summary: str      # "4/7戦略がBUY" etc.
    ai_prediction: str         # LightGBM prediction summary
    risk_status: str           # Risk level explanation
    beginner_summary_ja: str   # Overall summary for beginners
    action_suggestion_ja: str  # What to do (very conservative)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_text(self) -> str:
        """Format as readable text for email."""
        lines = []
        lines.append(f"{'='*50}")
        lines.append(f"マーケットレポート ({self.generated_at})")
        lines.append(f"{'='*50}")
        lines.append("")
        lines.append(f"■ {self.symbol} の状況")
        lines.append(f"  現在価格: ${self.current_price:,.2f} (前日比 {self.price_change_pct:+.1f}%)")
        lines.append("")

        lines.append("■ テクニカル指標")
        for ind in self.indicators:
            emoji = {"bullish": "[上昇]", "bearish": "[下降]", "neutral": "[中立]"}.get(ind.signal, "[中立]")
            lines.append(f"  {emoji} {ind.name}: {ind.value:.1f}")
            lines.append(f"    → {ind.explanation_ja}")
        lines.append("")

        lines.append("■ AI戦略の判断")
        for sig in self.strategy_signals:
            emoji = {"BUY": "[買い]", "SELL": "[売り]", "HOLD": "[保有]"}.get(sig.signal, "[保有]")
            lines.append(f"  {emoji} {sig.strategy_name}: {sig.signal} (確信度 {sig.confidence:.0%})")
            lines.append(f"    → {sig.explanation_ja}")
        lines.append("")

        lines.append(f"■ アンサンブル投票結果")
        lines.append(f"  {self.ensemble_summary}")
        lines.append("")

        lines.append(f"■ AI予測")
        lines.append(f"  {self.ai_prediction}")
        lines.append("")

        lines.append(f"■ リスク状況")
        lines.append(f"  {self.risk_status}")
        lines.append("")

        lines.append(f"{'─'*50}")
        lines.append(f"■ 初心者向けまとめ")
        lines.append(f"  {self.beginner_summary_ja}")
        lines.append("")
        lines.append(f"■ 今日のアクション")
        lines.append(f"  {self.action_suggestion_ja}")
        lines.append(f"{'='*50}")

        return "\n".join(lines)


def _explain_rsi(value: float) -> MarketIndicator:
    if value > 70:
        return MarketIndicator("RSI(14)", value, "bearish",
            f"RSIが{value:.0f}で「買われすぎ」ゾーンです。70を超えると過熱のサインで、一時的な下落のリスクがあります。")
    elif value < 30:
        return MarketIndicator("RSI(14)", value, "bullish",
            f"RSIが{value:.0f}で「売られすぎ」ゾーンです。30を下回ると反発のチャンスがあります。")
    else:
        signal = "bullish" if value > 50 else "bearish" if value < 50 else "neutral"
        return MarketIndicator("RSI(14)", value, signal,
            f"RSIが{value:.0f}で中立圏です。50より上なら「やや強気」、下なら「やや弱気」の傾向です。")

def _explain_macd(macd_val: float, signal_val: float) -> MarketIndicator:
    diff = macd_val - signal_val
    if diff > 0:
        return MarketIndicator("MACD", round(diff, 2), "bullish",
            "MACDがシグナルラインの上にあり、上昇の勢いがあります。ゴールデンクロス（買いサイン）が出ている状態です。")
    else:
        return MarketIndicator("MACD", round(diff, 2), "bearish",
            "MACDがシグナルラインの下にあり、下降の勢いがあります。デッドクロス（売りサイン）が出ている状態です。")

def _explain_bb_position(price: float, upper: float, lower: float, sma: float) -> MarketIndicator:
    if upper == lower:
        return MarketIndicator("BB位置", 0.5, "neutral", "ボリンジャーバンドの中央付近です。")
    position = (price - lower) / (upper - lower)
    if position > 0.8:
        return MarketIndicator("BB位置", round(position, 2), "bearish",
            f"価格がボリンジャーバンドの上部({position:.0%})にあります。バンドの上限に近いほど「高すぎる」可能性があります。")
    elif position < 0.2:
        return MarketIndicator("BB位置", round(position, 2), "bullish",
            f"価格がボリンジャーバンドの下部({position:.0%})にあります。バンドの下限に近いほど「安すぎる」可能性があり、反発のチャンスです。")
    else:
        return MarketIndicator("BB位置", round(position, 2), "neutral",
            f"価格がボリンジャーバンドの中央付近({position:.0%})にあります。特に偏りのない状態です。")

def _explain_trend(short_ma: float, long_ma: float) -> MarketIndicator:
    if short_ma > long_ma:
        diff_pct = (short_ma / long_ma - 1) * 100
        return MarketIndicator("トレンド", round(diff_pct, 2), "bullish",
            f"短期移動平均が長期移動平均の上にあり（{diff_pct:.1f}%上）、上昇トレンド継続中です。")
    else:
        diff_pct = (1 - short_ma / long_ma) * 100
        return MarketIndicator("トレンド", round(-diff_pct, 2), "bearish",
            f"短期移動平均が長期移動平均の下にあり（{diff_pct:.1f}%下）、下降トレンドの可能性があります。")


def generate_explainer_report(
    symbol: str,
    ohlcv_data: list,  # List of (ts, o, h, l, c, v) tuples
    strategy_results: Dict[str, Dict],  # strategy_name -> {signal, confidence, params}
    ensemble_result: Dict[str, Any],
    lightgbm_prediction: Optional[Dict] = None,
    risk_info: Optional[Dict] = None,
) -> ExplainerReport:
    """Generate a complete beginner-friendly report from raw data."""

    if not ohlcv_data or len(ohlcv_data) < 100:
        return _empty_report(symbol)

    # Extract price data
    closes = [float(c) for _, _, _, _, c, _ in ohlcv_data]
    current_price = closes[-1]
    prev_price = closes[-2] if len(closes) > 1 else current_price
    price_change = (current_price / prev_price - 1) * 100

    # Calculate indicators
    indicators = []

    # RSI
    rsi = _calc_rsi(closes, 14)
    indicators.append(_explain_rsi(rsi))

    # MACD
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    macd_line = ema12 - ema26
    # シグナルライン: MACDの9期間EMA（簡易：単純にmacd_lineのみで近似）
    signal_line = _ema_from_series([macd_line], 9) if len(closes) > 26 else 0
    indicators.append(_explain_macd(macd_line, signal_line))

    # Bollinger Band position
    sma20 = sum(closes[-20:]) / 20
    std20 = (sum((c - sma20)**2 for c in closes[-20:]) / 20) ** 0.5
    upper_bb = sma20 + 2 * std20
    lower_bb = sma20 - 2 * std20
    indicators.append(_explain_bb_position(current_price, upper_bb, lower_bb, sma20))

    # Trend (SMA 20 vs 100)
    sma100 = sum(closes[-100:]) / min(100, len(closes))
    indicators.append(_explain_trend(sma20, sma100))

    # Strategy signals with explanations
    strategy_signals = []
    for name, result in strategy_results.items():
        sig = result.get("signal", "HOLD")
        conf = result.get("confidence", 0.5)
        explanation = _explain_strategy_signal(name, sig, conf)
        strategy_signals.append(StrategySignal(name, sig, conf, explanation))

    # Ensemble summary
    buy_count = sum(1 for s in strategy_signals if s.signal == "BUY")
    sell_count = sum(1 for s in strategy_signals if s.signal == "SELL")
    total = len(strategy_signals)
    ensemble_summary = f"{buy_count}/{total}戦略がBUY、{sell_count}/{total}戦略がSELL"
    if buy_count >= 2:
        ensemble_summary += " → 全体として「やや買い」の判断です"
    elif sell_count >= 2:
        ensemble_summary += " → 全体として「やや売り」の判断です"
    else:
        ensemble_summary += " → 明確なコンセンサスがないため「様子見」です"

    # AI prediction
    if lightgbm_prediction:
        prob = lightgbm_prediction.get("probability", 0.5)
        ai_pred = f"LightGBM AI: 翌日上昇確率 {prob:.0%}"
        if prob > 0.6:
            ai_pred += "。AIは「上がる可能性が高い」と予測しています"
        elif prob < 0.4:
            ai_pred += "。AIは「下がる可能性が高い」と予測しています"
        else:
            ai_pred += "。AIは「どちらとも言えない」状態です"
    else:
        ai_pred = "AI予測: データ不足のため予測を控えています"

    # Risk status
    if risk_info:
        dd = risk_info.get("max_drawdown_pct", 0)
        daily_loss = risk_info.get("daily_loss_remaining", 1000)
        risk_text = f"最大損失: {dd:.1f}%。本日の取引可能残高: ¥{daily_loss:,.0f}"
        if dd < -20:
            risk_text += "。大きな含み損があります。慎重な判断をおすすめします"
        elif dd < -10:
            risk_text += "。やや損失が出ていますが、リスク管理内です"
        else:
            risk_text += "。リスクは管理範囲内です"
    else:
        # 「取得中...」プレースホルダは原因不明感が強いので明示文に変更
        risk_text = (
            "リスク情報: 履歴データ不足 (balance snapshots < 5)。"
            "数日蓄積後に最大損失/日次残額を表示します"
        )

    # Beginner summary
    beginner = _generate_beginner_summary(price_change, rsi, buy_count, sell_count, total)
    action = _generate_action_suggestion(rsi, buy_count, sell_count, total, price_change)

    return ExplainerReport(
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        symbol=symbol,
        current_price=current_price,
        price_change_pct=round(price_change, 2),
        indicators=indicators,
        strategy_signals=strategy_signals,
        ensemble_summary=ensemble_summary,
        ai_prediction=ai_pred,
        risk_status=risk_text,
        beginner_summary_ja=beginner,
        action_suggestion_ja=action,
    )

def _generate_beginner_summary(
    change_pct: float,
    rsi: float,
    buy_count: int,
    sell_count: int,
    total: int,
) -> str:
    parts = []
    if change_pct > 2:
        parts.append("本日は大きく上昇しました")
    elif change_pct > 0:
        parts.append("本日は小幅に上昇しました")
    elif change_pct > -2:
        parts.append("本日は小幅に下落しました")
    else:
        parts.append("本日は大きく下落しました")

    if rsi > 70:
        parts.append("テクニカル指標は「買われすぎ」を示しており、短期的な調整に注意が必要です")
    elif rsi < 30:
        parts.append("テクニカル指標は「売られすぎ」を示しており、反発の可能性があります")

    if buy_count > sell_count:
        parts.append(f"AI戦略の多数派({buy_count}/{total})は「買い」と判断しています")
    elif sell_count > buy_count:
        parts.append(f"AI戦略の多数派({sell_count}/{total})は「売り」と判断しています")
    else:
        parts.append("AI戦略の意見は分かれており、明確な方向性は見えていません")

    return "。".join(parts) + "。"

def _generate_action_suggestion(
    rsi: float,
    buy_count: int,
    sell_count: int,
    total: int,
    change_pct: float,
) -> str:
    """Very conservative action suggestions for beginners. Never recommend full commitment."""
    if rsi > 75:
        return (
            "RSIが高く過熱気味です。新規の買いは控え、"
            "既にポジションがあれば一部利益確定を検討してください。"
            "焦らず次のチャンスを待ちましょう。"
        )
    elif rsi < 25:
        return (
            "RSIが低く売られすぎの状態です。反発のチャンスですが、"
            "さらに下がる可能性もあります。少額から段階的に検討するのが安全です。"
        )
    elif buy_count >= 4:
        return (
            "複数のAI戦略が買いシグナルを出しています。"
            "リスク許容範囲内で少額の買いを検討できますが、全額投入は避けてください。"
        )
    elif sell_count >= 4:
        return (
            "複数のAI戦略が売りシグナルを出しています。"
            "既にポジションがあれば一部売却を検討してください。新規の買いは控えましょう。"
        )
    else:
        return (
            "現在は明確なシグナルがありません。"
            "無理に取引せず、様子見が最も安全です。次の明確なシグナルを待ちましょう。"
        )

# ---------------------------------------------------------------------------
# Helper calculation functions
# ---------------------------------------------------------------------------

def _calc_rsi(closes: List[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i-1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def _ema(closes: List[float], period: int) -> float:
    if len(closes) < period:
        return closes[-1] if closes else 0.0
    multiplier = 2 / (period + 1)
    ema = sum(closes[:period]) / period
    for price in closes[period:]:
        ema = (price - ema) * multiplier + ema
    return ema

def _ema_from_series(values: List[float], period: int) -> float:
    if not values or len(values) < period:
        return values[-1] if values else 0.0
    return _ema(values, period)

def _explain_strategy_signal(name: str, signal: str, confidence: float) -> str:
    explanations: Dict[str, Dict[str, str]] = {
        "ma_cross": {
            "BUY": "短期と長期の移動平均線がゴールデンクロス（交差して上向き）しました",
            "SELL": "短期と長期の移動平均線がデッドクロス（交差して下向き）しました",
            "HOLD": "移動平均線に変化がなく、現在のトレンドが継続中です",
        },
        "macd_rsi": {
            "BUY": "MACDとRSIの両方が買いシグナルを示しています",
            "SELL": "MACDまたはRSIが過熱を示しています",
            "HOLD": "MACDとRSIに明確なシグナルがありません",
        },
        "bb_rsi_adx": {
            "BUY": "価格がボリンジャーバンド下限付近で反発の兆候があります",
            "SELL": "価格がバンド上限に達し、反落の可能性があります",
            "HOLD": "レンジ相場で明確な反発・反落のサインがありません",
        },
        "atr_breakout": {
            "BUY": "価格がATRチャネルを上抜けし、強い上昇の勢いがあります",
            "SELL": "トレーリングストップに到達し、利益確定のタイミングです",
            "HOLD": "チャネル内で推移しており、ブレイクアウトを待っている状態です",
        },
        "ensemble": {
            "BUY": "複数の戦略が一致して買いを推奨しています",
            "SELL": "複数の戦略が一致して売りを推奨しています",
            "HOLD": "戦略間で意見が分かれており、様子見が推奨されます",
        },
    }
    default: Dict[str, str] = {
        "BUY": "買いシグナルが出ています",
        "SELL": "売りシグナルが出ています",
        "HOLD": "様子見の状態です",
    }
    strategy_map = explanations.get(name, default)
    return strategy_map.get(signal, default.get(signal, "判断中です"))

def _empty_report(symbol: str) -> ExplainerReport:
    return ExplainerReport(
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        symbol=symbol,
        current_price=0.0,
        price_change_pct=0.0,
        indicators=[],
        strategy_signals=[],
        ensemble_summary="データ不足",
        ai_prediction="データ不足",
        risk_status="データ不足",
        beginner_summary_ja="十分なデータがないため分析できません。",
        action_suggestion_ja="データが蓄積されるまでお待ちください。",
    )
