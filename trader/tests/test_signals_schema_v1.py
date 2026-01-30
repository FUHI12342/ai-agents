"""
Tests for signals schema v1 validation.

This module tests that signal envelopes conform to the schema v1 specification.
"""

import json
import pytest
from pathlib import Path

try:
    import jsonschema
except ImportError:
    jsonschema = None

from trader.signals.models import SignalEnvelopeV1


@pytest.fixture
def schema_v1():
    """Load the schema v1 JSON schema."""
    schema_path = Path(__file__).parent.parent / "signals" / "schema_v1.json"
    with open(schema_path, 'r', encoding='utf-8') as f:
        return json.load(f)


@pytest.fixture
def sample_long_envelope():
    """Sample envelope with LONG signal."""
    return {
        "schema_version": "signals.v1",
        "generated_at": "2026-01-29T15:40:00+09:00",
        "run_id": "paper_sim|BTCUSDT|1h|20260129T154000+0900",
        "env": {
            "reports_dir": "D:\\ai-data\\trader\\reports",
            "trader_strategy_id": "squeeze_breakout_trend",
            "trader_signal_only": False
        },
        "symbol": "BTCUSDT",
        "timeframe": "1h",
        "exchange": "binance",
        "data_window": {
            "bars": 605,
            "start_ts": "2026-01-03T00:00:00Z",
            "end_ts": "2026-01-29T06:00:00Z"
        },
        "strategy": {
            "id": "squeeze_breakout_trend",
            "name": "Squeeze Breakout Trend",
            "version": "1",
            "params": {
                "min_bars": 200,
                "trend_ma_period": 100
            },
            "params_hash": "sha256:1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef"
        },
        "signal": {
            "side": "LONG",
            "signal": 1,
            "confidence": 0.62,
            "entry": 101.5,
            "stop": 99.2,
            "take_profit": None,
            "time": "2026-01-29T06:00:00Z",
            "reasons": ["trend_ok", "breakout"]
        },
        "levels": {
            "entry_level": 101.5,
            "stop_level": 99.2,
            "trail_level": None,
            "range_upper": None,
            "range_lower": None,
            "bb_upper": 101.2,
            "bb_lower": 98.7
        },
        "indicators": {
            "atr": 1.05,
            "bb_width": 0.023,
            "trend_ma": 100.2,
            "volume_z": None
        },
        "meta": {
            "strategy_meta": {
                "min_bars_ok": True,
                "bars_used": 605
            },
            "warnings": [],
            "errors": []
        }
    }


@pytest.fixture
def sample_flat_envelope():
    """Sample envelope with FLAT signal."""
    return {
        "schema_version": "signals.v1",
        "generated_at": "2026-01-29T15:40:00+09:00",
        "run_id": "paper_sim|BTCUSDT|1h|20260129T154000+0900",
        "env": {
            "reports_dir": "D:\\ai-data\\trader\\reports",
            "trader_strategy_id": "squeeze_breakout_trend",
            "trader_signal_only": False
        },
        "symbol": "BTCUSDT",
        "timeframe": "1h",
        "exchange": "binance",
        "data_window": {
            "bars": 605,
            "start_ts": "2026-01-03T00:00:00Z",
            "end_ts": "2026-01-29T06:00:00Z"
        },
        "strategy": {
            "id": "squeeze_breakout_trend",
            "name": "Squeeze Breakout Trend",
            "version": "1",
            "params": {
                "min_bars": 200,
                "trend_ma_period": 100
            },
            "params_hash": "sha256:1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef"
        },
        "signal": {
            "side": "FLAT",
            "signal": 0,
            "confidence": 0.0,
            "entry": None,
            "stop": None,
            "take_profit": None,
            "time": "2026-01-29T06:00:00Z",
            "reasons": ["no_signal"]
        },
        "levels": {
            "entry_level": None,
            "stop_level": None,
            "trail_level": None,
            "range_upper": None,
            "range_lower": None,
            "bb_upper": None,
            "bb_lower": None
        },
        "indicators": {
            "atr": None,
            "bb_width": None,
            "trend_ma": None,
            "volume_z": None
        },
        "meta": {
            "strategy_meta": {
                "min_bars_ok": False,
                "bars_used": 605
            },
            "warnings": ["insufficient_data"],
            "errors": []
        }
    }


@pytest.mark.skipif(jsonschema is None, reason="jsonschema not available")
def test_long_signal_validates(schema_v1, sample_long_envelope):
    """Test that LONG signal envelope validates against schema."""
    jsonschema.validate(sample_long_envelope, schema_v1)


@pytest.mark.skipif(jsonschema is None, reason="jsonschema not available")
def test_flat_signal_validates(schema_v1, sample_flat_envelope):
    """Test that FLAT signal envelope validates against schema."""
    jsonschema.validate(sample_flat_envelope, schema_v1)


@pytest.mark.skipif(jsonschema is None, reason="jsonschema not available")
def test_missing_required_field_fails(schema_v1, sample_long_envelope):
    """Test that missing required fields cause validation failure."""
    # Remove required field
    del sample_long_envelope["symbol"]
    
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(sample_long_envelope, schema_v1)


@pytest.mark.skipif(jsonschema is None, reason="jsonschema not available")
def test_invalid_signal_value_fails(schema_v1, sample_long_envelope):
    """Test that invalid signal values cause validation failure."""
    # Invalid signal value
    sample_long_envelope["signal"]["signal"] = 2
    
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(sample_long_envelope, schema_v1)


@pytest.mark.skipif(jsonschema is None, reason="jsonschema not available")
def test_invalid_side_value_fails(schema_v1, sample_long_envelope):
    """Test that invalid side values cause validation failure."""
    # Invalid side value
    sample_long_envelope["signal"]["side"] = "SHORT"
    
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(sample_long_envelope, schema_v1)


@pytest.mark.skipif(jsonschema is None, reason="jsonschema not available")
def test_invalid_confidence_range_fails(schema_v1, sample_long_envelope):
    """Test that confidence outside 0-1 range causes validation failure."""
    # Invalid confidence value
    sample_long_envelope["signal"]["confidence"] = 1.5
    
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(sample_long_envelope, schema_v1)


def test_schema_file_exists():
    """Test that the schema file exists and is valid JSON."""
    schema_path = Path(__file__).parent.parent / "signals" / "schema_v1.json"
    assert schema_path.exists(), "Schema file should exist"
    
    with open(schema_path, 'r', encoding='utf-8') as f:
        schema = json.load(f)
    
    assert schema["$schema"] == "http://json-schema.org/draft-07/schema#"
    assert schema["title"] == "Trader Signals Schema V1"
    assert "properties" in schema
    assert "required" in schema