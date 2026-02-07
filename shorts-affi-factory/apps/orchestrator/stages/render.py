"""Render stage – builds render plan and optionally generates video."""

import json
import shutil
import subprocess
import sys
import wave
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
# Audio duration helpers
# ---------------------------------------------------------------------------

def _wav_duration(path: Path) -> float:
    """Get WAV duration via ffprobe if available, else stdlib wave."""
    if shutil.which("ffprobe"):
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                return float(proc.stdout.strip())
            except ValueError:
                pass
    # Fallback: stdlib wave
    with wave.open(str(path), "rb") as wf:
        return wf.getnframes() / wf.getframerate()


def _retime_entries(
    entries: list[dict], total_duration: float
) -> list[dict]:
    """Redistribute subtitle timings proportionally by text length."""
    if not entries:
        return []
    total_len = sum(len(e["text"]) for e in entries)
    if total_len == 0:
        per = total_duration / len(entries)
        return [
            {"start": i * per, "end": (i + 1) * per, "text": e["text"]}
            for i, e in enumerate(entries)
        ]
    cursor = 0.0
    result = []
    for e in entries:
        share = (len(e["text"]) / total_len) * total_duration
        result.append({"start": cursor, "end": cursor + share, "text": e["text"]})
        cursor += share
    return result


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


def _drawtext_filters(
    title: str, entries: list[dict], font_prefix: str
) -> str:
    """Build drawtext filter chain: static title + timed subtitles."""
    filters = [
        f"drawtext={font_prefix}text='{_esc(title)}'"
        f":fontcolor=white:fontsize=48:x=(w-text_w)/2:y=150",
    ]
    for e in entries:
        filters.append(
            f"drawtext={font_prefix}text='{_esc(e['text'])}'"
            f":fontcolor=yellow:fontsize=36"
            f":x=(w-text_w)/2:y=h-300"
            f":enable='between(t,{e['start']:.2f},{e['end']:.2f})'"
        )
    return ",".join(filters)


def _build_v0_cmd(
    title: str,
    srt_path: Path,
    output_path: Path,
) -> tuple[list[str], float, bool]:
    """Build ffmpeg command for v0 (silent audio). Returns (cmd, duration, audio_muxed)."""
    entries = _parse_srt(srt_path)
    duration = max(e["end"] for e in entries) if entries else 6.0

    w, h, fps = DEFAULTS["width"], DEFAULTS["height"], DEFAULTS["fps"]
    vf = _drawtext_filters(title, entries, _font_opt())

    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:d={duration}:r={fps}",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
        "-vf", vf,
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac",
        "-shortest", "-t", str(duration),
        str(output_path),
    ]
    return cmd, duration, False


def _build_v1_cmd(
    title: str,
    srt_path: Path,
    wav_path: Path,
    output_path: Path,
) -> tuple[list[str], float, bool]:
    """Build ffmpeg command for v1 (real audio + retimed captions).
    Returns (cmd, duration, audio_muxed)."""
    audio_duration = _wav_duration(wav_path)
    entries = _retime_entries(_parse_srt(srt_path), audio_duration)

    w, h, fps = DEFAULTS["width"], DEFAULTS["height"], DEFAULTS["fps"]
    vf = _drawtext_filters(title, entries, _font_opt())

    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i",
        f"color=c=black:s={w}x{h}:d={audio_duration}:r={fps}",
        "-i", str(wav_path),
        "-vf", vf,
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac",
        "-shortest", "-t", str(audio_duration),
        str(output_path),
    ]
    return cmd, audio_duration, True


# ---------------------------------------------------------------------------
# Per-variant renderer
# ---------------------------------------------------------------------------

def _render_one(variant_plan: dict, title: str, mode: str) -> dict:
    """Run ffmpeg for a single variant; return result dict."""
    srt_path = Path(variant_plan["inputs"]["captions_srt"])
    output_path = Path(variant_plan["outputs"]["video"])
    output_path.parent.mkdir(parents=True, exist_ok=True)

    wav_path = Path(variant_plan["inputs"].get(
        "voiceover_wav",
        srt_path.parent / "voiceover.wav",
    ))

    # v1 with audio available → mux real audio + retimed captions
    # v1 without audio or v0 → silent audio
    if mode == "v1" and wav_path.exists():
        cmd, duration, audio_muxed = _build_v1_cmd(
            title, srt_path, wav_path, output_path,
        )
    else:
        cmd, duration, audio_muxed = _build_v0_cmd(
            title, srt_path, output_path,
        )

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        snippet = (proc.stderr or "unknown error")[-500:]
        return {
            "id": variant_plan["id"],
            "status": "error",
            "audio_muxed": False,
            "error": snippet,
        }

    return {
        "id": variant_plan["id"],
        "video": str(output_path),
        "duration_s": duration,
        "audio_muxed": audio_muxed,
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
                "voiceover_wav": f"{ad}/voiceover.wav",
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

    # --- mode v0/v1: actually generate mp4 ---
    if not shutil.which("ffmpeg"):
        result = {
            "stage": "render",
            "mode": mode,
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
        rendered.append(_render_one(pv, title_map.get(pv["id"], ""), mode))

    result = {
        "stage": "render",
        "mode": mode,
        "dry_run": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "ffmpeg_available": True,
        "defaults": DEFAULTS,
        "variants": rendered,
    }
    RESULT_FILE.write_text(json.dumps(result, indent=2))

    ok = sum(1 for r in rendered if r["status"] == "rendered")
    print(f"render_{mode} complete: {ok}/{len(rendered)} variants rendered")
    print(f"result written to {RESULT_FILE}")
    return RESULT_FILE
