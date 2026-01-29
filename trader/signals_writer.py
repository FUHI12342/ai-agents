"""
Signals writer for generating normalized JSON output.

This module provides functions to build and write signals_latest.json
following the signals schema v1 format with proper normalization.
"""

import json
import hashlib
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Union
import pandas as pd
import numpy as np


def normalize_for_json(obj: Any) -> Any:
    """
    Recursively normalize objects for JSON serialization.
    
    Handles:
    - NaN/inf -> None
    - numpy scalars -> python natives
    - datetime -> ISO8601 string
    - Path -> string
    - dict/list -> recursive normalization
    
    Args:
        obj: Object to normalize
        
    Returns:
        JSON-safe object
    """
    if obj is None:
        return None
    
    # Handle numpy scalars and special float values
    if isinstance(obj, (np.integer, np.floating)):
        obj = obj.item()  # Convert to Python native
    
    if isinstance(obj, float):
        if np.isnan(obj) or np.isinf(obj):
            return None
        return obj
    
    # Handle numpy boolean
    if isinstance(obj, np.bool_):
        return bool(obj)
    
    # Handle datetime
    if isinstance(obj, datetime):
        if obj.tzinfo is None:
            obj = obj.replace(tzinfo=timezone.utc)
        return obj.isoformat()
    
    if isinstance(obj, pd.Timestamp):
        if obj.tzinfo is None:
            obj = obj.tz_localize(timezone.utc)
        return obj.isoformat()
    
    # Handle Path
    if isinstance(obj, Path):
        return str(obj)
    
    # Handle dict
    if isinstance(obj, dict):
        return {k: normalize_for_json(v) for k, v in obj.items()}
    
    # Handle list/tuple
    if isinstance(obj, (list, tuple)):
        return [normalize_for_json(item) for item in obj]
    
    # Return as-is for other types
    return obj


def compute_params_hash(params: Dict[str, Any]) -> str:
    """
    Compute SHA256 hash of strategy parameters.
    
    Args:
        params: Strategy parameters dictionary
        
    Returns:
        Hash string with "sha256:" prefix
    """
    # Normalize params for consistent hashing
    normalized = normalize_for_json(params)
    
    # Create canonical JSON representation
    json_str = json.dumps(normalized, sort_keys=True, separators=(',', ':'))
    
    # Compute hash
    hash_obj = hashlib.sha256(json_str.encode('utf-8'))
    return f"sha256:{hash_obj.hexdigest()}"


