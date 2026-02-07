# Usage

All commands are run from the `shorts-affi-factory/` directory.

## Dry-run trends (writes trending topics JSON)

```
python -m apps.orchestrator.main --stage trends --dry-run
```

## Dry-run script (generates placeholder scripts from trends)

```
python -m apps.orchestrator.main --stage script --dry-run
```

With optional platform and language flags:

```
python -m apps.orchestrator.main --stage script --dry-run --platform tiktok --lang en
```

## Dry-run assets (generates asset files per variant)

```
python -m apps.orchestrator.main --stage assets --dry-run
```

With optional platform and language flags:

```
python -m apps.orchestrator.main --stage assets --dry-run --platform tiktok --lang en
```

## TTS (generates placeholder silent WAV per variant)

```
python -m apps.orchestrator.main --stage tts --dry-run
```

With language flag (affects future real TTS provider):

```
python -m apps.orchestrator.main --stage tts --lang en
```

## Render – plan only (default, writes render plan JSON)

```
python -m apps.orchestrator.main --stage render --dry-run
```

## Render – v0 (silent mp4 via ffmpeg)

Requires ffmpeg on PATH. Falls back to plan-only with a warning if missing.

```
python -m apps.orchestrator.main --stage render --mode v0
```

Dry-run with v0 writes the plan but skips ffmpeg:

```
python -m apps.orchestrator.main --stage render --mode v0 --dry-run
```

## Render – v1 (mux voiceover audio + retimed captions)

Like v0 but muxes `voiceover.wav` as audio and retimes subtitle captions to
match the audio duration. Falls back to v0 (silent) if no WAV exists for a
variant.

```
python -m apps.orchestrator.main --stage render --mode v1
```

With optional platform flag:

```
python -m apps.orchestrator.main --stage render --mode v1 --platform tiktok
```

## Dry-run upload (writes metadata JSON)

```
python -m apps.orchestrator.main --stage upload --dry-run
```

## Full pipeline (all stages)

```
python -m apps.orchestrator.main --stage all --dry-run
```

Full pipeline with video rendering (silent audio):

```
python -m apps.orchestrator.main --stage all --mode v0
```

Full pipeline with audio muxing:

```
python -m apps.orchestrator.main --stage all --mode v1
```

When using `--mode v0` or `--mode v1`, upstream stages (trends, script, assets,
tts) run in dry-run mode automatically to generate placeholder artifacts. Only
the render stage executes live (ffmpeg). Upload is always dry-run until a live
uploader is implemented.
