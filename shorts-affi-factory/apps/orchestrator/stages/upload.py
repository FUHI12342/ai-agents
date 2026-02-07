"""Upload stage – publishes a short to the target platform."""

import json
from datetime import datetime, timezone
from pathlib import Path

OUT_DIR = Path("data/out")
METADATA_FILE = OUT_DIR / "upload_metadata.json"


def run_upload(*, dry_run: bool) -> Path:
    if not dry_run:
        raise NotImplementedError("Live upload is not implemented yet")

    metadata = {
        "stage": "upload",
        "dry_run": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending",
        "inputs": {
            "trends": "data/out/trends.json",
            "script": "data/out/script.json",
            "assets_index": "data/out/assets_index.json",
            "tts_index": "data/out/tts_index.json",
            "render_plan": "data/out/render_plan.json",
            "render_result": "data/out/render_result.json",
        },
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    METADATA_FILE.write_text(json.dumps(metadata, indent=2))
    print(f"dry-run metadata written to {METADATA_FILE}")
    return METADATA_FILE
