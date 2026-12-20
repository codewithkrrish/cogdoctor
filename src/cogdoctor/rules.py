"""Rule catalogue. Codes are stable: --ignore and config files rely on them."""

from __future__ import annotations

from .models import Severity

# code -> (severity, one-line summary)
RULES: dict[str, tuple[Severity, str]] = {
    "CD001": (Severity.ERROR, "Cog class has no async setup() that adds it"),
    "CD002": (Severity.ERROR, "setup() is not async (discord.py 2.x needs async setup)"),
    "CD003": (Severity.ERROR, "setup() never calls bot.add_cog(...)"),
    "CD010": (Severity.WARNING, "Blocking call inside an async handler"),
    "CD011": (Severity.ERROR, "Coroutine call that is never awaited"),
    "CD020": (Severity.ERROR, "Duplicate command name or alias"),
    "CD030": (Severity.WARNING, "Commands exist but no error handler anywhere"),
    "CD040": (Severity.ERROR, "Listener needs an intent that is never enabled"),
    "CD041": (Severity.INFO, "Privileged-intent listener but no intents setup found"),
    "CD050": (Severity.ERROR, "Hardcoded string that looks like a Discord token"),
    "CD060": (Severity.WARNING, "Bare except: pass swallows errors silently"),
    "CD070": (Severity.ERROR, "Command or listener callback is not async"),
    "CD100": (Severity.ERROR, "File does not parse as Python"),
}

# Events that silently never fire without the matching privileged intent.
# This is the classic "my on_member_join does nothing" bug.
EVENT_INTENTS: dict[str, str] = {
    "on_message": "message_content",
    "on_message_edit": "message_content",
    "on_message_delete": "message_content",
    "on_raw_message_edit": "message_content",
    "on_raw_message_delete": "message_content",
    "on_member_join": "members",
    "on_member_remove": "members",
    "on_member_update": "members",
    "on_member_ban": "members",
    "on_member_unban": "members",
    "on_user_update": "members",
    "on_presence_update": "presences",
}

PRIVILEGED_INTENTS = ("message_content", "members", "presences")

# Calls that block the event loop when they run inside a coroutine.
BLOCKING_CALLS: dict[str, str] = {
    "time.sleep": "await asyncio.sleep(...) instead",
    "requests.get": "use an async HTTP client (aiohttp) or asyncio.to_thread",
    "requests.post": "use an async HTTP client (aiohttp) or asyncio.to_thread",
    "requests.put": "use an async HTTP client (aiohttp) or asyncio.to_thread",
    "requests.patch": "use an async HTTP client (aiohttp) or asyncio.to_thread",
    "requests.delete": "use an async HTTP client (aiohttp) or asyncio.to_thread",
    "requests.head": "use an async HTTP client (aiohttp) or asyncio.to_thread",
    "requests.request": "use an async HTTP client (aiohttp) or asyncio.to_thread",
    "urllib.request.urlopen": "use an async HTTP client (aiohttp) or asyncio.to_thread",
    "input": "input() blocks the whole bot; read from Discord instead",
}

# discord.py 2.x coroutines people forget to await. The bot then starts
# "fine" with half its cogs missing and only a RuntimeWarning to show for it.
MUST_AWAIT = {
    "add_cog",
    "remove_cog",
    "load_extension",
    "unload_extension",
    "reload_extension",
    "sync",
}
