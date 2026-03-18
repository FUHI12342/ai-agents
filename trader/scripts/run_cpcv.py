"""CPCV Analysis Script — run CPCV on BTCUSDT daily data for key strategies.

Loads BTCUSDT daily data from local CSV, runs Combinatorial Purged
Cross-Validation on ma_cross, macd_rsi, atr_breakout, and ensemble strategies,
then saves results to C:/ai-data/trader/reports/cpcv_results.json and prints
a comparison table.

Usage:
    python -m trader.scripts.run_cpcv
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

# Add parent to path so this runs standalone too
_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from trader.config import DATA_DIR, REPORTS_DIR
from trader.evaluation.cpcv import run_cpcv, CPCVResult
from trader.evaluation.probabilistic_sharpe import probabilistic_sharpe_ratio, PSRResult
from trader.paper_engine_v2 import run_backtest
from trader.strategies import get_strategy


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

STRATEGIES = ["ma_cross", "macd_rsi", "atr_breakout", "ensemble"]

CPCV_CONFIG = dict(
    n_groups=6,
    n_test_groups=2,
    purge_length=5,   # 5-day purge window
    embargo_length=3, # 3-day embargo
)

REPORT_PATH = Path(r"C:\ai-data\trader\reports\cpcv_results.json")


# ---------------------------------------------------------------------------
# Data loading (mirrors run_backtest_multi_assets.py)
# ---------------------------------------------------------------------------

def _detect_date_col(df: pd.DataFrame) -> str:
    lower = {c.lower(): c for c in df.columns}
    for cand in ["date", "datetime", "timestamp", "time"]:
        if cand in lower:
            return lower[cand]
    if "unix" in lower:
        return lower["unix"]
    return df.columns[0]


def _detect_close_col(df: pd.DataFrame) -> str:
    lower = {c.lower(): c for c in df.columns}
    for cand in ["close", "adj close", "adj_close", "closing_price", "last"]:
        if cand in lower:
            return lower[cand]
    for c in df.columns:
        if "close" in c.lower():
            return c
    numeric_cols = df.select_dtypes(include="number").columns.tolist()
    for c in numeric_cols:
        if all(k not in c.lower() for k in ["unix", "time", "volume", "trade"]):
            return c
    raise ValueError(f"close column not found. columns={list(df.columns)}")


def load_btcusdt_daily() -> Tuple[pd.DataFrame, np.ndarray, list]:
    """Load BTCUSDT daily CSV and return (df, close prices, ohlcv_rows).

    CryptoDataDownload Binance CSV format:
      Unix, Date, Symbol, Open, High, Low, Close, Volume BTC, Volume USDT, tradecount
    """
    path = Path(DATA_DIR) / "Binance_BTCUSDT_d.csv"
    df = pd.read_csv(path, skiprows=1)  # skip CryptoDataDownload URL row

    lower = {c.lower(): c for c in df.columns}

    # Parse date: prefer human-readable Date column; fall back to Unix
    if "date" in lower:
        date_col = lower["date"]
        df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
    elif "unix" in lower:
        date_col = lower["unix"]
        v = pd.to_numeric(df[date_col], errors="coerce")
        if v.dropna().astype("int64").median() > 10_000_000_000:
            df[date_col] = pd.to_datetime(v, unit="ms", errors="coerce")
        else:
            df[date_col] = pd.to_datetime(v, unit="s", errors="coerce")
    else:
        date_col = df.columns[0]
        df[date_col] = pd.to_datetime(df[date_col], errors="coerce")

    # Unix ms for OHLCV timestamp
    unix_col = lower.get("unix")

    close_col = lower.get("close", _detect_close_col(df))
    open_col = lower.get("open", close_col)
    high_col = lower.get("high", close_col)
    low_col = lower.get("low", close_col)
    vol_col = lower.get("volume btc", lower.get("volume", None))

    df["_close"] = pd.to_numeric(df[close_col], errors="coerce")
    df = df.dropna(subset=[date_col, "_close"]).copy()
    df = df.sort_values(date_col).reset_index(drop=True)

    ohlcv_rows = []
    for _, row in df.iterrows():
        # Prefer unix ms timestamp; fall back to date-derived
        if unix_col and unix_col in df.columns:
            raw_unix = pd.to_numeric(row[unix_col], errors="coerce")
            if pd.notna(raw_unix):
                raw_unix = int(raw_unix)
                ts = raw_unix if raw_unix > 10_000_000_000 else raw_unix * 1000
            else:
                ts = int(row[date_col].timestamp() * 1000)
        else:
            ts = int(row[date_col].timestamp() * 1000)

        o = float(pd.to_numeric(row.get(open_col, row["_close"]), errors="coerce") or row["_close"])
        h = float(pd.to_numeric(row.get(high_col, row["_close"]), errors="coerce") or row["_close"])
        lo = float(pd.to_numeric(row.get(low_col, row["_close"]), errors="coerce") or row["_close"])
        c = float(row["_close"])
        if vol_col and vol_col in df.columns:
            vol = float(pd.to_numeric(row[vol_col], errors="coerce") or 0.0)
        else:
            vol = 0.0
        ohlcv_rows.append((ts, o, h, lo, c, vol))

    prices = df["_close"].values.astype(np.float64)
    return df, prices, ohlcv_rows


# ---------------------------------------------------------------------------
# Strategy adapter for CPCV
# ---------------------------------------------------------------------------

def make_strategy_fn(strategy_name: str, ohlcv_rows: list):
    """Create a strategy_fn(train_data, test_data) -> (train_ret, test_ret).

    train_data / test_data are numpy arrays of indices into ohlcv_rows.
    We run a backtest on those index slices and return total_return_pct.
    """
    def strategy_fn(train_data: np.ndarray, test_data: np.ndarray):
        # train_data and test_data are arrays of PRICE VALUES (close prices)
        # We need to convert these to OHLCV using the corresponding indices
        # Since run_cpcv passes data[idx], we pass prices to the function,
        # but we need OHLCV. Use the ohlcv_rows directly by reconstructing
        # index positions.
        #
        # Implementation: build a simple buy-and-hold + strategy signal wrapper
        # using the paper_engine_v2 run_backtest on the sliced OHLCV.
        try:
            # train_data and test_data are price sub-arrays.
            # Locate their positions by matching to ohlcv_rows close prices.
            # More robust: pass ohlcv indices via a closure.
            train_ohlcv = [ohlcv_rows[i] for i in range(len(ohlcv_rows))
                           if ohlcv_rows[i][4] in set(train_data.tolist())]
            test_ohlcv = [ohlcv_rows[i] for i in range(len(ohlcv_rows))
                          if ohlcv_rows[i][4] in set(test_data.tolist())]
        except Exception:
            return 0.0, 0.0

        if len(train_ohlcv) < 30 or len(test_ohlcv) < 10:
            return 0.0, 0.0

        try:
            train_result = run_backtest(
                train_ohlcv, strategy_name,
                initial_cash=10_000.0, fee_rate=0.001, slippage_bps=5.0,
                symbol="BTCUSDT",
            )
            test_result = run_backtest(
                test_ohlcv, strategy_name,
                initial_cash=10_000.0, fee_rate=0.001, slippage_bps=5.0,
                symbol="BTCUSDT",
            )
            return train_result.total_return_pct, test_result.total_return_pct
        except Exception as e:
            return 0.0, 0.0

    return strategy_fn


def make_strategy_fn_indexed(strategy_name: str, ohlcv_rows: list):
    """Better version: use index-based slicing instead of price matching."""

    def strategy_fn(train_idx: np.ndarray, test_idx: np.ndarray):
        # train_idx and test_idx are arrays of PRICES from data[train_indices]
        # We need to map back to ohlcv indices. Since prices = close prices in
        # the same order as ohlcv_rows, we can use position directly.
        # Note: run_cpcv passes data[train_idx] so these are sub-arrays.
        # We need to pass the actual indices, not the values.
        # This function receives the result of data[idx], not idx itself.
        # So we can't recover indices from price values when there are duplicates.
        # We work around this by sorting ohlcv_rows by price and doing matching.
        # Better approach below using a shared reference dict.
        return 0.0, 0.0

    return strategy_fn


class _IndexedStrategy:
    """Wraps a strategy so CPCV receives integer indices (not price values)."""

    def __init__(self, strategy_name: str, ohlcv_rows: list):
        self._name = strategy_name
        self._ohlcv = ohlcv_rows

    def __call__(self, train_idx_as_prices: np.ndarray, test_idx_as_prices: np.ndarray):
        """This is called by run_cpcv with data[train_indices].

        Since data = price array, the values here are prices, not indices.
        We reconstruct the OHLCV slices by matching index positions.
        The ohlcv_rows are sorted ascending in time, same as the price array,
        so indices in the price array map 1:1 to ohlcv_rows positions.
        """
        # We can't reliably recover integer positions from price values alone
        # because prices can repeat. This is handled in the wrapper below.
        return 0.0, 0.0


class _IndexPassthrough:
    """Custom data object to pass integer indices through run_cpcv.

    Wraps a strategy_fn that expects (train_ohlcv, test_ohlcv).
    Uses a numpy array of indices as the 'data' argument to run_cpcv,
    so train_data = indices[train_mask] — i.e. the values ARE the indices.
    """

    def __init__(self, strategy_name: str, ohlcv_rows: list,
                 initial_cash: float = 10_000.0):
        self._name = strategy_name
        self._ohlcv = ohlcv_rows
        self._cash = initial_cash

    def __call__(self, train_data: np.ndarray, test_data: np.ndarray):
        """train_data and test_data are integer index arrays."""
        train_ohlcv = [self._ohlcv[int(i)] for i in train_data]
        test_ohlcv = [self._ohlcv[int(i)] for i in test_data]

        if len(train_ohlcv) < 30 or len(test_ohlcv) < 5:
            return 0.0, 0.0

        try:
            tr = run_backtest(
                train_ohlcv, self._name,
                initial_cash=self._cash, fee_rate=0.001, slippage_bps=5.0,
                symbol="BTCUSDT",
            )
            te = run_backtest(
                test_ohlcv, self._name,
                initial_cash=self._cash, fee_rate=0.001, slippage_bps=5.0,
                symbol="BTCUSDT",
            )
            return tr.total_return_pct, te.total_return_pct
        except Exception:
            return 0.0, 0.0


# ---------------------------------------------------------------------------
# PSR helper
# ---------------------------------------------------------------------------

def compute_psr(path_returns: list) -> PSRResult:
    """Compute PSR from CPCV path returns."""
    arr = np.array(path_returns, dtype=np.float64)
    return probabilistic_sharpe_ratio(arr, benchmark_sr=0.0)


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def _fmt(val: Any, decimals: int = 2) -> str:
    if isinstance(val, float):
        return f"{val:.{decimals}f}"
    return str(val)


def print_comparison_table(results: Dict[str, Dict]) -> None:
    headers = [
        "Strategy", "Paths", "Mean OOS%", "Std OOS%",
        "Sharpe(CPCV)", "P(loss)", "Degradation",
        "PSR", "MinBTL", "Overfitted?",
    ]
    col_widths = [14, 6, 10, 9, 13, 9, 12, 7, 7, 11]

    def _row(*vals):
        return " | ".join(str(v).ljust(w) for v, w in zip(vals, col_widths))

    sep = "-+-".join("-" * w for w in col_widths)
    print("\n" + "=" * len(sep))
    print("CPCV Results - BTCUSDT Daily")
    print("=" * len(sep))
    print(_row(*headers))
    print(sep)

    for strat, d in results.items():
        cpcv = d["cpcv"]
        psr = d["psr"]
        overfitted = "YES ***" if cpcv["is_overfitted"] else "no"
        print(_row(
            strat,
            cpcv["num_paths"],
            _fmt(cpcv["mean_return"]),
            _fmt(cpcv["std_return"]),
            _fmt(cpcv["sharpe_ratio"]),
            _fmt(cpcv["probability_of_loss"]),
            _fmt(cpcv["degradation_ratio"]),
            _fmt(psr["psr"]),
            psr["min_backtest_length"],
            overfitted,
        ))
    print("=" * len(sep))
    print()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    print(f"[{datetime.now():%H:%M:%S}] Loading BTCUSDT daily data…")
    df, prices, ohlcv_rows = load_btcusdt_daily()
    n = len(ohlcv_rows)
    print(f"  Loaded {n} daily candles")

    # Use integer index array as 'data' so strategy_fn receives index positions
    idx_array = np.arange(n)

    all_results: Dict[str, Dict] = {}

    for strategy_name in STRATEGIES:
        print(f"\n[{datetime.now():%H:%M:%S}] Running CPCV for {strategy_name!r}…")

        strategy_fn = _IndexPassthrough(strategy_name, ohlcv_rows)

        cpcv_result: CPCVResult = run_cpcv(
            idx_array,
            strategy_fn,
            **CPCV_CONFIG,
        )

        psr_result: PSRResult = compute_psr(cpcv_result.path_returns)

        print(f"  Paths: {cpcv_result.num_paths}  "
              f"Mean OOS: {cpcv_result.mean_return:+.2f}%  "
              f"Sharpe: {cpcv_result.sharpe_ratio:.3f}  "
              f"P(loss): {cpcv_result.probability_of_loss:.2f}  "
              f"Degradation: {cpcv_result.degradation_ratio:.2f}x  "
              f"Overfitted: {cpcv_result.is_overfitted}  "
              f"PSR: {psr_result.psr:.3f}")

        all_results[strategy_name] = {
            "cpcv": cpcv_result.to_dict(),
            "psr": psr_result.to_dict(),
        }

    # Print comparison table
    print_comparison_table(all_results)

    # Save JSON report
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now().isoformat(),
        "symbol": "BTCUSDT",
        "data_points": n,
        "cpcv_config": CPCV_CONFIG,
        "results": all_results,
    }
    REPORT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"Results saved to: {REPORT_PATH}")


if __name__ == "__main__":
    main()
