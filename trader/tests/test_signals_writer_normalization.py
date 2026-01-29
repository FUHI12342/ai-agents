"""
Tests for signals writer normalization functions.

This module tests the normalize_for_json function and related utilities
to ensure proper JSON-safe conversion of various data types.
"""

import json
import numpy as np
import pandas as pd
import pytest
from datetime import datetime, timezone
from pathlib import Path

from trader.reports.signals_writer import normalize_for_json, compute_params_hash


class TestNormalizeForJson:
    """Test cases for normalize_for_json function."""
    
    def test_none_values(self):
        """Test that None values are preserved."""
        assert normalize_for_json(None) is None
    
    def test_basic_types(self):
        """Test that basic types are preserved."""
        assert normalize_for_json(42) == 42
        assert normalize_for_json("hello") == "hello"
        assert normalize_for_json(True) is True
        assert normalize_for_json(False) is False
    
    def test_numpy_scalars(self):
        """Test that numpy scalars are converted to Python natives."""
        assert normalize_for_json(np.int32(42)) == 42
        assert normalize_for_json(np.int64(42)) == 42
        assert normalize_for_json(np.float32(3.14)) == pytest.approx(3.14)
        assert normalize_for_json(np.float64(3.14)) == pytest.approx(3.14)
        assert normalize_for_json(np.bool_(True)) is True
        assert normalize_for_json(np.bool_(False)) is False
    
    def test_nan_and_inf(self):
        """Test that NaN and infinity values are converted to None."""
        assert normalize_for_json(float('nan')) is None
        assert normalize_for_json(float('inf')) is None
        assert normalize_for_json(float('-inf')) is None
        assert normalize_for_json(np.nan) is None
        assert normalize_for_json(np.inf) is None
        assert normalize_for_json(-np.inf) is None
    
    def test_datetime_conversion(self):
        """Test that datetime objects are converted to ISO8601 strings."""
        # UTC datetime
        dt_utc = datetime(2026, 1, 29, 15, 40, 0, tzinfo=timezone.utc)
        result = normalize_for_json(dt_utc)
        assert result == "2026-01-29T15:40:00+00:00"
        
        # Naive datetime (should be treated as UTC)
        dt_naive = datetime(2026, 1, 29, 15, 40, 0)
        result = normalize_for_json(dt_naive)
        assert result == "2026-01-29T15:40:00+00:00"
    
    def test_pandas_timestamp(self):
        """Test that pandas Timestamp objects are converted to ISO8601 strings."""
        # UTC timestamp
        ts_utc = pd.Timestamp('2026-01-29 15:40:00', tz='UTC')
        result = normalize_for_json(ts_utc)
        assert result == "2026-01-29T15:40:00+00:00"
        
        # Naive timestamp (should be treated as UTC)
        ts_naive = pd.Timestamp('2026-01-29 15:40:00')
        result = normalize_for_json(ts_naive)
        assert result == "2026-01-29T15:40:00+00:00"
    
    def test_path_conversion(self):
        """Test that Path objects are converted to strings."""
        path = Path("/some/path/to/file.txt")
        result = normalize_for_json(path)
        assert result == str(path)
    
    def test_dict_normalization(self):
        """Test that dictionaries are recursively normalized."""
        data = {
            "normal": 42,
            "nan_value": np.nan,
            "numpy_int": np.int32(123),
            "path": Path("/test"),
            "nested": {
                "inf_value": float('inf'),
                "bool_value": np.bool_(True)
            }
        }
        
        result = normalize_for_json(data)
        
        assert result["normal"] == 42
        assert result["nan_value"] is None
        assert result["numpy_int"] == 123
        assert result["path"] == str(Path("/test"))  # Platform-independent
        assert result["nested"]["inf_value"] is None
        assert result["nested"]["bool_value"] is True
    
    def test_list_normalization(self):
        """Test that lists are recursively normalized."""
        data = [42, np.nan, np.int32(123), float('inf'), np.bool_(False)]
        
        result = normalize_for_json(data)
        
        assert result == [42, None, 123, None, False]
    
    def test_tuple_normalization(self):
        """Test that tuples are converted to lists and normalized."""
        data = (42, np.nan, np.int32(123))
        
        result = normalize_for_json(data)
        
        assert result == [42, None, 123]
    
    def test_complex_nested_structure(self):
        """Test normalization of complex nested structures."""
        data = {
            "metadata": {
                "timestamp": datetime(2026, 1, 29, 15, 40, 0, tzinfo=timezone.utc),
                "values": [1.0, np.nan, np.inf, np.int32(42)],
                "flags": {
                    "valid": np.bool_(True),
                    "path": Path("/data/file.csv")
                }
            },
            "indicators": [
                {"name": "atr", "value": np.float64(1.23)},
                {"name": "invalid", "value": float('nan')}
            ]
        }
        
        result = normalize_for_json(data)
        
        # Check structure is preserved
        assert "metadata" in result
        assert "indicators" in result
        
        # Check normalization
        assert result["metadata"]["timestamp"] == "2026-01-29T15:40:00+00:00"
        assert result["metadata"]["values"] == [1.0, None, None, 42]
        assert result["metadata"]["flags"]["valid"] is True
        assert result["metadata"]["flags"]["path"] == str(Path("/data/file.csv"))  # Platform-independent
        assert result["indicators"][0]["value"] == pytest.approx(1.23)
        assert result["indicators"][1]["value"] is None


