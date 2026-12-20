"""Command line entry point. All real work lives in scanner.py."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import Config, ConfigError, find_config, load_config, parse_rule_codes
from .models import Severity
from .report import render_json, render_text
from .rules import RULES
from .scanner import scan

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cogdoctor",
        description="Static health-checker for discord.py bots. Point it at "
                    "your bot folder; it finds the mistakes that only blow "
                    "up at runtime, without running your bot.")
    parser.add_argument("paths", nargs="*", default=["."],
                        help="bot folder(s) or .py file(s) to scan (default: .)")
    parser.add_argument("--format", choices=("text", "json"), default="text",
                        help="report format (default: text)")
    parser.add_argument("--ignore", action="append", default=[],
                        metavar="CODES",
                        help="comma-separated rule codes to skip, e.g. "
                             "--ignore CD030,CD060 (repeatable)")
    parser.add_argument("--exclude", action="append", default=[],
                        metavar="GLOB",
                        help="path glob to skip, e.g. --exclude '*/old/*' "
                             "(repeatable)")
    parser.add_argument("--config", metavar="FILE",
                        help="cogdoctor.toml to use (default: auto-detected)")
    parser.add_argument("--fail-on", choices=("error", "warning", "never"),
                        default="error",
                        help="lowest severity that makes the exit code 1 "
                             "(default: error)")
    parser.add_argument("--no-hints", action="store_true",
                        help="hide the fix suggestions in text output")
    parser.add_argument("--list-rules", action="store_true",
                        help="print every rule code and exit")
    parser.add_argument("--version", action="version",
                        version=f"cogdoctor {__version__}")
    return parser


def _list_rules() -> str:
    lines = ["cogdoctor rules:"]
    for code, (severity, summary) in sorted(RULES.items()):
        lines.append(f"  {code}  {severity.value:<7}  {summary}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.list_rules:
        print(_list_rules())
        return EXIT_OK

    paths = [Path(p) for p in args.paths]
    for path in paths:
        if not path.exists():
            print(f"cogdoctor: no such file or folder: {path}", file=sys.stderr)
            return EXIT_USAGE

    try:
        config = Config()
        config_path = Path(args.config) if args.config else find_config(
            paths[0] if paths[0].is_dir() else paths[0].parent)
        if config_path is not None:
            if args.config and not config_path.is_file():
                print(f"cogdoctor: config file not found: {config_path}",
                      file=sys.stderr)
                return EXIT_USAGE
            config = load_config(config_path)
        ignore = set(config.ignore)
        for raw in args.ignore:
            ignore |= parse_rule_codes(raw)
    except ConfigError as exc:
        print(f"cogdoctor: {exc}", file=sys.stderr)
        return EXIT_USAGE

    base = paths[0] if len(paths) == 1 and paths[0].is_dir() else Path.cwd()
    result = scan(paths, excludes=[*config.exclude, *args.exclude], base=base)
    if ignore:
        result.findings = [f for f in result.findings if f.rule not in ignore]

    if result.files_scanned == 0:
        print("cogdoctor: no Python files found to scan", file=sys.stderr)
        return EXIT_USAGE

    print(render_json(result) if args.format == "json"
          else render_text(result, show_hints=not args.no_hints))

    if args.fail_on == "never":
        return EXIT_OK
    threshold = {Severity.ERROR} if args.fail_on == "error" else {
        Severity.ERROR, Severity.WARNING}
    return EXIT_FINDINGS if any(f.severity in threshold
                                 for f in result.findings) else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
