"""Automated market data updater — fetches BTCUSDT & ETHUSDT from Binance.

Usage
-----
Run directly (adds today's missing candles):
    python scripts/auto_update_data.py

Scheduled via Windows Task Scheduler:
    Action: python C:\_dev\repos\ai-agents\trader\scripts\auto_update_data.py
    Trigger: Daily at 00:05 (gives Binance time to close the 00:00 candle)

Logs written to: C:\\ai-data\\trader\\logs\\data_update.log
"""
from __future__ import annotations

import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Final, List, Optional

import pandas as pd
import requests

# ---------------------------------------------------------------------------
# Paths & constants
# ---------------------------------------------------------------------------

LOG_DIR: Final[Path] = Path(r"C:\ai-data\trader\logs")
DATA_DIR: Final[Path] = Path(r"C:\ai-data\trader\data")
LOG_FILE: Final[Path] = LOG_DIR / "data_update.log"

SYMBOLS: Final[List[str]] = ["BTCUSDT", "ETHUSDT"]
INTERVALS: Final[List[str]] = ["1d", "4h"]       # intervals to update
INTERVAL: Final[str] = "1d"                     # daily candles (legacy alias)
BINANCE_BASE: Final[str] = "https://api.binance.com"
KLINES_ENDPOINT: Final[str] = "/api/v3/klines"
REQUEST_LIMIT: Final[int] = 1000                 # Binance max per request
RETRY_ATTEMPTS: Final[int] = 3
RETRY_SLEEP_SEC: Final[float] = 5.0

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

def _setup_logging() -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("auto_update_data")
    logger.setLevel(logging.INFO)

    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-8s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # File handler (append)
    fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    # Console handler
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    return logger


logger = _setup_logging()

# ---------------------------------------------------------------------------
# Binance fetch helpers
# ---------------------------------------------------------------------------

def _fetch_klines(
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: Optional[int] = None,
) -> list:
    """Fetch raw klines from Binance REST API with retry logic.

    Returns list of raw kline lists (each row = 12 fields).
    """
    params = {
        "symbol": symbol,
        "interval": interval,
        "startTime": start_ms,
        "limit": REQUEST_LIMIT,
    }
    if end_ms is not None:
        params["endTime"] = end_ms

    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            resp = requests.get(
                BINANCE_BASE + KLINES_ENDPOINT,
                params=params,
                timeout=30,
            )
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as exc:
            logger.warning(
                "[%s] Attempt %d/%d failed: %s",
                symbol, attempt, RETRY_ATTEMPTS, exc,
            )
            if attempt < RETRY_ATTEMPTS:
                time.sleep(RETRY_SLEEP_SEC)
    raise RuntimeError(
        f"Failed to fetch klines for {symbol} after {RETRY_ATTEMPTS} attempts."
    )


