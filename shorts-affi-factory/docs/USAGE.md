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

## Dry-run upload (writes metadata JSON)

```
python -m apps.orchestrator.main --stage upload --dry-run
```

## Full pipeline (all stages)

```
python -m apps.orchestrator.main --stage all
```
