"""Market data and research endpoints."""
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

_REPORTS_DIR = Path(r"C:\ai-data\trader\reports")
_DATA_DIR = Path(r"C:\ai-data\trader\data")

router = APIRouter()


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _load_latest_snapshot() -> Optional[Dict[str, Any]]:
    """reports/snapshots/ 以下から最新の JSON スナップショットを返す。"""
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


def _load_all_snapshots(session: str = "morning") -> List[Dict[str, Any]]:
    """指定セッションの全スナップショットを返す。"""
    snapshots_dir = _REPORTS_DIR / "snapshots" / session
    if not snapshots_dir.exists():
        return []

    result: List[Dict[str, Any]] = []
    for json_file in snapshots_dir.rglob("*.json"):
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            data["_source_file"] = str(json_file)
            result.append(data)
        except (json.JSONDecodeError, OSError):
            continue

    return result


def _extract_signals_from_snapshot(snap: Dict[str, Any]) -> List[Dict[str, Any]]:
    """スナップショット JSON からシグナル一覧を組み立てる。"""
    signals: List[Dict[str, Any]] = []
    metrics = snap.get("metrics", {})
    preset = snap.get("preset", "unknown")
    symbols = snap.get("symbols", list(metrics.keys()))
    generated_at = snap.get("generated_at", "")

    for sym in symbols:
        m = metrics.get(sym, {})
        return_pct = m.get("return_pct", 0.0)
        # 単純な閾値でシグナルを判定
        if return_pct > 1.0:
            signal_type = "buy"
        elif return_pct < -1.0:
            signal_type = "sell"
        else:
            signal_type = "hold"

        signals.append({
            "symbol": sym,
            "signal": signal_type,
            "preset": preset,
            "return_pct": return_pct,
            "sharpe_like": m.get("sharpe_like", 0.0),
            "num_trades": m.get("num_trades_est", 0),
            "final_equity": m.get("final_equity", 0.0),
            "generated_at": generated_at,
        })

    return signals


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #

@router.get("/market/signals")
async def get_active_signals() -> Dict[str, Any]:
    """全戦略からの現在アクティブなトレードシグナルを返す。"""
    snap = _load_latest_snapshot()

    if snap is None:
        return {
            "signals": [],
            "message": "スナップショットデータが見つかりません",
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    signals = _extract_signals_from_snapshot(snap)
    generated_at = snap.get("generated_at", datetime.now(timezone.utc).isoformat())

    buy_signals = [s for s in signals if s["signal"] == "buy"]
    sell_signals = [s for s in signals if s["signal"] == "sell"]
    hold_signals = [s for s in signals if s["signal"] == "hold"]

    return {
        "signals": signals,
        "summary": {
            "total": len(signals),
            "buy": len(buy_signals),
            "sell": len(sell_signals),
            "hold": len(hold_signals),
        },
        "preset": snap.get("preset", "unknown"),
        "generated_at": generated_at,
    }


@router.get("/market/search")
async def search_market(
    query: str = Query(..., min_length=1, description="自然言語クエリ"),
) -> Dict[str, Any]:
    """
    ローカルの市場データからシンボルを検索する。
    （J-Quants / EDINET 連携は将来実装）
    """
    query_lower = query.lower().replace(" ", "")

    # data ディレクトリの CSV ファイル一覧からマッチするシンボルを返す
    matched: List[Dict[str, Any]] = []
    if _DATA_DIR.exists():
        for csv_file in _DATA_DIR.glob("*.csv"):
            symbol = csv_file.stem  # e.g. "BTCUSDT"
            symbol_lower = symbol.lower()

            if (
                query_lower in symbol_lower
                or symbol_lower in query_lower
                or any(
                    kw in symbol_lower
                    for kw in query_lower.split()
                    if kw
                )
            ):
                try:
                    size = csv_file.stat().st_size
                    mtime = csv_file.stat().st_mtime
                except OSError:
                    size, mtime = 0, 0.0

                matched.append({
                    "symbol": symbol,
                    "file": csv_file.name,
                    "size_bytes": size,
                    "last_updated": datetime.fromtimestamp(
                        mtime, tz=timezone.utc
                    ).isoformat(),
                })

    # スナップショットからニュース情報を検索
    snap = _load_latest_snapshot()
    news_results: List[Dict[str, Any]] = []
    if snap:
        news_headlines = snap.get("news_headlines", {})
        for sym, headlines in news_headlines.items():
            if query_lower in sym.lower():
                for headline in headlines:
                    news_results.append({
                        "symbol": sym,
                        "headline": headline,
                        "source": "snapshot",
                    })

    return {
        "query": query,
        "market_data": matched,
        "news": news_results[:10],  # 上位10件
        "total_found": len(matched),
    }


@router.get("/market/sentiment")
async def get_market_sentiment(
    symbol: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """
    市場センチメント指標を返す。
    バックテストスナップショットの metrics から簡易センチメントを生成する。
    """
    snap = _load_latest_snapshot()

    if snap is None:
        return {
            "overall": "neutral",
            "symbols": {},
            "message": "スナップショットデータが見つかりません",
        }

    metrics = snap.get("metrics", {})
    symbols_to_check = (
        [symbol.replace("/", "").upper()] if symbol
        else list(metrics.keys())
    )

    symbol_sentiments: Dict[str, Any] = {}
    for sym in symbols_to_check:
        m = metrics.get(sym, {})
        return_pct = m.get("return_pct", 0.0)
        sharpe = m.get("sharpe_like", 0.0)

        # 簡易センチメント判定
        if return_pct > 5.0 and sharpe > 0.05:
            sentiment = "bullish"
        elif return_pct > 0.0:
            sentiment = "slightly_bullish"
        elif return_pct < -5.0 and sharpe < -0.05:
            sentiment = "bearish"
        elif return_pct < 0.0:
            sentiment = "slightly_bearish"
        else:
            sentiment = "neutral"

        symbol_sentiments[sym] = {
            "sentiment": sentiment,
            "return_pct": return_pct,
            "sharpe_like": sharpe,
        }

    # 全体センチメント
    sentiments = [v["sentiment"] for v in symbol_sentiments.values()]
    bullish_count = sum(1 for s in sentiments if "bullish" in s)
    bearish_count = sum(1 for s in sentiments if "bearish" in s)
    if bullish_count > bearish_count:
        overall = "bullish"
    elif bearish_count > bullish_count:
        overall = "bearish"
    else:
        overall = "neutral"

    return {
        "overall": overall,
        "symbols": symbol_sentiments,
        "preset": snap.get("preset", "unknown"),
        "generated_at": snap.get("generated_at", ""),
    }


@router.get("/market/overview")
async def get_market_overview() -> Dict[str, Any]:
    """
    市場概要を返す。
    ローカルの CSV データとスナップショットから構成する。
    """
    snap = _load_latest_snapshot()

    # データファイル一覧
    available_symbols: List[str] = []
    if _DATA_DIR.exists():
        available_symbols = [p.stem for p in _DATA_DIR.glob("*.csv")]

    # スナップショットから最新メトリクス
    snapshot_metrics: Dict[str, Any] = {}
    if snap:
        snapshot_metrics = snap.get("metrics", {})

    # 各シンボルの概要
    symbol_overview: List[Dict[str, Any]] = []
    for sym in available_symbols:
        m = snapshot_metrics.get(sym, {})
        symbol_overview.append({
            "symbol": sym,
            "return_pct": m.get("return_pct", None),
            "sharpe_like": m.get("sharpe_like", None),
            "num_trades": m.get("num_trades_est", None),
            "final_equity": m.get("final_equity", None),
        })

    # セッション別スナップショット数
    session_counts: Dict[str, int] = {}
    snapshots_base = _REPORTS_DIR / "snapshots"
    if snapshots_base.exists():
        for session_dir in snapshots_base.iterdir():
            if session_dir.is_dir():
                count = sum(1 for _ in session_dir.rglob("*.json"))
                session_counts[session_dir.name] = count

    return {
        "available_symbols": available_symbols,
        "symbol_overview": symbol_overview,
        "latest_preset": snap.get("preset") if snap else None,
        "latest_generated_at": snap.get("generated_at") if snap else None,
        "snapshot_sessions": session_counts,
        "data_directory": str(_DATA_DIR),
        "reports_directory": str(_REPORTS_DIR),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
    }