def _klines_to_df(raw: list) -> pd.DataFrame:
    """Convert raw Binance kline list to a clean DataFrame."""
    cols = [
        "open_time", "open", "high", "low", "close", "volume",
        "close_time", "quote_volume", "num_trades",
        "taker_buy_base", "taker_buy_quote", "ignore",
    ]
    df = pd.DataFrame(raw, columns=cols)
    df["open_time"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    df = df.set_index("open_time")

    for col in ["open", "high", "low", "close", "volume", "quote_volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["num_trades"] = pd.to_numeric(df["num_trades"], errors="coerce").astype("Int64")

    return df[["open", "high", "low", "close", "volume", "quote_volume", "num_trades"]]


def _fetch_all_since(symbol: str, start_ms: int, interval: str = INTERVAL) -> pd.DataFrame:
    """Fetch all candles from `start_ms` to now in paginated batches."""
    all_frames: list[pd.DataFrame] = []
    current_start = start_ms
    now_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)

    while current_start < now_ms:
        raw = _fetch_klines(symbol, interval, current_start)
        if not raw:
            break

        batch = _klines_to_df(raw)
        all_frames.append(batch)

        # Advance past the last returned candle
        last_ms = int(raw[-1][0])
        if last_ms <= current_start:
            break  # no progress — safety guard
        current_start = last_ms + 1

        # Respect rate limits
        time.sleep(0.2)

    if not all_frames:
        return pd.DataFrame()

    combined = pd.concat(all_frames)
    combined = combined[~combined.index.duplicated(keep="last")]
    return combined.sort_index()


# ---------------------------------------------------------------------------
# Storage helpers
# ---------------------------------------------------------------------------

def _parquet_path(symbol: str, interval: str = INTERVAL) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR / f"{symbol.lower()}_{interval}.parquet"


def _load_existing(symbol: str, interval: str = INTERVAL) -> pd.DataFrame:
    path = _parquet_path(symbol, interval)
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_parquet(path)
    except Exception as exc:
        logger.warning("[%s/%s] Failed to read existing parquet (%s). Starting fresh.", symbol, interval, exc)
        return pd.DataFrame()


def _save(df: pd.DataFrame, symbol: str, interval: str = INTERVAL) -> None:
    path = _parquet_path(symbol, interval)
    df.to_parquet(path, compression="snappy")
    logger.info("[%s/%s] Saved %d rows → %s", symbol, interval, len(df), path)


# ---------------------------------------------------------------------------
# Main update logic
# ---------------------------------------------------------------------------

BINANCE_START_DATE: Final[str] = "2017-08-17"  # earliest BTCUSDT data


def update_symbol(symbol: str, interval: str = INTERVAL) -> dict:
    """Download any missing candles for `symbol`/`interval` and persist to parquet.

    Returns a summary dict with keys: symbol, interval, rows_before, rows_added,
    rows_after, latest_date, status.
    """
    logger.info("[%s/%s] Starting update …", symbol, interval)
    existing = _load_existing(symbol, interval)
    rows_before = len(existing)

    if existing.empty:
        # Full history fetch from Binance launch date
        start_ms = int(
            pd.Timestamp(BINANCE_START_DATE, tz="UTC").timestamp() * 1000
        )
        logger.info("[%s/%s] No existing data. Fetching full history from %s.", symbol, interval, BINANCE_START_DATE)
    else:
        # Incremental: start one candle-width after the last stored candle
        last_ts = existing.index.max()
        start_ms = int((last_ts + pd.Timedelta(hours=4 if interval == "4h" else 24)).timestamp() * 1000)
        logger.info(
            "[%s/%s] Existing data up to %s. Fetching from %s.",
            symbol,
            interval,
            last_ts,
            pd.Timestamp(start_ms, unit="ms", tz="UTC"),
        )

    new_data = _fetch_all_since(symbol, start_ms, interval)

    if new_data.empty:
        logger.info("[%s/%s] Already up to date.", symbol, interval)
        latest = existing.index.max() if not existing.empty else None
        return {
            "symbol": symbol,
            "interval": interval,
            "rows_before": rows_before,
            "rows_added": 0,
            "rows_after": rows_before,
            "latest_date": str(latest) if latest else "N/A",
            "status": "up_to_date",
        }

    if existing.empty:
        merged = new_data
    else:
        merged = pd.concat([existing, new_data])
        merged = merged[~merged.index.duplicated(keep="last")]
        merged = merged.sort_index()

    _save(merged, symbol, interval)
    rows_added = len(merged) - rows_before
    latest_date = merged.index.max()

    logger.info(
        "[%s/%s] Done. Added %d new rows. Total %d rows. Latest: %s",
        symbol, interval, rows_added, len(merged), latest_date,
    )
    return {
        "symbol": symbol,
        "interval": interval,
        "rows_before": rows_before,
        "rows_added": rows_added,
        "rows_after": len(merged),
        "latest_date": str(latest_date),
        "status": "updated",
    }


def run_all_updates() -> None:
    """Update all configured symbols and intervals and log a summary."""
    logger.info("=" * 60)
    logger.info("Auto-update started at %s", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    logger.info("Symbols: %s | Intervals: %s", ", ".join(SYMBOLS), ", ".join(INTERVALS))

    results = []
    errors = []

    for symbol in SYMBOLS:
        for interval in INTERVALS:
            try:
                summary = update_symbol(symbol, interval)
                results.append(summary)
            except Exception as exc:
                logger.error("[%s/%s] Update FAILED: %s", symbol, interval, exc, exc_info=True)
                errors.append({"symbol": symbol, "interval": interval, "error": str(exc)})

    # Summary table
    logger.info("-" * 60)
    logger.info("%-12s %-6s %-10s %-10s %-10s %-25s %-12s", "Symbol", "Intv", "Before", "Added", "After", "Latest", "Status")
    for r in results:
        logger.info(
            "%-12s %-6s %-10d %-10d %-10d %-25s %-12s",
            r["symbol"], r.get("interval", "1d"), r["rows_before"], r["rows_added"],
            r["rows_after"], r["latest_date"], r["status"],
        )
    for e in errors:
        logger.error("%-12s %-6s ERROR: %s", e["symbol"], e.get("interval", "?"), e["error"])

    logger.info("Auto-update finished. %d OK, %d error(s).", len(results), len(errors))
    logger.info("=" * 60)

    if errors:
        sys.exit(1)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    run_all_updates()
