"""All stage – runs the full end-to-end pipeline."""

from pathlib import Path

from apps.orchestrator.stages.assets import run_assets
from apps.orchestrator.stages.render import run_render
from apps.orchestrator.stages.script import run_script
from apps.orchestrator.stages.trends import run_trends
from apps.orchestrator.stages.tts import run_tts
from apps.orchestrator.stages.upload import run_upload


def run_all(
    *,
    dry_run: bool,
    platform: str = "both",
    lang: str = "ja",
    mode: str = "plan",
) -> Path:
    # When rendering for real (mode != "plan", not dry-run), upstream stages
    # that lack live implementations are run in dry-run to produce the
    # placeholder artifacts that render needs as input.
    upstream_dry = True if (mode != "plan" and not dry_run) else dry_run

    run_trends(dry_run=upstream_dry)
    run_script(dry_run=upstream_dry, platform=platform, lang=lang)
    run_assets(dry_run=upstream_dry, platform=platform, lang=lang)
    run_tts(dry_run=upstream_dry, platform=platform, lang=lang)
    run_render(dry_run=dry_run, platform=platform, mode=mode)
    # Upload is always dry-run until a live uploader is implemented.
    return run_upload(dry_run=True)
