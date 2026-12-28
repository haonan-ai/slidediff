"""Command-line interface for slidediff."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from slidediff import __version__
from slidediff.demo import generate_demo_decks
from slidediff.diff import DiffOptions, diff_pptx_files
from slidediff.git_integration import install_git_driver, render_textconv
from slidediff.ooxml import PptxParseError
from slidediff.render_html import render_html
from slidediff.render_json import render_json
from slidediff.render_markdown import render_markdown
from slidediff.render_terminal import render_terminal, should_use_color
from slidediff.visual import attach_visual_diffs, detect_visual_toolchain

SUBCOMMANDS = {"compare", "textconv", "git-install", "demo", "check-env"}


def _add_compare_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("old", help="Path to the original (before) .pptx file")
    parser.add_argument("new", help="Path to the modified (after) .pptx file")
    parser.add_argument("--html", metavar="FILE", help="Write a self-contained offline HTML review report")
    parser.add_argument(
        "--markdown",
        "--md",
        metavar="FILE",
        dest="markdown_out",
        help="Write a GitHub-Flavored Markdown diff report (use '-' for stdout)",
    )
    parser.add_argument("--json", metavar="FILE", dest="json_out", help="Write structured JSON diff (use '-' for stdout)")
    parser.add_argument(
        "--include-images",
        action="store_true",
        help="Include base64 PNG images inside JSON output when --visual is enabled",
    )
    parser.add_argument(
        "--visual",
        action="store_true",
        help="Render slide pixel diffs via LibreOffice + pdftoppm + Pillow (embeds into HTML report)",
    )
    parser.add_argument(
        "--require-visual",
        action="store_true",
        help="Fail with non-zero exit code if visual diff toolchain is unavailable",
    )
    parser.add_argument("--dpi", type=int, default=120, help="Slide render DPI for --visual (default: 120)")
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.35,
        help="Slide alignment similarity threshold in [0.0, 1.0] (default: 0.35)",
    )
    parser.add_argument("--summary-only", action="store_true", help="Only print per-slide status summary")
    parser.add_argument("--show-unchanged", action="store_true", help="Include unchanged slides in terminal output")
    parser.add_argument("--ignore-notes", action="store_true", help="Ignore speaker notes differences")
    parser.add_argument("--ignore-comments", action="store_true", help="Ignore reviewer comments")
    parser.add_argument("--ignore-metadata", action="store_true", help="Ignore deck/layout metadata differences")
    parser.add_argument("--ignore-media", action="store_true", help="Ignore image/media hash differences")
    parser.add_argument("--ignore-case", action="store_true", help="Case-insensitive text comparison")
    parser.add_argument("--ignore-whitespace", action="store_true", help="Normalize runs of whitespace")
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI color output")
    parser.add_argument(
        "--exit-code",
        action="store_true",
        help="Exit with code 1 if any differences are found, 0 if identical (Unix diff / CI mode)",
    )


def _run_compare(args: argparse.Namespace) -> int:
    if not (0.0 <= args.threshold <= 1.0):
        print("Error: --threshold must be between 0.0 and 1.0.", file=sys.stderr)
        return 2
    if args.dpi < 36 or args.dpi > 600:
        print("Error: --dpi must be between 36 and 600.", file=sys.stderr)
        return 2

    opts = DiffOptions(
        similarity_threshold=args.threshold,
        ignore_notes=args.ignore_notes,
        ignore_comments=args.ignore_comments,
        ignore_metadata=args.ignore_metadata,
        ignore_media=args.ignore_media,
        ignore_case=args.ignore_case,
        ignore_whitespace=args.ignore_whitespace,
    )
    deck_diff = diff_pptx_files(args.old, args.new, options=opts)

    if args.visual or args.require_visual:
        attach_visual_diffs(deck_diff, dpi=args.dpi, require=args.require_visual)

    if args.html:
        html_path = Path(args.html)
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(render_html(deck_diff), encoding="utf-8")

    stdout_consumed = False
    if args.markdown_out:
        md_text = render_markdown(deck_diff, show_unchanged=args.show_unchanged)
        if args.markdown_out == "-":
            sys.stdout.write(md_text)
            stdout_consumed = True
        else:
            mp = Path(args.markdown_out)
            mp.parent.mkdir(parents=True, exist_ok=True)
            mp.write_text(md_text, encoding="utf-8")

    if args.json_out:
        json_text = render_json(deck_diff, include_images=args.include_images)
        if args.json_out == "-":
            print(json_text)
            stdout_consumed = True
        else:
            jp = Path(args.json_out)
            jp.parent.mkdir(parents=True, exist_ok=True)
            jp.write_text(json_text, encoding="utf-8")

    if not stdout_consumed:
        print(
            render_terminal(
                deck_diff,
                color=should_use_color(args.no_color),
                summary_only=args.summary_only,
                show_unchanged=args.show_unchanged,
            )
        )
        if args.html:
            print(f"\nHTML review report written to: {Path(args.html).resolve()}")
        if args.markdown_out and args.markdown_out != "-":
            print(f"Markdown diff written to: {Path(args.markdown_out).resolve()}")
        if args.json_out and args.json_out != "-":
            print(f"JSON diff written to: {Path(args.json_out).resolve()}")

    has_diff = deck_diff.summary.total_changed > 0 or bool(deck_diff.deck_metadata_changes)
    if args.exit_code:
        return 1 if has_diff else 0
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="slidediff",
        description=(
            "Local-first, zero-dependency semantic & visual PowerPoint (.pptx) diff tool.\n\n"
            "Quick usage:\n"
            "  slidediff old.pptx new.pptx\n"
            "  slidediff old.pptx new.pptx --html report.html --visual\n"
            "  slidediff demo --html demo_report.html\n"
            "  slidediff git-install"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"slidediff {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_cmp = sub.add_parser("compare", help="Compare two .pptx presentations")
    _add_compare_args(p_cmp)

    p_tc = sub.add_parser("textconv", help="Print canonical text representation of a .pptx (for git diff)")
    p_tc.add_argument("file", help="Path to a .pptx file")

    p_git = sub.add_parser("git-install", help="Configure Git diff.pptx.textconv and .gitattributes")
    p_git.add_argument("--global", dest="global_scope", action="store_true", help="Install in global Git config")
    p_git.add_argument("--dry-run", action="store_true", help="Preview changes without modifying Git config")
    p_git.add_argument("--repo", default=".", help="Repository directory (default: current directory)")

    p_demo = sub.add_parser("demo", help="Generate two sample .pptx decks and diff them immediately")
    p_demo.add_argument("--out-dir", default="slidediff-demo", help="Directory for generated sample decks")
    p_demo.add_argument("--html", metavar="FILE", help="Also write an interactive HTML report for the demo")
    p_demo.add_argument(
        "--markdown",
        "--md",
        metavar="FILE",
        dest="markdown_out",
        help="Also write a GitHub-Flavored Markdown diff report for the demo",
    )
    p_demo.add_argument("--visual", action="store_true", help="Also render visual pixel diffs if toolchain is ready")
    p_demo.add_argument("--no-color", action="store_true", help="Disable ANSI color output")

    sub.add_parser("check-env", help="Check availability of optional visual diff toolchain (LibreOffice/Poppler/Pillow)")
    return parser


def main(argv: list[str] | None = None) -> int:
    # Ensure UTF-8 output on Windows consoles when printing CJK slide text or arrows
    reconf_out = getattr(sys.stdout, "reconfigure", None)
    if callable(reconf_out):
        try:
            reconf_out(encoding="utf-8", errors="replace")
        except (OSError, ValueError, AttributeError):
            pass
    reconf_err = getattr(sys.stderr, "reconfigure", None)
    if callable(reconf_err):
        try:
            reconf_err(encoding="utf-8", errors="replace")
        except (OSError, ValueError, AttributeError):
            pass

    raw_args = list(sys.argv[1:] if argv is None else argv)

    # Ergonomic shorthand: `slidediff old.pptx new.pptx [...]` -> implicit `compare`
    if raw_args and raw_args[0] not in SUBCOMMANDS and not raw_args[0].startswith("-"):
        raw_args = ["compare", *raw_args]

    parser = _build_parser()
    if not raw_args:
        parser.print_help()
        return 0

    args = parser.parse_args(raw_args)

    try:
        if args.command == "compare":
            return _run_compare(args)

        if args.command == "textconv":
            sys.stdout.write(render_textconv(args.file))
            return 0

        if args.command == "git-install":
            actions = install_git_driver(
                repo_dir=args.repo,
                global_scope=args.global_scope,
                dry_run=args.dry_run,
            )
            prefix = "[dry-run] " if args.dry_run else ""
            for act in actions:
                print(f"{prefix}{act}")
            return 0

        if args.command == "demo":
            old_p, new_p = generate_demo_decks(args.out_dir)
            print(f"Generated sample decks:\n  Before: {old_p}\n  After : {new_p}\n")
            deck_diff = diff_pptx_files(str(old_p), str(new_p))
            if args.visual:
                attach_visual_diffs(deck_diff)
            print(render_terminal(deck_diff, color=should_use_color(args.no_color)))
            if args.html:
                hp = Path(args.html)
                hp.parent.mkdir(parents=True, exist_ok=True)
                hp.write_text(render_html(deck_diff), encoding="utf-8")
                print(f"\nDemo HTML review report written to: {hp.resolve()}")
            if args.markdown_out:
                mp = Path(args.markdown_out)
                mp.parent.mkdir(parents=True, exist_ok=True)
                mp.write_text(render_markdown(deck_diff), encoding="utf-8")
                print(f"Demo Markdown diff written to: {mp.resolve()}")
            return 0

        if args.command == "check-env":
            tc = detect_visual_toolchain()
            print(f"slidediff {__version__}")
            print(f"  Python          : {sys.version.split()[0]}")
            print("  Semantic diff   : READY (zero external dependencies)")
            print(f"  LibreOffice     : {tc.soffice or 'NOT FOUND'}")
            print(f"  Poppler pdftoppm: {tc.pdftoppm or 'NOT FOUND'}")
            print(f"  Pillow (PIL)    : {'INSTALLED' if tc.has_pillow else 'NOT INSTALLED'}")
            print(f"  Visual diff     : {'READY' if tc.ready else 'UNAVAILABLE (optional)'}")
            return 0

        parser.print_help()
        return 0

    except (PptxParseError, RuntimeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
