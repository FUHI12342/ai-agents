"""Run portfolio optimization on real BTC/ETH data and save results.

Loads Binance daily OHLCV data, computes daily returns, then runs all four
optimization methods. Results are printed to stdout and saved as JSON.
"""
from __future__ import annotations
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

# Resolve imports from the project root regardless of how the script is invoked
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from portfolio.optimizer import PortfolioOptimizer
from portfolio.correlation import analyze_correlation

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
DATA_DIR = Path("C:/ai-data/trader/data")
REPORT_DIR = Path("C:/ai-data/trader/reports")
REPORT_PATH = REPORT_DIR / "portfolio_optimization.json"

BTC_FILE = DATA_DIR / "Binance_BTCUSDT_d.csv"
ETH_FILE = DATA_DIR / "Binance_ETHUSDT_d.csv"

LOOKBACK_DAYS = 365  # 1 year of daily data
RISK_FREE_RATE = 0.045  # ~4.5% annual risk-free rate (US T-bill, 2024)


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def load_prices(path: Path) -> pd.Series:
    """Load daily close prices from a CryptoDataDownload CSV."""
    df = pd.read_csv(path, skiprows=1)  # skip the URL header row
    df["Date"] = pd.to_datetime(df["Date"])
    df = df.sort_values("Date").set_index("Date")
    return df["Close"].rename(path.stem.split("_")[1])  # e.g. "BTCUSDT"


def build_returns(lookback: int = LOOKBACK_DAYS) -> pd.DataFrame:
    """Build a returns DataFrame for BTC and ETH over the lookback window."""
    btc = load_prices(BTC_FILE)
    eth = load_prices(ETH_FILE)

    prices = pd.concat([btc, eth], axis=1).dropna()
    prices = prices.iloc[-lookback - 1:]  # +1 so pct_change gives `lookback` rows

    returns = prices.pct_change().dropna()
    print(f"Loaded {len(returns)} days of returns "
          f"({returns.index[0].date()} → {returns.index[-1].date()})")
    print(f"Assets: {list(returns.columns)}\n")
    return returns


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    returns = build_returns()
    optimizer = PortfolioOptimizer(risk_free_rate=RISK_FREE_RATE, frequency=365)

    results: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lookback_days": LOOKBACK_DAYS,
        "risk_free_rate": RISK_FREE_RATE,
        "assets": list(returns.columns),
        "date_range": {
            "start": str(returns.index[0].date()),
            "end": str(returns.index[-1].date()),
        },
        "optimization_methods": {},
        "correlation": {},
    }

    # --- Run all optimization methods ---
    methods = [
        ("max_sharpe", {}),
        ("min_volatility", {}),
        ("risk_parity", {}),
        (
            "black_litterman",
            {
                "strategy_views": {
                    "BTCUSDT": 0.40,  # Bullish BTC view: +40% annual
                    "ETHUSDT": 0.25,  # Moderate ETH view: +25% annual
                }
            },
        ),
    ]

    for method_name, kwargs in methods:
        print(f"{'='*55}")
        print(f"Method: {method_name.upper()}")
        print(f"{'='*55}")
        try:
            alloc = optimizer.optimize(returns, method=method_name, **kwargs)
            d = alloc.to_dict()
            results["optimization_methods"][method_name] = d

            print(f"  Weights:")
            for sym, w in alloc.weights.items():
                print(f"    {sym:>10}: {w*100:6.2f}%")
            print(f"  Cash:       {alloc.cash_weight*100:6.2f}%")
            print(f"  Exp. Return:{alloc.expected_return*100:7.2f}% / year")
            print(f"  Exp. Vol:   {alloc.expected_volatility*100:7.2f}% / year")
            print(f"  Sharpe:     {alloc.sharpe_ratio:.4f}")
            print()
        except Exception as exc:
            print(f"  ERROR: {exc}\n")
            results["optimization_methods"][method_name] = {"error": str(exc)}

    # --- Correlation analysis ---
    print(f"{'='*55}")
    print("CORRELATION ANALYSIS (60-day rolling)")
    print(f"{'='*55}")
    for window in (30, 60, 180):
        corr = analyze_correlation(returns, window=window, crisis_threshold=0.85)
        label = f"window_{window}d"
        results["correlation"][label] = corr.to_dict()
        avg = corr.avg_correlation
        crisis = "[CRISIS]" if corr.is_crisis_mode else "normal"
        print(f"  Window {window:3d}d | avg_corr={avg:.4f} | {crisis}")
        print(f"           max pair: {corr.max_correlation_pair}")
        print(f"           min pair: {corr.min_correlation_pair}")
    print()

    # --- Summary comparison ---
    print(f"{'='*55}")
    print("SUMMARY COMPARISON")
    print(f"{'='*55}")
    print(f"{'Method':<20} {'Return':>10} {'Vol':>10} {'Sharpe':>10}")
    print("-" * 55)
    for name, res in results["optimization_methods"].items():
        if "error" not in res:
            print(
                f"{name:<20} "
                f"{res['expected_return']*100:>9.2f}% "
                f"{res['expected_volatility']*100:>9.2f}% "
                f"{res['sharpe_ratio']:>10.4f}"
            )

    # --- Save JSON ---
    REPORT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nReport saved: {REPORT_PATH}")


if __name__ == "__main__":
    main()
