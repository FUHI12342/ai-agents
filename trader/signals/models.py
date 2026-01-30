"""
Data models for signals schema v1.

This module defines dataclasses for the signals schema v1 structure.
These models provide type safety and validation for signal data.
"""

from dataclasses import dataclass
from typing import Dict, Any, Optional, List


@dataclass
class DataWindowV1:
    """Data window information for the signal."""
    bars: int
    start_ts: Optional[str]
    end_ts: Optional[str]


@dataclass
class StrategyInfoV1:
    """Strategy information for the signal."""
    id: str
    name: str
    version: str
    params: Dict[str, Any]
    params_hash: str


@dataclass
class SignalV1:
    """Core signal information."""
    side: str  # "LONG" | "FLAT"
    signal: int  # 1 | 0
    confidence: float  # 0.0-1.0
    entry: Optional[float]
    stop: Optional[float]
    take_profit: Optional[float]
    time: Optional[str]  # ISO8601
    reasons: List[str]


@dataclass
class LevelsV1:
    """Price levels for the signal."""
    entry_level: Optional[float]
    stop_level: Optional[float]
    trail_level: Optional[float]
    range_upper: Optional[float]
    range_lower: Optional[float]
    bb_upper: Optional[float]
    bb_lower: Optional[float]


@dataclass
class IndicatorsV1:
    """Technical indicators for the signal."""
    atr: Optional[float]
    bb_width: Optional[float]
    trend_ma: Optional[float]
    volume_z: Optional[float]


@dataclass
class MetaV1:
    """Metadata for the signal."""
    strategy_meta: Dict[str, Any]
    warnings: List[str]
    errors: List[str]


@dataclass
class SignalEnvelopeV1:
    """Complete signal envelope following schema v1."""
    schema_version: str
    generated_at: str
    run_id: str
    env: Dict[str, Any]
    symbol: str
    timeframe: str
    exchange: str
    data_window: DataWindowV1
    strategy: StrategyInfoV1
    signal: SignalV1
    levels: LevelsV1
    indicators: IndicatorsV1
    meta: MetaV1