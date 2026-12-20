"""AST scanning. Nothing here imports or runs the bot being checked."""

from __future__ import annotations

import ast
import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path

from .models import Finding, ScanResult, Severity
from .rules import BLOCKING_CALLS, EVENT_INTENTS, MUST_AWAIT, PRIVILEGED_INTENTS, RULES

SKIP_DIRS = {
    "__pycache__", ".git", ".venv", "venv", "env", "node_modules",
    "build", "dist", ".tox", ".mypy_cache", ".pytest_cache",
}

COMMAND_DECORATORS = {
    "command", "hybrid_command", "group", "hybrid_group",
}
LISTENER_DECORATORS = {"listener"}

# Bot token shape: user-id part . timestamp part . HMAC part. Also MFA tokens.
TOKEN_RE = re.compile(
    r"(?:[A-Za-z0-9_-]{24,}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{27,}"
    r"|mfa\.[A-Za-z0-9_-]{84,})"
)


@dataclass
class CommandInfo:
    name: str
    path: str
    line: int
    aliases: list[str] = field(default_factory=list)


@dataclass
class ListenerInfo:
    event: str
    path: str
    line: int


@dataclass
class FileFacts:
    path: str
    tree: ast.Module | None = None
    cog_classes: list[ast.ClassDef] = field(default_factory=list)
    setup_fn: ast.FunctionDef | ast.AsyncFunctionDef | None = None
    commands: list[CommandInfo] = field(default_factory=list)
    listeners: list[ListenerInfo] = field(default_factory=list)
    has_error_handler: bool = False
    # intent name -> enabled?  Empty means "no intents setup seen in this file".
    intents: dict[str, bool] = field(default_factory=dict)
    saw_intents: bool = False


def _finding(rule: str, path: str, line: int, message: str, hint: str = "") -> Finding:
    return Finding(rule, RULES[rule][0], path, line, message, hint)


