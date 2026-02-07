"""Shorts-affi-factory orchestrator CLI."""

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Shorts affiliate factory orchestrator",
    )
    parser.add_argument(
        "--stage",
        choices=["trends", "script", "assets", "upload", "all"],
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
    elif args.stage == "upload":
        from apps.orchestrator.stages.upload import run_upload

        run_upload(dry_run=args.dry_run)
    elif args.stage == "all":
        from apps.orchestrator.stages.all import run_all

        run_all(dry_run=args.dry_run, platform=args.platform, lang=args.lang)


if __name__ == "__main__":
    main()
