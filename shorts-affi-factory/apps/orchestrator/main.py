"""Shorts-affi-factory orchestrator CLI."""

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Shorts affiliate factory orchestrator",
    )
    parser.add_argument(
        "--stage",
        choices=["trends", "script", "assets", "tts", "render", "upload", "all"],
        required=True,
        help="Pipeline stage to run",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Write metadata to disk instead of executing live actions",
    )
    parser.add_argument(
        "--platform",
        choices=["tiktok", "youtube", "both"],
        default="both",
        help="Target platform (default: both)",
    )
    parser.add_argument(
        "--lang",
        choices=["ja", "en"],
        default="ja",
        help="Script language (default: ja)",
    )
    parser.add_argument(
        "--mode",
        choices=["plan", "v0", "v1"],
        default="plan",
        help="Render mode: plan | v0 (silent mp4) | v1 (mux voiceover audio + retimed captions)",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    if args.stage == "trends":
        from apps.orchestrator.stages.trends import run_trends

        run_trends(dry_run=args.dry_run)
    elif args.stage == "script":
        from apps.orchestrator.stages.script import run_script

        run_script(dry_run=args.dry_run, platform=args.platform, lang=args.lang)
    elif args.stage == "assets":
        from apps.orchestrator.stages.assets import run_assets

        run_assets(dry_run=args.dry_run, platform=args.platform, lang=args.lang)
    elif args.stage == "tts":
        from apps.orchestrator.stages.tts import run_tts

        run_tts(dry_run=args.dry_run, platform=args.platform, lang=args.lang)
    elif args.stage == "render":
        from apps.orchestrator.stages.render import run_render

        run_render(dry_run=args.dry_run, platform=args.platform, mode=args.mode)
    elif args.stage == "upload":
        from apps.orchestrator.stages.upload import run_upload

        run_upload(dry_run=args.dry_run)
    elif args.stage == "all":
        from apps.orchestrator.stages.all import run_all

        run_all(
            dry_run=args.dry_run,
            platform=args.platform,
            lang=args.lang,
            mode=args.mode,
        )


if __name__ == "__main__":
    main()
