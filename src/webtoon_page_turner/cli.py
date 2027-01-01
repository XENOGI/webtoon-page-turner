"""Command-line interface."""

from __future__ import annotations

import argparse
import sys
from zipfile import BadZipFile

from PIL import Image

from .converter import Config, convert_archive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="webtoon-page-turner",
        description="Turn a local ZIP/CBZ of tall scrolling images into a page-turn CBZ.",
    )
    parser.add_argument("source", help="input .zip or .cbz archive")
    parser.add_argument("output", help="new .cbz file (must not already exist)")
    parser.add_argument("--aspect", type=float, default=1.55, help="preferred page height / width")
    parser.add_argument("--minimum", type=float, default=0.80, help="minimum preferred height / width")
    parser.add_argument("--maximum", type=float, default=2.30, help="maximum preferred height / width")
    parser.add_argument("--overlap", type=float, default=0.12, help="repeated height / width after hard cuts")
    parser.add_argument("--gutter-rows", type=int, default=16, help="minimum height of a uniform gutter")
    parser.add_argument("--tolerance", type=int, default=12, help="maximum RGB(A) variation in a uniform row")
    parser.add_argument("--archive-order", action="store_true", help="use ZIP entry order instead of natural filename order")
    args = parser.parse_args(argv)
    try:
        report = convert_archive(
            args.source,
            args.output,
            Config(
                aspect=args.aspect,
                minimum=args.minimum,
                maximum=args.maximum,
                overlap=args.overlap,
                gutter_rows=args.gutter_rows,
                tolerance=args.tolerance,
                archive_order=args.archive_order,
            ),
        )
    except (ValueError, OSError, BadZipFile, RuntimeError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Created {args.output}: {report.pages} pages from {report.source_images} source images.")
    print(f"Covered {report.covered_rows:,}/{report.source_rows:,} source rows; source archive unchanged.")
    if report.hard_cuts:
        print(
            f"Warning: {report.hard_cuts} cut(s) lacked a detected gutter. "
            f"Overlap ratio: {args.overlap:g} × source width. Review those page turns.",
            file=sys.stderr,
        )
    return 0
