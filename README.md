# cogdoctor

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)

A static health-checker for discord.py bots. Point it at your bot folder and
it finds the mistakes that only blow up at runtime — or worse, never blow up
at all and just silently do nothing.

I have lost real hours to every bug on this list. The `on_member_join` that
never fired because I forgot the `members` intent. The cog that "loaded
fine" because `load_extension` was never awaited. The `time.sleep(2)` inside
a command that froze the whole bot for everyone. None of these show up until
the bot is running in a real server, and half of them do not even throw an
error. cogdoctor reads your code with Python's `ast` module — it never
imports or runs your bot — and reports them with `file:line` and a fix hint.

## Try it on the bundled examples

```bash
pip install git+https://github.com/codewithkrrish/cogdoctor.git
cogdoctor path/to/your-bot
```

No install, from a clone:

```bash
git clone https://github.com/codewithkrrish/cogdoctor.git
cd cogdoctor
PYTHONPATH=src python3 -m cogdoctor examples/broken_bot
```

That broken example is a tiny bot with the usual silent bugs. Real output:

```text
cogs/fun.py
  7: error CD001 cog Fun has no setup() function
      -> load_extension() will fail; add: async def setup(bot): await bot.add_cog(...)
  12: warning CD030 2 command(s) but no error handler anywhere
      -> add an on_command_error listener or cog_command_error so users get a reply instead of silence
  13: warning CD010 time.sleep() blocks the event loop inside an async handler
      -> await asyncio.sleep(...) instead
  19: warning CD010 requests.get() blocks the event loop inside an async handler
      -> use an async HTTP client (aiohttp) or asyncio.to_thread
  21: warning CD060 bare except: pass swallows every error, including KeyboardInterrupt and real bugs
      -> catch the specific exception, or at least log it
  25: error CD040 on_member_join needs the members intent, which is never enabled
      -> set intents.members = True and enable the privileged intent in the developer portal, or this listener silently never fires

main.py
  13: error CD011 load_extension() returns a coroutine that is never awaited
      -> await it - without that, this line does nothing

cogdoctor: 2 file(s), 1 cog(s), 2 command(s), 1 listener(s) - 3 error(s), 4 warning(s), 0 info
```

`examples/good_bot` is the same bot fixed; cogdoctor reports no problems
there and exits 0.

## What it checks

| Code | Severity | Problem |
| --- | --- | --- |
| CD001 | error | Cog class has no `setup()` — `load_extension` will fail |
| CD002 | error | `setup()` is not `async` (discord.py 2.x needs async setup) |
| CD003 | error | `setup()` never calls `bot.add_cog(...)` |
| CD010 | warning | Blocking call in an async handler: `time.sleep`, `requests.*`, `urllib.request.urlopen`, `input()` (import aliases like `from time import sleep` are resolved) |
| CD011 | error | Coroutine never awaited: `add_cog`, `load_extension`, `unload_extension`, `reload_extension`, `tree.sync` |
| CD020 | error | Duplicate command name or alias across cogs (explicit `name=` and `aliases=` included) |
| CD030 | warning | Commands exist but no error handler anywhere (`on_command_error`, `cog_command_error`, `@command.error`) |
| CD040 | error | Listener needs a privileged intent that is never enabled (`on_message` → `message_content`, `on_member_join` → `members`, `on_presence_update` → `presences`, and friends) |
| CD041 | info | Privileged-intent listener, but no intents setup found in the scanned files |
| CD050 | error | Hardcoded string shaped like a Discord bot token |
| CD060 | warning | Bare `except: pass` swallowing every error |
| CD070 | error | Command or listener callback is a plain `def`, not `async def` |
| CD100 | error | File does not parse as Python |

Run `cogdoctor --list-rules` for the same list in your terminal.

## Usage

```bash
cogdoctor .                              # scan the current folder
cogdoctor bot/ cogs/                     # several folders/files at once
cogdoctor bot/ --format json             # machine-readable report
cogdoctor bot/ --ignore CD030,CD060      # skip rules you have decided about
cogdoctor bot/ --exclude 'old/*'         # skip paths by glob
cogdoctor bot/ --fail-on warning         # warnings fail CI too
cogdoctor bot/ --no-hints                # just the findings, no fix hints
```

Exit codes are CI-friendly: `0` clean (warnings allowed unless
`--fail-on warning`), `1` findings at or above the `--fail-on` level, `2`
usage or IO problems (missing path, bad rule code, no Python files found,
broken config).

### Config file

Drop a `cogdoctor.toml` in your bot folder so the whole team scans the same
way:

```toml
ignore = ["CD030"]
exclude = ["old/*", "experiments/*"]
```

A `[tool.cogdoctor]` table works too. `--config path/to/file.toml` points at
a specific file; `--ignore` and `--exclude` on the command line add to it.

### In CI

```yaml
- name: Check the bot before it embarrasses us
  run: |
    pip install git+https://github.com/codewithkrrish/cogdoctor.git
    cogdoctor bot/ --fail-on warning
```

## Limitations

Honest ones, because a linter that cries wolf gets uninstalled:

- It is a static check, not a type checker. Commands built dynamically
  (loops, factories, `bot.add_command(...)` with computed names) are
  invisible to it.
- Intent detection merges every intents setup it finds across the scanned
  files. If you build intents in a file outside the scanned folder, you get
  the CD041 info note instead of a verdict — scan the whole bot folder.
- CD010 only flags blocking calls written directly inside an `async def`.
  A sync helper called from a coroutine is your call to judge; it might be
  running in `asyncio.to_thread` for all cogdoctor knows.
- Only discord.py conventions are understood. Other libraries (nextcord,
  disnake, py-cord) share most of them, so it mostly works there too, but
  that is luck, not a promise.

## Project structure

```text
src/cogdoctor/
  scanner.py   AST walking and every check
  rules.py     rule codes, severities, event -> intent map
  config.py    cogdoctor.toml loading
  report.py    text and JSON reports
  cli.py       argument parsing and exit codes
examples/
  broken_bot/  a bot with the usual silent bugs
  good_bot/    the same bot, fixed
tests/         36 unittest cases (also run under pytest)
```

## Tests

```bash
python3 -m unittest discover -s tests
# or, if you have pytest:
python3 -m pytest
```

## License

MIT. See [LICENSE](LICENSE).

Built by [Krrish](https://github.com/codewithkrrish) —
[@espreesio](https://www.instagram.com/espreesio) on Instagram. I run a few
Discord bots of my own; this is the check I wish had existed before each of
the bugs above cost me an evening.
