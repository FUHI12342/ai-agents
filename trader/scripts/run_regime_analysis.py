"""Regime analysis script.

Loads BTCUSDT and ETHUSDT daily data, detects the current market regime
using the HMM-based RegimeDetector, and saves a JSON report to
C:/ai-data/trader/reports/regime_analysis.json.

Usage
-----
    cd C:/_dev/repos/ai-agents
    python -m trader.scripts.run_regime_analysis
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Path bootstrap (allows running as a script or as a module)
# ---------------------------------------------------------------------------
_REPO_ROOT = Path(__file__).resolve().parents[2]  # …/ai-agents
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from trader.strategies.regime_detector import RegimeDetector, MarketRegime  # noqa: E402

DATA_DIR = Path(r"C:\ai-data\trader\data")
REPORTS_DIR = Path(r"C:\ai-data\trader\reports")

# Binance daily CSV files (produced by data updater)
SYMBOL_FILES = {
    "BTCUSDT": DATA_DIR / "Binance_BTCUSDT_d.csv",
    "ETHUSDT": DATA_DIR / "Binance_ETHUSDT_d.csv",
}

# Fallback to the plain CSV if the Binance-prefixed file doesn't exist
SYMBOL_FALLBACKS = {
    "BTCUSDT": DATA_DIR / "BTCUSDT.csv",
    "ETHUSDT": DATA_DIR / "ETHUSDT.csv",
}


# ---------------------------------------------------------------------------
# Data loading helpers
# ---------------------------------------------------------------------------

def _load_closes(symbol: str) -> tuple[np.ndarray, pd.DataFrame]:
    """Load closing prices for ``symbol``.

    Returns
    -------
    (closes_array, raw_dataframe)
    """
    primary = SYMBOL_FILES[symbol]
    fallback = SYMBOL_FALLBACKS[symbol]

    if primary.exists():
        path = primary
    elif fallback.exists():
        path = fallback
    else:
        raise FileNotFoundError(
            f"No data file found for {symbol}. "
            f"Checked: {primary}, {fallback}"
        )

    # CryptoDataDownload CSVs have a URL line before the actual header.
    # Detect and skip it automatically.
    with open(path, encoding="utf-8") as fh:
        first_line = fh.readline().strip()
    skip_rows = 1 if first_line.lower().startswith("http") else 0

    df = pd.read_csv(path, skiprows=skip_rows)

    # Normalise column names (different sources use different conventions)
    df.columns = [c.strip().lower() for c in df.columns]

    # Detect close column
    close_col = None
    for candidate in ("close", "close btc", "close eth", "close usdt"):
        if candidate in df.columns:
            close_col = candidate
            break
    if close_col is None:
        raise KeyError(
            f"Cannot find 'close' column in {path}. Columns: {list(df.columns)}"
        )

    # Detect timestamp / date column for sorting
    date_col = None
    for candidate in ("date", "timestamp", "unix", "open time"):
        if candidate in df.columns:
            date_col = candidate
            break

    if date_col:
        # Unix ms timestamps are numeric; dates are strings
        if pd.api.types.is_numeric_dtype(df[date_col]):
            df = df.sort_values(date_col, ascending=True)
        else:
            df[date_col] = pd.to_datetime(df[date_col], utc=True, errors="coerce")
            df = df.sort_values(date_col, ascending=True)

    closes = df[close_col].dropna().astype(float).values
    return closes, df


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------

def analyse_symbol(symbol: str) -> dict:
    """Run regime analysis for one symbol and return a result dict."""
    print(f"\n{'=' * 50}")
    print(f"  Analysing {symbol}")
    print(f"{'=' * 50}")

    closes, df = _load_closes(symbol)
    n_bars = len(closes)
    print(f"  Loaded {n_bars} daily bars")
    print(f"  Price range: ${closes.min():,.2f} to ${closes.max():,.2f}")
    print(f"  Latest close: ${closes[-1]:,.2f}")

    if n_bars < 60:
        print(f"  [WARN] Not enough data for HMM (need ≥60, got {n_bars})")
        return {
            "symbol": symbol,
            "error": f"insufficient data: {n_bars} bars",
            "n_bars": n_bars,
        }

    # Fit on last 2 years of data (≈504 bars) for stability
    fit_window = min(n_bars, 504)
    fit_closes = closes[-fit_window:]

    detector = RegimeDetector(n_regimes=3, lookback=fit_window)
    print(f"  Fitting HMM on last {len(fit_closes)} bars ...")
    detector.fit(fit_closes)

    # Detect on recent 252 bars
    detect_window = min(len(fit_closes), 252)
    detect_closes = fit_closes[-detect_window:]
    print(f"  Detecting regime on last {detect_window} bars ...")
    regime_state = detector.detect(detect_closes)

    # Pretty-print results
    print(f"\n  Current Regime  : {regime_state.regime_name}")
    print(f"  Confidence      : {regime_state.regime_probability:.1%}")
    print(f"  Duration        : {regime_state.regime_duration} bars")
    print(f"  All Probabilities:")
    for name, prob in sorted(
        regime_state.all_probabilities.items(), key=lambda x: -x[1]
    ):
        bar = "#" * int(prob * 30)
        print(f"    {name:8s}: {prob:.1%}  {bar}")
    print(f"\n  Annualised Stats by Regime:")
    for rname in ("BULL", "BEAR", "SIDEWAYS"):
        ret = regime_state.mean_return_by_regime.get(rname, float("nan"))
        vol = regime_state.volatility_by_regime.get(rname, float("nan"))
        print(f"    {rname:8s}: return={ret:+.1%}  vol={vol:.1%}")

    # Strategy recommendation based on regime
    recommendations = {
        "BULL": "Increase ATR Breakout + MACD/RSI weights; reduce mean-reversion",
        "BEAR": "Reduce all positions; prefer cash; conservative mode",
        "SIDEWAYS": "Increase BB+RSI+ADX weight; mean-reversion strategies favoured",
        "UNKNOWN": "Insufficient confidence; use equal weights",
    }
    rec = recommendations.get(regime_state.regime_name, "N/A")
    print(f"\n  Strategy Recommendation: {rec}")

    return {
        "symbol": symbol,
        "n_bars_total": int(n_bars),
        "n_bars_fit": int(len(fit_closes)),
        "n_bars_detect": int(detect_window),
        "latest_close": float(closes[-1]),
        "regime": regime_state.to_dict(),
        "strategy_recommendation": rec,
    }


def main() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    results = {
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "symbols": {},
    }

    errors = []
    for symbol in SYMBOL_FILES:
        try:
            result = analyse_symbol(symbol)
            results["symbols"][symbol] = result
        except Exception as exc:  # noqa: BLE001
            print(f"  [ERROR] {symbol}: {exc}")
            results["symbols"][symbol] = {
                "symbol": symbol,
                "error": str(exc),
            }
            errors.append((symbol, exc))

    # Save JSON report
    report_path = REPORTS_DIR / "regime_analysis.json"
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2, ensure_ascii=False)

    print(f"\n{'=' * 50}")
    print(f"  Report saved to: {report_path}")
    print(f"{'=' * 50}\n")

    if errors:
        print(f"[WARN] Errors encountered for: {[s for s, _ in errors]}")
        sys.exit(1)


if __name__ == "__main__":
    main()
