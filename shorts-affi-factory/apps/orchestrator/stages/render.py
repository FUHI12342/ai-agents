"""Render stage – builds render plan and optionally generates video."""

import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ASSETS_INDEX = Path("data/out/assets_index.json")
RENDERS_DIR = Path("data/out/renders")
PLAN_FILE = Path("data/out/render_plan.json")
RESULT_FILE = Path("data/out/render_result.json")

DEFAULTS = {
    "aspect_ratio": "9:16",
    "width": 1080,
    "height": 1920,
    "fps": 30,
}


# ---------------------------------------------------------------------------
# SRT helpers
# ---------------------------------------------------------------------------

def _srt_time_to_seconds(ts: str) -> float:
    """Convert SRT timestamp '00:00:02,000' to float seconds."""
    h, m, rest = ts.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)


def _parse_srt(path: Path) -> list[dict]:
    """Parse SRT into list of {'start': float, 'end': float, 'text': str}."""
    entries: list[dict] = []
    for block in path.read_text(encoding="utf-8").strip().split("\n\n"):
        lines = block.strip().splitlines()
        if len(lines) < 3:
            continue
        start_s, end_s = lines[1].split(" --> ")
        entries.append({
            "start": _srt_time_to_seconds(start_s.strip()),
            "end": _srt_time_to_seconds(end_s.strip()),
            "text": " ".join(lines[2:]),
        })
    return entries


# ---------------------------------------------------------------------------
# ffmpeg helpers
# ---------------------------------------------------------------------------

_FONT_CANDIDATES = [
    Path("C:/Windows/Fonts/arial.ttf"),
    Path("C:/Windows/Fonts/consola.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/usr/share/fonts/truetype/freefont/FreeSans.ttf"),
    Path("/System/Library/Fonts/Helvetica.ttc"),
]


def _find_font() -> Path | None:
    for p in _FONT_CANDIDATES:
        if p.exists():
            return p
    return None


def _esc(text: str) -> str:
    """Escape text for ffmpeg drawtext value (inside single-quotes)."""
    return text.replace("'", "\u2019").replace(":", "\\:").replace(";", "\\;")


def _font_opt() -> str:
    """Return 'fontfile=...:' prefix for drawtext, or '' if no font found."""
    font = _find_font()
    if font is None:
        return ""
    escaped = str(font).replace("\\", "/").replace(":", "\\:")
    return f"fontfile='{escaped}':"


def _build_v0_cmd(
    title: str,
    srt_path: Path,
    output_path: Path,
) -> tuple[list[str], float]:
    """Build ffmpeg command list and total duration for one variant."""
    entries = _parse_srt(srt_path)
    duration = max(e["end"] for e in entries) if entries else 6.0

    w, h, fps = DEFAULTS["width"], DEFAULTS["height"], DEFAULTS["fps"]
    fo = _font_opt()

    # Static title near top
    filters = [
        f"drawtext={fo}text='{_esc(title)}'"
        f":fontcolor=white:fontsize=48:x=(w-text_w)/2:y=150",
    ]
    # Timed subtitle lines near bottom
    for e in entries:
        filters.append(
            f"drawtext={fo}text='{_esc(e['text'])}'"
            f":fontcolor=yellow:fontsize=36"
            f":x=(w-text_w)/2:y=h-300"
            f":enable='between(t,{e['start']:.2f},{e['end']:.2f})'"
        )

    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:d={duration}:r={fps}",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
        "-vf", ",".join(filters),
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac",
        "-shortest", "-t", str(duration),
        str(output_path),
    ]
    return cmd, duration


def _render_one(variant_plan: dict, title: str) -> dict:
    """Run ffmpeg for a single variant; return result dict."""
    srt_path = Path(variant_plan["inputs"]["captions_srt"])
    output_path = Path(variant_plan["outputs"]["video"])
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd, duration = _build_v0_cmd(title, srt_path, output_path)

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        snippet = (proc.stderr or "unknown error")[-500:]
        return {
            "id": variant_plan["id"],
            "status": "error",
            "error": snippet,
        }

    return {
        "id": variant_plan["id"],
        "video": str(output_path),
        "duration_s": duration,
        "status": "rendered",
    }


# ---------------------------------------------------------------------------
# Plan builder (shared by all modes)
# ---------------------------------------------------------------------------

def _build_plan(variants: list[dict], platform: str) -> dict:
    plan_variants = []
    for v in variants:
        vid = v["id"]
        ad = f"data/out/assets/{vid}"
        plan_variants.append({
            "id": vid,
            "inputs": {
                "voiceover": f"{ad}/voiceover.txt",
                "captions_srt": f"{ad}/captions.srt",
                "on_screen_text": f"{ad}/on_screen_text.txt",
            },
            "outputs": {"video": f"data/out/renders/{vid}.mp4"},
        })
    return {
        "stage": "render",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "platform": platform,
        "defaults": DEFAULTS,
        "variants": plan_variants,
    }


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def run_render(
    *, dry_run: bool, platform: str = "both", mode: str = "plan"
) -> Path:
    if not ASSETS_INDEX.exists():
        print(
            f"Error: {ASSETS_INDEX} not found. "
            "Run the assets stage first:\n"
            "  python -m apps.orchestrator.main --stage assets --dry-run",
            file=sys.stderr,
        )
        sys.exit(1)

    index_data = json.loads(ASSETS_INDEX.read_text())
    variants = index_data.get("variants", [])

    RENDERS_DIR.mkdir(parents=True, exist_ok=True)

    # Always write the plan first
    plan = _build_plan(variants, platform)
    plan["dry_run"] = dry_run
    plan["mode"] = mode
    PLAN_FILE.write_text(json.dumps(plan, indent=2))

    # plan-only or dry-run: stop here
    if mode == "plan" or dry_run:
        print(f"render plan written to {PLAN_FILE}")
        return PLAN_FILE

    # --- mode v0: actually generate mp4 ---
    if not shutil.which("ffmpeg"):
        result = {
            "stage": "render",
            "mode": "v0",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "ffmpeg_available": False,
            "variants": [],
            "message": (
                "ffmpeg not found on PATH. Install it "
                "(https://ffmpeg.org/download.html) and re-run."
            ),
        }
        RESULT_FILE.write_text(json.dumps(result, indent=2))
        print(
            f"Warning: ffmpeg not found. Plan written to {PLAN_FILE}\n"
            f"Result (skipped) written to {RESULT_FILE}"
        )
        return RESULT_FILE

    title_map = {v["id"]: v.get("title", "") for v in variants}

    rendered = []
    for pv in plan["variants"]:
        rendered.append(_render_one(pv, title_map.get(pv["id"], "")))

    result = {
        "stage": "render",
        "mode": "v0",
        "dry_run": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "ffmpeg_available": True,
        "defaults": DEFAULTS,
        "variants": rendered,
    }
    RESULT_FILE.write_text(json.dumps(result, indent=2))

    ok = sum(1 for r in rendered if r["status"] == "rendered")
    print(f"render_v0 complete: {ok}/{len(rendered)} variants rendered")
    print(f"result written to {RESULT_FILE}")
    return RESULT_FILE
