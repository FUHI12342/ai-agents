"""Trends stage – fetches trending topics for short generation."""

import json
from datetime import datetime, timezone
from pathlib import Path

OUT_DIR = Path("data/out")
TRENDS_FILE = OUT_DIR / "trends.json"


def run_trends(*, dry_run: bool) -> Path:
    if not dry_run:
        raise NotImplementedError("Live trends fetch is not implemented yet")

    trends = [
        {"topic": "AI productivity hacks", "score": 92},
        {"topic": "budget travel tips", "score": 87},
        {"topic": "home workout routines", "score": 78},
    ]

    metadata = {
        "stage": "trends",
        "dry_run": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "trends": trends,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    TRENDS_FILE.write_text(json.dumps(metadata, indent=2))
    print(f"trends metadata written to {TRENDS_FILE}")
    return TRENDS_FILE