def build_signal_envelope_v1(
    *,
    symbol: str,
    timeframe: str,
    exchange: str,
    df: pd.DataFrame,
    strategy_id: str,
    strategy_name: str,
    strategy_version: str,
    strategy_params: Dict[str, Any],
    strategy_result,  # StrategyResult
    reports_dir: Path,
    run_id: str,
    env: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Build a complete signal envelope following schema v1.
    
    Args:
        symbol: Trading symbol (e.g., "BTCUSDT")
        timeframe: Timeframe (e.g., "1h")
        exchange: Exchange name (e.g., "binance")
        df: OHLCV DataFrame
        strategy_id: Strategy identifier
        strategy_name: Human-readable strategy name
        strategy_version: Strategy version
        strategy_params: Strategy parameters
        strategy_result: StrategyResult object
        reports_dir: Reports directory path
        run_id: Unique run identifier
        env: Environment variables
        
    Returns:
        Normalized signal envelope dictionary
    """
    now = datetime.now(timezone.utc)
    
    # Extract data window info
    bars = len(df)
    start_ts = None
    end_ts = None
    
    if not df.empty and 'timestamp' in df.columns:
        start_ts = pd.to_datetime(df['timestamp'].iloc[0], unit='ms', utc=True).isoformat()
        end_ts = pd.to_datetime(df['timestamp'].iloc[-1], unit='ms', utc=True).isoformat()
    elif not df.empty and 'timestamp_utc' in df.columns:
        start_ts = pd.to_datetime(df['timestamp_utc'].iloc[0]).tz_convert(timezone.utc).isoformat()
        end_ts = pd.to_datetime(df['timestamp_utc'].iloc[-1]).tz_convert(timezone.utc).isoformat()
    
    # Convert signal to side string
    signal_side = "LONG" if strategy_result.signal == 1 else "FLAT"
    
    # Extract signal time (use last timestamp if available)
    signal_time = end_ts
    
    # Extract reasons from meta
    reasons = strategy_result.meta.get('reasons', [])
    if not isinstance(reasons, list):
        reasons = [str(reasons)] if reasons else []
    
    # Build levels from strategy result and meta
    levels = {
        "entry_level": strategy_result.entry,
        "stop_level": strategy_result.stop,
        "trail_level": None,  # Not in base StrategyResult
        "range_upper": None,
        "range_lower": None,
        "bb_upper": None,
        "bb_lower": None,
    }
    
    # Try to extract additional levels from meta
    meta_levels = strategy_result.meta.get('levels', {})
    if isinstance(meta_levels, dict):
        for key in ['trail_level', 'range_upper', 'range_lower', 'bb_upper', 'bb_lower']:
            if key in meta_levels:
                levels[key] = meta_levels[key]
    
    # Build indicators from meta
    indicators = {
        "atr": None,
        "bb_width": None,
        "trend_ma": None,
        "volume_z": None,
    }
    
    meta_indicators = strategy_result.meta.get('indicators', {})
    if isinstance(meta_indicators, dict):
        for key in ['atr', 'bb_width', 'trend_ma', 'volume_z']:
            if key in meta_indicators:
                indicators[key] = meta_indicators[key]
    
    # Build strategy meta (exclude already extracted fields)
    strategy_meta = dict(strategy_result.meta)
    strategy_meta.pop('reasons', None)
    strategy_meta.pop('levels', None)
    strategy_meta.pop('indicators', None)
    
    # Build envelope
    envelope = {
        "schema_version": "signals.v1",
        "generated_at": now.isoformat(),
        "run_id": run_id,
        "env": {
            "reports_dir": str(reports_dir),
            **env
        },
        "symbol": symbol,
        "timeframe": timeframe,
        "exchange": exchange,
        "data_window": {
            "bars": bars,
            "start_ts": start_ts,
            "end_ts": end_ts,
        },
        "strategy": {
            "id": strategy_id,
            "name": strategy_name,
            "version": strategy_version,
            "params": strategy_params,
            "params_hash": compute_params_hash(strategy_params),
        },
        "signal": {
            "side": signal_side,
            "signal": strategy_result.signal,
            "confidence": strategy_result.confidence,
            "entry": strategy_result.entry,
            "stop": strategy_result.stop,
            "take_profit": None,  # Not in base StrategyResult
            "time": signal_time,
            "reasons": reasons,
        },
        "levels": levels,
        "indicators": indicators,
        "meta": {
            "strategy_meta": strategy_meta,
            "warnings": [],
            "errors": [],
        }
    }
    
    # Normalize the entire envelope
    return normalize_for_json(envelope)


def write_signals_latest(*, envelope: Dict[str, Any], reports_dir: Path) -> Path:
    """
    Write signals_latest.json atomically.
    
    Args:
        envelope: Signal envelope dictionary
        reports_dir: Reports directory path
        
    Returns:
        Path to written file
    """
    reports_dir.mkdir(parents=True, exist_ok=True)
    out_path = reports_dir / "signals_latest.json"
    
    # Write atomically using temporary file
    with tempfile.NamedTemporaryFile(
        mode='w',
        encoding='utf-8',
        suffix='.json',
        prefix='signals_latest_',
        dir=str(reports_dir),
        delete=False
    ) as tmp_file:
        json.dump(envelope, tmp_file, ensure_ascii=False, indent=2, sort_keys=False)
        tmp_path = Path(tmp_file.name)
    
    # Atomic replace
    tmp_path.replace(out_path)
    
    return out_path