def _dotted(node: ast.AST) -> str:
    """'commands.Cog' style name for Name/Attribute chains, else ''."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def _decorator_name(node: ast.expr) -> tuple[str, ast.Call | None]:
    """Last component of a decorator, plus the Call node if it was called."""
    if isinstance(node, ast.Call):
        return _dotted(node.func).rsplit(".", 1)[-1], node
    return _dotted(node).rsplit(".", 1)[-1], None


def _str_kwarg(call: ast.Call | None, key: str) -> str | None:
    if call is None:
        return None
    for kw in call.keywords:
        if kw.arg == key and isinstance(kw.value, ast.Constant) \
                and isinstance(kw.value.value, str):
            return kw.value.value
    return None


def _str_list_kwarg(call: ast.Call | None, key: str) -> list[str]:
    if call is None:
        return []
    for kw in call.keywords:
        if kw.arg == key and isinstance(kw.value, (ast.List, ast.Tuple)):
            return [
                elt.value for elt in kw.value.elts
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
            ]
    return []


def collect_files(paths: list[Path], excludes: list[str]) -> list[Path]:
    files: list[Path] = []
    for root in paths:
        if root.is_file():
            candidates = [root]
        else:
            candidates = sorted(
                p for p in root.rglob("*.py")
                if not any(part in SKIP_DIRS for part in p.parts)
            )
        for path in candidates:
            # Match against the full path and every suffix of it, so a
            # config pattern like "old/*" works wherever the bot lives.
            suffixes = ["/".join(path.parts[i:])
                        for i in range(len(path.parts))]
            if any(fnmatch.fnmatch(suffix, pat)
                   for suffix in suffixes for pat in excludes):
                continue
            files.append(path)
    # Same file passed twice (dir + file) should only be scanned once.
    seen: set[str] = set()
    unique: list[Path] = []
    for path in files:
        key = str(path.resolve())
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def _import_aliases(tree: ast.Module) -> dict[str, str]:
    """Map local names to dotted originals: {'sleep': 'time.sleep', ...}."""
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                aliases[alias.asname or alias.name.split(".")[0]] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return aliases


def _resolve(dotted: str, aliases: dict[str, str]) -> str:
    if not dotted:
        return dotted
    head, _, rest = dotted.partition(".")
    if head in aliases:
        base = aliases[head]
        return f"{base}.{rest}" if rest else base
    return dotted


class _FileScanner:
    def __init__(self, path: Path, display: str) -> None:
        self.path = path
        self.display = display
        self.facts = FileFacts(path=display)
        self.findings: list[Finding] = []
        self.aliases: dict[str, str] = {}

    def scan(self) -> tuple[FileFacts, list[Finding]]:
        try:
            source = self.path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            self.findings.append(_finding(
                "CD100", self.display, 1, f"could not read file: {exc.strerror or exc}"))
            return self.facts, self.findings
        try:
            tree = ast.parse(source, filename=str(self.path))
        except SyntaxError as exc:
            self.findings.append(_finding(
                "CD100", self.display, exc.lineno or 1,
                f"syntax error: {exc.msg}",
                "discord.py will refuse to load this file at all"))
            return self.facts, self.findings
        self.facts.tree = tree
        self.aliases = _import_aliases(tree)
        self._collect_structure(tree)
        self._check_tokens(tree)
        self._check_bare_except(tree)
        self._check_async_bodies(tree)
        self._check_intents(tree)
        return self.facts, self.findings

    # -- structure: cogs, setup, commands, listeners, handlers ----------
    def _collect_structure(self, tree: ast.Module) -> None:
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and node.name == "setup":
                self.facts.setup_fn = node
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and self._is_cog(node):
                self.facts.cog_classes.append(node)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._collect_function(node)

    def _is_cog(self, node: ast.ClassDef) -> bool:
        for base in node.bases:
            name = _dotted(base).rsplit(".", 1)[-1]
            if name in ("Cog", "GroupCog"):
                return True
        return False

    def _collect_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        is_async = isinstance(node, ast.AsyncFunctionDef)
        for dec in node.decorator_list:
            name, call = _decorator_name(dec)
            dotted = _dotted(dec.func if isinstance(dec, ast.Call) else dec)
            # @commands.command / @bot.command / @app_commands.command, but
            # not @click.command - people scan whole repos, not just bots.
            prefix = dotted.rsplit(".", 1)[0] if "." in dotted else ""
            if name in COMMAND_DECORATORS and prefix in (
                "", "commands", "bot", "client", "app_commands", "tree",
                "discord.ext.commands", "discord.app_commands",
            ):
                cmd_name = _str_kwarg(call, "name") or node.name
                self.facts.commands.append(CommandInfo(
                    cmd_name, self.display, node.lineno,
                    _str_list_kwarg(call, "aliases")))
                if not is_async:
                    self.findings.append(_finding(
                        "CD070", self.display, node.lineno,
                        f"command '{cmd_name}' is a plain def, not async def",
                        "discord.py awaits command callbacks; make it async"))
            elif name in LISTENER_DECORATORS:
                event = _str_kwarg(call, "name") or node.name
                self._add_listener(event, node, is_async)
            elif name == "error":
                # @command.error / @cog.error style handlers.
                self.facts.has_error_handler = True
        if node.name.startswith("on_") and node.name not in (
            "on_command_error", "on_app_command_error",
        ):
            # A bare on_* method (bot subclass or cog) is a listener too,
            # unless a decorator already registered it above.
            if not any(l.event == node.name and l.line == node.lineno
                       for l in self.facts.listeners):
                self._add_listener(node.name, node, is_async)
        if node.name in ("cog_command_error", "on_command_error",
                         "on_app_command_error"):
            self.facts.has_error_handler = True

    def _add_listener(self, event: str, node: ast.AST, is_async: bool) -> None:
        self.facts.listeners.append(
            ListenerInfo(event, self.display, getattr(node, "lineno", 1)))
        if not is_async:
            self.findings.append(_finding(
                "CD070", self.display, getattr(node, "lineno", 1),
                f"listener '{event}' is a plain def, not async def",
                "discord.py awaits listeners; make it async"))

    # -- per-file checks ---------------------------------------------------
    def _check_tokens(self, tree: ast.Module) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                    and TOKEN_RE.search(node.value):
                self.findings.append(_finding(
                    "CD050", self.display, node.lineno,
                    "hardcoded string looks like a Discord bot token",
                    "move it to an environment variable and reset the token "
                    "in the developer portal - it is burned once committed"))

    def _check_bare_except(self, tree: ast.Module) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None \
                    and len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                self.findings.append(_finding(
                    "CD060", self.display, node.lineno,
                    "bare except: pass swallows every error, including "
                    "KeyboardInterrupt and real bugs",
                    "catch the specific exception, or at least log it"))

    def _check_async_bodies(self, tree: ast.Module) -> None:
        self._walk_body(tree, in_async=False)

    def _walk_body(self, node: ast.AST, in_async: bool) -> None:
        for child in ast.iter_child_nodes(node):
            child_async = in_async
            if isinstance(child, ast.AsyncFunctionDef):
                child_async = True
            elif isinstance(child, ast.FunctionDef):
                # A sync helper nested in a coroutine only blocks if called
                # directly; too fuzzy to flag, so reset here.
                child_async = False
            if isinstance(child, ast.Call):
                self._check_call(child, in_async)
            self._walk_body(child, child_async)

    def _check_call(self, node: ast.Call, in_async: bool) -> None:
        dotted = _resolve(_dotted(node.func), self.aliases)
        if in_async and dotted in BLOCKING_CALLS:
            self.findings.append(_finding(
                "CD010", self.display, node.lineno,
                f"{dotted}() blocks the event loop inside an async handler",
                BLOCKING_CALLS[dotted]))

    def check_unawaited(self, tree: ast.Module) -> None:
        """Expression-statement calls to coroutines that nobody awaits."""
        awaited_ids = {
            id(node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Await)
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
                continue
            call = node.value
            if id(call) in awaited_ids:
                continue
            dotted = _dotted(call.func)
            attr = dotted.rsplit(".", 1)[-1]
            # tree.sync() is the discord.py one; some_db.sync() is not ours.
            if attr == "sync" and "tree" not in dotted:
                continue
            if attr in MUST_AWAIT and "." in dotted:
                self.findings.append(_finding(
                    "CD011", self.display, call.lineno,
                    f"{attr}() returns a coroutine that is never awaited",
                    f"await it - without that, this line does nothing"))

    # -- intents ------------------------------------------------------------
    def _check_intents(self, tree: ast.Module) -> None:
        intents: dict[str, bool] = {}
        saw = False
        for node in ast.walk(tree):
            # intents = discord.Intents.default() / .all() / .none()
            # intents = discord.Intents(message_content=True, ...)
            if isinstance(node, ast.Call):
                dotted = _resolve(_dotted(node.func), self.aliases)
                if dotted.endswith("Intents.default"):
                    saw = True
                    for name in PRIVILEGED_INTENTS:
                        intents.setdefault(name, False)
                elif dotted.endswith("Intents.all"):
                    saw = True
                    for name in PRIVILEGED_INTENTS:
                        intents[name] = True
                elif dotted.endswith("Intents.none"):
                    saw = True
                    for name in PRIVILEGED_INTENTS:
                        intents.setdefault(name, False)
                elif dotted.endswith("Intents"):
                    saw = True
                    for kw in node.keywords:
                        if kw.arg in PRIVILEGED_INTENTS and isinstance(
                                kw.value, ast.Constant):
                            intents[kw.arg] = bool(kw.value.value)
                    for name in PRIVILEGED_INTENTS:
                        intents.setdefault(name, False)
            # intents.message_content = True
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Attribute) \
                            and target.attr in PRIVILEGED_INTENTS \
                            and isinstance(node.value, ast.Constant):
                        saw = True
                        intents[target.attr] = bool(node.value.value)
        self.facts.intents = intents
        self.facts.saw_intents = saw


def _check_setup(facts: FileFacts, findings: list[Finding]) -> None:
    if not facts.cog_classes:
        return
    names = ", ".join(c.name for c in facts.cog_classes)
    setup = facts.setup_fn
    if setup is None:
        findings.append(_finding(
            "CD001", facts.path, facts.cog_classes[0].lineno,
            f"cog {names} has no setup() function",
            "load_extension() will fail; add: async def setup(bot): "
            "await bot.add_cog(...)"))
        return
    if not isinstance(setup, ast.AsyncFunctionDef):
        findings.append(_finding(
            "CD002", facts.path, setup.lineno,
            "setup() is not async",
            "discord.py 2.x requires: async def setup(bot)"))
        return
    adds = any(
        isinstance(n, ast.Call)
        and _dotted(n.func).rsplit(".", 1)[-1] == "add_cog"
        for n in ast.walk(setup)
    )
    if not adds:
        findings.append(_finding(
            "CD003", facts.path, setup.lineno,
            "setup() never calls bot.add_cog(...)",
            "the extension loads but the cog never registers"))


def scan(paths: list[Path], excludes: list[str] | None = None,
         base: Path | None = None) -> ScanResult:
    """Scan files/directories and return every finding, unsorted rules applied."""
    result = ScanResult()
    files = collect_files(paths, excludes or [])
    result.files_scanned = len(files)
    all_facts: list[FileFacts] = []
    for path in files:
        display = _display_path(path, base)
        scanner = _FileScanner(path, display)
        facts, findings = scanner.scan()
        if facts.tree is not None:
            scanner.check_unawaited(facts.tree)
            findings = scanner.findings
        _check_setup(facts, findings)
        result.findings.extend(findings)
        all_facts.append(facts)
        result.cogs_found += len(facts.cog_classes)
        result.commands_found += len(facts.commands)
        result.listeners_found += len(facts.listeners)

    _check_duplicates(all_facts, result)
    _check_error_handler(all_facts, result)
    _check_intent_coverage(all_facts, result)

    result.findings.sort(key=lambda f: (f.path, f.line, f.rule))
    return result


def _display_path(path: Path, base: Path | None) -> str:
    if base is not None:
        try:
            return path.resolve().relative_to(base.resolve()).as_posix()
        except ValueError:
            pass
    return path.as_posix()


def _check_duplicates(all_facts: list[FileFacts], result: ScanResult) -> None:
    seen: dict[str, CommandInfo] = {}
    for facts in all_facts:
        for cmd in facts.commands:
            for name in [cmd.name, *cmd.aliases]:
                key = name.lower()
                if key in seen:
                    first = seen[key]
                    result.findings.append(_finding(
                        "CD020", cmd.path, cmd.line,
                        f"command name '{name}' is already used at "
                        f"{first.path}:{first.line}",
                        "discord.py raises CommandRegistrationError on load; "
                        "rename one of them"))
                else:
                    seen[key] = cmd


def _check_error_handler(all_facts: list[FileFacts], result: ScanResult) -> None:
    total_commands = sum(len(f.commands) for f in all_facts)
    if total_commands and not any(f.has_error_handler for f in all_facts):
        first = next(f for f in all_facts if f.commands)
        cmd = first.commands[0]
        result.findings.append(_finding(
            "CD030", cmd.path, cmd.line,
            f"{total_commands} command(s) but no error handler anywhere",
            "add an on_command_error listener or cog_command_error so users "
            "get a reply instead of silence"))


def _check_intent_coverage(all_facts: list[FileFacts],
                           result: ScanResult) -> None:
    merged: dict[str, bool] = {}
    saw_any = False
    for facts in all_facts:
        saw_any = saw_any or facts.saw_intents
        for name, enabled in facts.intents.items():
            # Enabled anywhere counts: bots often build intents in main.py
            # and tweak them in a helper. False only sticks if never True.
            merged[name] = merged.get(name, False) or enabled
    reported: set[tuple[str, str]] = set()
    for facts in all_facts:
        for listener in facts.listeners:
            intent = EVENT_INTENTS.get(listener.event)
            if intent is None:
                continue
            key = (listener.path, listener.event)
            if key in reported:
                continue
            reported.add(key)
            if not saw_any:
                result.findings.append(_finding(
                    "CD041", listener.path, listener.line,
                    f"{listener.event} needs the {intent} intent, but no "
                    "intents setup was found in the scanned files",
                    f"make sure intents.{intent} = True where the bot is "
                    "created, and enable it in the developer portal"))
            elif not merged.get(intent, False):
                result.findings.append(_finding(
                    "CD040", listener.path, listener.line,
                    f"{listener.event} needs the {intent} intent, which is "
                    "never enabled",
                    f"set intents.{intent} = True and enable the privileged "
                    "intent in the developer portal, or this listener "
                    "silently never fires"))
