"""Risk monitoring API endpoints."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import numpy as np
from fastapi import APIRouter, HTTPException, Query

logger = logging.getLogger(__name__)
router = APIRouter()

# ---------------------------------------------------------------------------
# Shared in-memory monitor instance
# ---------------------------------------------------------------------------
# The monitor is instantiated once per process.  For a production deployment
# a shared state store (Redis, etc.) would be used; for this single-process
# FastAPI app a module-level singleton is sufficient.

_monitor: Optional[Any] = None  # lazy import to keep startup fast


def _get_monitor():
    global _monitor
    if _monitor is None:
        from trader.risk.realtime_monitor import RealtimeRiskMonitor
        _monitor = RealtimeRiskMonitor()
    return _monitor


# ---------------------------------------------------------------------------
# Helper: build a dummy snapshot from stored data or empty portfolio
# ---------------------------------------------------------------------------

def _current_portfolio() -> Dict[str, Any]:
    """
    Try to load the latest portfolio positions from the ledger/snapshot files.
    Returns a dict with 'portfolio_value' and 'positions' keys.
    Falls back to empty portfolio if data is unavailable.
    """
    try:
        from pathlib import Path
        import json

        data_dir = Path(r"C:\ai-data\trader\reports\snapshots")
        if not data_dir.exists():
            return {"portfolio_value": 0.0, "positions": {}}

        latest = max(data_dir.rglob("*.json"), key=lambda p: p.stat().st_mtime, default=None)
        if latest is None:
            return {"portfolio_value": 0.0, "positions": {}}

        with latest.open(encoding="utf-8") as f:
            snap = json.load(f)

        positions: Dict[str, float] = {}
        portfolio_value = float(snap.get("portfolio_value", 0.0))
        for sym, info in snap.get("positions", {}).items():
            positions[sym] = float(info.get("value", info.get("market_value", 0.0)))

        return {"portfolio_value": portfolio_value, "positions": positions}

    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not load portfolio snapshot: %s", exc)
        return {"portfolio_value": 0.0, "positions": {}}


def _load_returns_history() -> Dict[str, Any]:
    """
    Load recent return arrays from parquet/csv files in the data directory.
    Returns empty dict if unavailable.
    """
    try:
        from pathlib import Path
        import json

        data_dir = Path(r"C:\ai-data\trader\data")
        if not data_dir.exists():
            return {}

        returns: Dict[str, Any] = {}
        for json_file in data_dir.rglob("returns_*.json"):
            try:
                with json_file.open(encoding="utf-8") as f:
                    d = json.load(f)
                symbol = json_file.stem.replace("returns_", "")
                returns[symbol] = np.asarray(d, dtype=np.float64)
            except Exception:  # noqa: BLE001
                continue
        return returns

    except Exception:  # noqa: BLE001
        return {}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/risk/snapshot")
async def get_risk_snapshot() -> Dict[str, Any]:
    """Get a current risk snapshot for the live portfolio.

    Computes VaR, CVaR, concentration, correlation, and volatility regime
    from the latest available portfolio data and return history.
    Returns an immutable RiskSnapshot serialised to JSON.
    """
    monitor = _get_monitor()
    portfolio_info = _current_portfolio()
    returns_history = _load_returns_history()

    portfolio_value = portfolio_info["portfolio_value"]
    positions = portfolio_info["positions"]

    # If no real data is available, return the last cached snapshot if any
    if not positions and not monitor.history:
        return {
            "status": "no_data",
            "message": "No portfolio positions available. Start the trading engine first.",
            "snapshot": None,
        }

    if not positions:
        # Return last snapshot without recomputing
        return {
            "status": "cached",
            "snapshot": monitor.history[-1].to_dict(),
        }

    snapshot = monitor.take_snapshot(
        portfolio_value=portfolio_value,
        positions=positions,
        returns_history=returns_history,
    )
    return {"status": "ok", "snapshot": snapshot.to_dict()}


@router.get("/risk/history")
async def get_risk_history(days: int = Query(default=30, ge=1, le=365)) -> Dict[str, Any]:
    """Get risk snapshot history.

    Args:
        days: number of most-recent snapshots to return (default: 30, max: 365)

    Returns:
        List of RiskSnapshot dicts and a summary.
    """
    monitor = _get_monitor()
    history = monitor.get_history(days=days)

    if not history:
        return {"status": "no_history", "snapshots": [], "count": 0}

    # Quick summary stats over the window
    risk_scores = [s["risk_score"] for s in history]
    summary = {
        "count": len(history),
        "avg_risk_score": float(np.mean(risk_scores)),
        "max_risk_score": float(np.max(risk_scores)),
        "should_reduce_risk": monitor.should_reduce_risk(),
        "latest_regime": history[-1]["volatility_regime"],
    }

    return {"status": "ok", "snapshots": history, "summary": summary}


@router.get("/risk/should-reduce")
async def risk_should_reduce() -> Dict[str, Any]:
    """Quick check whether the system recommends reducing risk."""
    monitor = _get_monitor()
    return {
        "should_reduce_risk": monitor.should_reduce_risk(),
        "snapshot_count": len(monitor.history),
        "latest_risk_score": monitor.history[-1].risk_score if monitor.history else None,
    }
