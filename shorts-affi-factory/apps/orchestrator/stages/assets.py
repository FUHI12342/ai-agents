"""Assets stage – generates asset files for each script variant."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_FILE = Path("data/out/script.json")
ASSETS_DIR = Path("data/out/assets")
INDEX_FILE = Path("data/out/assets_index.json")


def _build_srt(lines: list[str], seconds_per_line: int = 2) -> str:
    """Build a simple SRT string with fixed duration per line."""
    blocks = []
    for i, line in enumerate(lines):
        start = i * seconds_per_line
        end = start + seconds_per_line
        start_ts = f"00:00:{start:02d},000"
        end_ts = f"00:00:{end:02d},000"
        blocks.append(f"{i + 1}\n{start_ts} --> {end_ts}\n{line}")
    return "\n\n".join(blocks) + "\n"


def run_assets(
    *, dry_run: bool, platform: str = "both", lang: str = "ja"
) -> Path:
    if not dry_run:
        raise NotImplementedError("Live assets generation is not implemented yet")

    if not SCRIPT_FILE.exists():
        print(
            f"Error: {SCRIPT_FILE} not found. "
            "Run the script stage first:\n"
            "  python -m apps.orchestrator.main --stage script --dry-run",
            file=sys.stderr,
        )
        sys.exit(1)

    script_data = json.loads(SCRIPT_FILE.read_text())
    variants = script_data.get("variants", [])
    script_created_at = script_data.get("created_at", "")

    index_entries = []

    for variant in variants:
        vid = variant["id"]
        var_dir = ASSETS_DIR / vid
        var_dir.mkdir(parents=True, exist_ok=True)

        # voiceover.txt
        vo_path = var_dir / "voiceover.txt"
        vo_path.write_text("\n".join(variant.get("voiceover", [])) + "\n")

        # captions.srt
        srt_path = var_dir / "captions.srt"
        srt_path.write_text(_build_srt(variant.get("voiceover", [])))

        # on_screen_text.txt
        ost_path = var_dir / "on_screen_text.txt"
        ost_path.write_text("\n".join(variant.get("on_screen_text", [])) + "\n")

        # hashtags.txt
        ht_path = var_dir / "hashtags.txt"
        ht_path.write_text("\n".join(variant.get("hashtags", [])) + "\n")

        # meta.json
        file_paths = {
            "voiceover": str(vo_path),
            "captions": str(srt_path),
            "on_screen_text": str(ost_path),
            "hashtags": str(ht_path),
        }
        meta = {
            "id": vid,
            "title": variant.get("title", ""),
            "hook": variant.get("hook", ""),
            "cta": variant.get("cta", ""),
            "platform": platform,
            "lang": lang,
            "source_script_created_at": script_created_at,
            "files": file_paths,
        }
        meta_path = var_dir / "meta.json"
        meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))

        index_entries.append({
            "id": vid,
            "title": variant.get("title", ""),
            "dir": str(var_dir),
            "files": file_paths,
        })

    index_payload = {
        "stage": "assets",
        "dry_run": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "variant_count": len(index_entries),
        "variants": index_entries,
    }
    INDEX_FILE.parent.mkdir(parents=True, exist_ok=True)
    INDEX_FILE.write_text(json.dumps(index_payload, indent=2, ensure_ascii=False))

    print(f"assets written to {ASSETS_DIR} ({len(variants)} variants)")
    return INDEX_FILE
