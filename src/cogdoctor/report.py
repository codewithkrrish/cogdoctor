"""Text and JSON reports. Text groups by file, like a compiler would."""

from __future__ import annotations

import json
from itertools import groupby

from .models import ScanResult, Severity

_LABEL = {Severity.ERROR: "error", Severity.WARNING: "warning", Severity.INFO: "info"}


def render_text(result: ScanResult, show_hints: bool = True) -> str:
    lines: list[str] = []
    if result.findings:
        for path, group in groupby(result.findings, key=lambda f: f.path):
            lines.append(path)
            for finding in group:
                lines.append(
                    f"  {finding.line}: {_LABEL[finding.severity]} "
                    f"{finding.rule} {finding.message}")
                if show_hints and finding.hint:
                    lines.append(f"      -> {finding.hint}")
            lines.append("")
    counts = result.counts()
    lines.append(
        f"cogdoctor: {result.files_scanned} file(s), "
        f"{result.cogs_found} cog(s), {result.commands_found} command(s), "
        f"{result.listeners_found} listener(s) - "
        f"{counts['error']} error(s), {counts['warning']} warning(s), "
        f"{counts['info']} info")
    if not result.findings:
        lines.append("No problems found. Ship it.")
    return "\n".join(lines)


def render_json(result: ScanResult) -> str:
    counts = result.counts()
    payload = {
        "files_scanned": result.files_scanned,
        "cogs_found": result.cogs_found,
        "commands_found": result.commands_found,
        "listeners_found": result.listeners_found,
        "summary": counts,
        "findings": [f.to_dict() for f in result.findings],
    }
    return json.dumps(payload, indent=2)
