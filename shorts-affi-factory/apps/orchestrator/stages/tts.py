"""TTS stage – generates voiceover audio (placeholder silent WAV)."""

import json
import struct
import sys
import wave
from datetime import datetime, timezone
from pathlib import Path

ASSETS_INDEX = Path("data/out/assets_index.json")
TTS_INDEX = Path("data/out/tts_index.json")

SAMPLE_RATE = 44100
CHANNELS = 1
SAMPLE_WIDTH = 2  # 16-bit PCM


# ---------------------------------------------------------------------------
# SRT helper (duplicated from render to avoid cross-stage imports)
# ---------------------------------------------------------------------------

def _srt_time_to_seconds(ts: str) -> float:
    h, m, rest = ts.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)


def _srt_duration(path: Path) -> float | None:
    """Return the last end-time in an SRT file, or None on failure."""
    try:
        last_end = 0.0
        for block in path.read_text(encoding="utf-8").strip().split("\n\n"):
            lines = block.strip().splitlines()
            if len(lines) < 3:
                continue
            _, end_s = lines[1].split(" --> ")
            last_end = _srt_time_to_seconds(end_s.strip())
        return last_end if last_end > 0 else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# WAV writer
# ---------------------------------------------------------------------------

def _write_silent_wav(path: Path, duration_s: float) -> None:
    """Write a silent mono 16-bit 44100 Hz WAV file."""
    n_frames = int(SAMPLE_RATE * duration_s)
    silence = struct.pack(f"<{n_frames}h", *([0] * n_frames))

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(silence)


# ---------------------------------------------------------------------------
# Duration heuristic
# ---------------------------------------------------------------------------

def _compute_duration(asset_dir: Path) -> float:
    """Derive audio duration from SRT or voiceover line count."""
    srt_path = asset_dir / "captions.srt"
    dur = _srt_duration(srt_path)
    if dur is not None:
        return dur

    vo_path = asset_dir / "voiceover.txt"
    if vo_path.exists():
        n_lines = len(
            [l for l in vo_path.read_text(encoding="utf-8").splitlines() if l.strip()]
        )
        return max(6.0, 2.0 * n_lines)

    return 6.0


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def run_tts(
    *, dry_run: bool, platform: str = "both", lang: str = "ja"
) -> Path:
    # Generating silent WAVs is local-only, so dry_run and non-dry-run
    # behave identically until a real TTS provider is wired in.
    _ = dry_run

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

    index_entries = []

    for v in variants:
        vid = v["id"]
        asset_dir = Path(f"data/out/assets/{vid}")
        asset_dir.mkdir(parents=True, exist_ok=True)

        duration = _compute_duration(asset_dir)
        wav_path = asset_dir / "voiceover.wav"
        _write_silent_wav(wav_path, duration)

        index_entries.append({
            "id": vid,
            "audio": str(wav_path),
            "duration_s": duration,
            "format": "wav",
            "sample_rate": SAMPLE_RATE,
            "channels": CHANNELS,
            "provider": "silent-placeholder",
            "status": "generated",
        })

    index_payload = {
        "stage": "tts",
        "dry_run": dry_run,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "lang": lang,
        "variant_count": len(index_entries),
        "variants": index_entries,
    }
    TTS_INDEX.parent.mkdir(parents=True, exist_ok=True)
    TTS_INDEX.write_text(json.dumps(index_payload, indent=2))

    print(f"tts assets written to data\\out\\assets\\ ({len(variants)} variants)")
    print(f"tts index written to {TTS_INDEX}")
    return TTS_INDEX
