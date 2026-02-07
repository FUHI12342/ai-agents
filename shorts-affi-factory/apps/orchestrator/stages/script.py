"""Script stage – generates short-form video scripts from trends."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

TRENDS_FILE = Path("data/out/trends.json")
OUT_DIR = Path("data/out")
SCRIPT_FILE = OUT_DIR / "script.json"


def run_script(
    *, dry_run: bool, platform: str = "both", lang: str = "ja"
) -> Path:
    if not dry_run:
        raise NotImplementedError("Live script generation is not implemented yet")

    if not TRENDS_FILE.exists():
        print(
            f"Error: {TRENDS_FILE} not found. "
            "Run the trends stage first:\n"
            "  python -m apps.orchestrator.main --stage trends --dry-run",
            file=sys.stderr,
        )
        sys.exit(1)

    trends = json.loads(TRENDS_FILE.read_text())
    source_trends = trends.get("trends", [])[:3]

    variants = []
    for i, trend in enumerate(source_trends, start=1):
        topic = trend["topic"]
        variants.append(
            {
                "id": f"v{i}",
                "title": f"Short about {topic}",
                "hook": f"Did you know about {topic}?",
                "voiceover": [
                    f"Today we talk about {topic}.",
                    f"Here is what you need to know.",
                    f"Try it and see the difference!",
                ],
                "on_screen_text": [topic, f"#{topic.replace(' ', '')}"],
                "hashtags": [
                    f"#{topic.replace(' ', '')}",
                    "#shorts",
                    "#affiliate",
                ],
                "cta": "Link in bio!",
            }
        )

    payload = {
        "stage": "script",
        "dry_run": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "platform": platform,
        "lang": lang,
        "source_trends": source_trends,
        "variants": variants,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SCRIPT_FILE.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    print(f"script metadata written to {SCRIPT_FILE}")
    return SCRIPT_FILE