class TestComputeParamsHash:
    """Test cases for compute_params_hash function."""
    
    def test_empty_params(self):
        """Test hash computation for empty parameters."""
        result = compute_params_hash({})
        assert result.startswith("sha256:")
        assert len(result) == 71  # "sha256:" + 64 hex chars
    
    def test_simple_params(self):
        """Test hash computation for simple parameters."""
        params = {"a": 1, "b": 2}
        result = compute_params_hash(params)
        assert result.startswith("sha256:")
        assert len(result) == 71
    
    def test_consistent_hashing(self):
        """Test that same parameters produce same hash."""
        params1 = {"a": 1, "b": 2}
        params2 = {"a": 1, "b": 2}
        
        hash1 = compute_params_hash(params1)
        hash2 = compute_params_hash(params2)
        
        assert hash1 == hash2
    
    def test_order_independence(self):
        """Test that parameter order doesn't affect hash."""
        params1 = {"a": 1, "b": 2, "c": 3}
        params2 = {"c": 3, "a": 1, "b": 2}
        
        hash1 = compute_params_hash(params1)
        hash2 = compute_params_hash(params2)
        
        assert hash1 == hash2
    
    def test_normalization_in_hash(self):
        """Test that normalization is applied before hashing."""
        params1 = {"value": 1.0}
        params2 = {"value": np.float64(1.0)}
        
        hash1 = compute_params_hash(params1)
        hash2 = compute_params_hash(params2)
        
        assert hash1 == hash2
    
    def test_different_params_different_hash(self):
        """Test that different parameters produce different hashes."""
        params1 = {"a": 1, "b": 2}
        params2 = {"a": 1, "b": 3}
        
        hash1 = compute_params_hash(params1)
        hash2 = compute_params_hash(params2)
        
        assert hash1 != hash2


class TestJsonSerialization:
    """Test that normalized objects can be JSON serialized."""
    
    def test_normalized_data_serializable(self):
        """Test that normalized data can be JSON serialized."""
        data = {
            "nan_value": np.nan,
            "inf_value": float('inf'),
            "numpy_int": np.int32(42),
            "numpy_bool": np.bool_(True),
            "datetime": datetime(2026, 1, 29, 15, 40, 0, tzinfo=timezone.utc),
            "path": Path("/test/path"),
            "nested": [np.float64(3.14), None, "string"]
        }
        
        normalized = normalize_for_json(data)
        
        # Should not raise an exception
        json_str = json.dumps(normalized)
        
        # Should be able to parse back
        parsed = json.loads(json_str)
        
        assert parsed["nan_value"] is None
        assert parsed["inf_value"] is None
        assert parsed["numpy_int"] == 42
        assert parsed["numpy_bool"] is True
        assert parsed["datetime"] == "2026-01-29T15:40:00+00:00"
        assert parsed["path"] == str(Path("/test/path"))  # Platform-independent
        assert parsed["nested"] == [3.14, None, "string"]