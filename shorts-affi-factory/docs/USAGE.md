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

## Render – plan only (default, writes render plan JSON)

```
python -m apps.orchestrator.main --stage render --dry-run
```

## Render – v0 (generate mp4 via ffmpeg)

Requires ffmpeg on PATH. Falls back to plan-only with a warning if missing.

```
python -m apps.orchestrator.main --stage render --mode v0
```

Dry-run with v0 writes the plan but skips ffmpeg:

```
python -m apps.orchestrator.main --stage render --mode v0 --dry-run
```

With optional platform flag:

```
python -m apps.orchestrator.main --stage render --mode v0 --platform tiktok
```

## Dry-run upload (writes metadata JSON)

```
python -m apps.orchestrator.main --stage upload --dry-run
```

## Full pipeline (all stages)

```
python -m apps.orchestrator.main --stage all --dry-run
```

Full pipeline with video rendering:

```
python -m apps.orchestrator.main --stage all --mode v0
```
