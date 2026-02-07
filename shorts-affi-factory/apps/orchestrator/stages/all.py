"""All stage – runs the full end-to-end pipeline."""

from pathlib import Path

from apps.orchestrator.stages.assets import run_assets
from apps.orchestrator.stages.script import run_script
from apps.orchestrator.stages.trends import run_trends
from apps.orchestrator.stages.upload import run_upload


def run_all(*, dry_run: bool, platform: str = "both", lang: str = "ja") -> Path:
    run_trends(dry_run=dry_run)
    run_script(dry_run=dry_run, platform=platform, lang=lang)
    run_assets(dry_run=dry_run, platform=platform, lang=lang)
    return run_upload(dry_run=dry_run)
