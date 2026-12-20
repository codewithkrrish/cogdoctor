"""Optional cogdoctor.toml: ignore rules and exclude paths per project."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .rules import RULES


class ConfigError(Exception):
    """Bad config file or bad rule code. Shown to the user as-is."""


@dataclass
class Config:
    ignore: set[str] = field(default_factory=set)
    exclude: list[str] = field(default_factory=list)


def parse_rule_codes(raw: str) -> set[str]:
    codes = {part.strip().upper() for part in raw.split(",") if part.strip()}
    unknown = codes - set(RULES)
    if unknown:
        raise ConfigError(
            f"unknown rule code(s): {', '.join(sorted(unknown))} "
            "(run cogdoctor --list-rules)")
    return codes


def _fallback_parse(text: str) -> dict:
    """Tiny reader for the two keys we support, for Python < 3.11 (no tomllib).

    Only handles `ignore = ["CD030"]` style string lists, which is all the
    config format promises.
    """
    data: dict[str, list[str]] = {}
    for key in ("ignore", "exclude"):
        match = re.search(rf"^\s*{key}\s*=\s*\[(.*?)\]", text, re.M | re.S)
        if match:
            data[key] = re.findall(r"""["']([^"']+)["']""", match.group(1))
    return data


def load_config(path: Path) -> Config:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"could not read config {path}: {exc.strerror or exc}")
    try:
        import tomllib
        data = tomllib.loads(text)
    except ModuleNotFoundError:
        data = _fallback_parse(text)
    except Exception as exc:  # tomllib.TOMLDecodeError, version-dependent name
        raise ConfigError(f"{path} is not valid TOML: {exc}")
    # Allow either top-level keys or a [cogdoctor] / [tool.cogdoctor] table.
    section = data.get("cogdoctor") or data.get("tool", {}).get("cogdoctor") or data
    config = Config()
    ignore = section.get("ignore", [])
    exclude = section.get("exclude", [])
    if not all(isinstance(x, str) for x in ignore + exclude):
        raise ConfigError(f"{path}: ignore and exclude must be lists of strings")
    for code in ignore:
        config.ignore |= parse_rule_codes(code)
    config.exclude = list(exclude)
    return config


def find_config(start: Path) -> Path | None:
    """cogdoctor.toml next to the scanned path, or in the working directory."""
    for candidate in (start / "cogdoctor.toml", Path.cwd() / "cogdoctor.toml"):
        if candidate.is_file():
            return candidate
    return None
