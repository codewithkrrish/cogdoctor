"""Rule tests: each rule fires on bad code and stays quiet on good code.

Fixtures are written to a temp folder per test instead of checked in, so
the deliberately-broken snippets never get imported by anything.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from cogdoctor.cli import main
from cogdoctor.config import ConfigError, load_config, parse_rule_codes
from cogdoctor.scanner import scan

GOOD_COG = '''
from discord.ext import commands


class Fun(commands.Cog):
    @commands.command()
    async def ping(self, ctx):
        await ctx.send("pong")

    async def cog_command_error(self, ctx, error):
        await ctx.send(str(error))


async def setup(bot):
    await bot.add_cog(Fun(bot))
'''


class CogdoctorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, relpath, source):
        path = self.root / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
        return path

    def rules(self, **kwargs):
        result = scan([self.root], base=self.root, **kwargs)
        return result, [f.rule for f in result.findings]

    # -- setup rules ------------------------------------------------------
    def test_good_cog_is_clean(self):
        self.write("cogs/fun.py", GOOD_COG)
        result, rules = self.rules()
        self.assertEqual(rules, [])
        self.assertEqual(result.cogs_found, 1)
        self.assertEqual(result.commands_found, 1)

    def test_missing_setup(self):
        self.write("fun.py", GOOD_COG.split("async def setup")[0])
        _, rules = self.rules()
        self.assertIn("CD001", rules)

    def test_sync_setup(self):
        self.write("fun.py", GOOD_COG.replace(
            "async def setup(bot):\n    await bot.add_cog(Fun(bot))",
            "def setup(bot):\n    bot.add_cog(Fun(bot))"))
        _, rules = self.rules()
        self.assertIn("CD002", rules)
        self.assertIn("CD011", rules)  # the un-awaited add_cog too

    def test_setup_without_add_cog(self):
        self.write("fun.py", GOOD_COG.replace(
            "await bot.add_cog(Fun(bot))", "print('loaded, honest')"))
        _, rules = self.rules()
        self.assertIn("CD003", rules)

    def test_non_cog_file_needs_no_setup(self):
        self.write("helpers.py", "def add(a, b):\n    return a + b\n")
        _, rules = self.rules()
        self.assertEqual(rules, [])

    # -- blocking / unawaited ---------------------------------------------
    def test_blocking_calls_in_async(self):
        self.write("fun.py", '''
import time
import requests
from time import sleep
from discord.ext import commands


class Fun(commands.Cog):
    @commands.command()
    async def slow(self, ctx):
        time.sleep(1)
        sleep(1)
        requests.get("https://example.com")
        input("name? ")

    async def cog_command_error(self, ctx, error):
        pass


async def setup(bot):
    await bot.add_cog(Fun(bot))
''')
        result, rules = self.rules()
        self.assertEqual(rules.count("CD010"), 4)

    def test_blocking_call_in_sync_helper_is_fine(self):
        self.write("fun.py", GOOD_COG + '''

import time


def sync_helper():
    time.sleep(1)  # meant to run in a thread; not our business
''')
        _, rules = self.rules()
        self.assertNotIn("CD010", rules)

    def test_unawaited_load_extension_and_tree_sync(self):
        self.write("main.py", '''
async def main(bot):
    bot.load_extension("cogs.fun")
    bot.tree.sync()
    await bot.load_extension("cogs.other")
    db.sync()
''')
        _, rules = self.rules()
        self.assertEqual(rules.count("CD011"), 2)

    # -- commands -----------------------------------------------------------
    def test_duplicate_command_names_and_aliases(self):
        self.write("a.py", GOOD_COG)
        self.write("b.py", GOOD_COG.replace("class Fun", "class FunTwo")
                   .replace("Fun(bot)", "FunTwo(bot)"))
        _, rules = self.rules()
        self.assertIn("CD020", rules)

    def test_alias_colliding_with_name(self):
        self.write("a.py", GOOD_COG.replace(
            "@commands.command()", '@commands.command(aliases=["pong"])'))
        self.write("b.py", GOOD_COG.replace("class Fun", "class Other")
                   .replace("Fun(bot)", "Other(bot)")
                   .replace("async def ping", "async def pong"))
        _, rules = self.rules()
        self.assertIn("CD020", rules)

    def test_explicit_name_wins_over_function_name(self):
        self.write("a.py", GOOD_COG.replace(
            "@commands.command()", '@commands.command(name="ping")')
            .replace("async def ping", "async def ping_cmd"))
        self.write("b.py", GOOD_COG.replace("class Fun", "class Other")
                   .replace("Fun(bot)", "Other(bot)"))
        _, rules = self.rules()
        self.assertIn("CD020", rules)

    def test_click_command_is_not_a_bot_command(self):
        self.write("cli.py", '''
import click


@click.command()
def hello():
    pass
''')
        result, rules = self.rules()
        self.assertEqual(result.commands_found, 0)
        self.assertEqual(rules, [])

    def test_sync_command_callback(self):
        self.write("fun.py", GOOD_COG.replace(
            "async def ping", "def ping"))
        _, rules = self.rules()
        self.assertIn("CD070", rules)

    def test_no_error_handler(self):
        self.write("fun.py", GOOD_COG.replace(
            "    async def cog_command_error(self, ctx, error):\n"
            "        await ctx.send(str(error))\n", ""))
        _, rules = self.rules()
        self.assertIn("CD030", rules)

    def test_command_error_decorator_counts_as_handler(self):
        self.write("fun.py", '''
from discord.ext import commands


class Fun(commands.Cog):
    @commands.command()
    async def ping(self, ctx):
        await ctx.send("pong")

    @ping.error
    async def ping_error(self, ctx, error):
        await ctx.send(str(error))


async def setup(bot):
    await bot.add_cog(Fun(bot))
''')
        _, rules = self.rules()
        self.assertNotIn("CD030", rules)

    # -- intents --------------------------------------------------------------
    def _member_listener_bot(self, main_source):
        self.write("main.py", main_source)
        self.write("cogs/greet.py", '''
from discord.ext import commands


class Greet(commands.Cog):
    @commands.Cog.listener()
    async def on_member_join(self, member):
        pass


async def setup(bot):
    await bot.add_cog(Greet(bot))
''')

    def test_listener_without_intent(self):
        self._member_listener_bot(
            "import discord\n"
            "intents = discord.Intents.default()\n"
            "bot = commands.Bot(intents=intents)\n")
        _, rules = self.rules()
        self.assertIn("CD040", rules)

    def test_listener_with_intent_enabled(self):
        self._member_listener_bot(
            "import discord\n"
            "intents = discord.Intents.default()\n"
            "intents.members = True\n")
        _, rules = self.rules()
        self.assertNotIn("CD040", rules)
        self.assertNotIn("CD041", rules)

    def test_intents_all_covers_everything(self):
        self._member_listener_bot(
            "import discord\nintents = discord.Intents.all()\n")
        _, rules = self.rules()
        self.assertNotIn("CD040", rules)

    def test_intents_constructor_kwargs(self):
        self._member_listener_bot(
            "import discord\n"
            "intents = discord.Intents(members=True, message_content=True)\n")
        _, rules = self.rules()
        self.assertNotIn("CD040", rules)

    def test_no_intents_setup_anywhere_is_info(self):
        self._member_listener_bot("bot = make_bot()\n")
        result, rules = self.rules()
        self.assertIn("CD041", rules)
        self.assertNotIn("CD040", rules)

    def test_on_message_needs_message_content(self):
        self.write("main.py", '''
import discord
from discord.ext import commands

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


@bot.event
async def on_message(message):
    pass
''')
        _, rules = self.rules()
        self.assertIn("CD040", rules)

    # -- tokens, bare except, syntax -----------------------------------------
    def test_hardcoded_token(self):
        # Built from pieces on purpose: a real-shaped literal in this repo
        # would trip GitHub secret scanning, which is rather the point.
        fake = "A" * 24 + "." + "B" * 6 + "." + "C" * 30
        self.write("main.py", f'TOKEN = "{fake}"\n')
        _, rules = self.rules()
        self.assertIn("CD050", rules)

    def test_env_token_is_fine(self):
        self.write("main.py",
                   'import os\nTOKEN = os.environ["DISCORD_TOKEN"]\n')
        _, rules = self.rules()
        self.assertEqual(rules, [])

    def test_bare_except_pass(self):
        self.write("x.py", "try:\n    f()\nexcept:\n    pass\n")
        _, rules = self.rules()
        self.assertIn("CD060", rules)

    def test_specific_except_is_fine(self):
        self.write("x.py",
                   "try:\n    f()\nexcept ValueError:\n    pass\n")
        _, rules = self.rules()
        self.assertNotIn("CD060", rules)

    def test_syntax_error_reported_not_raised(self):
        self.write("broken.py", "def nope(:\n")
        self.write("fine.py", "x = 1\n")
        result, rules = self.rules()
        self.assertIn("CD100", rules)
        self.assertEqual(result.files_scanned, 2)

    def test_exclude_glob_and_skip_dirs(self):
        self.write("old/bot.py", "try:\n    f()\nexcept:\n    pass\n")
        self.write("__pycache__/cached.py", "try:\n    f()\nexcept:\n    pass\n")
        _, rules = self.rules(excludes=["old/*"])
        self.assertEqual(rules, [])


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, relpath, source):
        path = self.root / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
        return path

    def test_exit_codes(self):
        self.write("fun.py", GOOD_COG)
        self.assertEqual(main([str(self.root)]), 0)
        self.write("bad.py", "def nope(:\n")
        self.assertEqual(main([str(self.root)]), 1)
        self.assertEqual(main([str(self.root / "missing")]), 2)

    def test_warning_only_passes_unless_fail_on_warning(self):
        self.write("x.py", "try:\n    f()\nexcept:\n    pass\n")
        self.assertEqual(main([str(self.root)]), 0)
        self.assertEqual(
            main([str(self.root), "--fail-on", "warning"]), 1)
        self.assertEqual(
            main([str(self.root), "--fail-on", "never"]), 0)

    def test_ignore_flag_and_unknown_code(self):
        self.write("x.py", "try:\n    f()\nexcept:\n    pass\n")
        self.assertEqual(
            main([str(self.root), "--ignore", "CD060",
                  "--fail-on", "warning"]), 0)
        self.assertEqual(main([str(self.root), "--ignore", "CD999"]), 2)

    def test_json_format(self, capsys=None):
        # unittest has no capsys; capture by hand.
        import contextlib
        import io
        self.write("fun.py", GOOD_COG.split("async def setup")[0])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main([str(self.root), "--format", "json"])
        payload = json.loads(out.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(payload["cogs_found"], 1)
        self.assertTrue(any(f["rule"] == "CD001"
                            for f in payload["findings"]))

    def test_config_file_ignore_and_exclude(self):
        self.write("x.py", "try:\n    f()\nexcept:\n    pass\n")
        self.write("cogdoctor.toml", 'ignore = ["CD060"]\n')
        self.assertEqual(
            main([str(self.root), "--fail-on", "warning"]), 0)

    def test_bad_config_is_usage_error(self):
        self.write("x.py", "x = 1\n")
        self.write("cogdoctor.toml", 'ignore = ["NOPE"]\n')
        self.assertEqual(main([str(self.root)]), 2)
        with self.assertRaises(ConfigError):
            parse_rule_codes("CD001,XYZ")

    def test_empty_folder_is_usage_error(self):
        self.assertEqual(main([str(self.root)]), 2)

    def test_list_rules(self):
        self.assertEqual(main(["--list-rules"]), 0)

    def test_load_config_tool_table(self):
        path = self.write("cogdoctor.toml",
                          '[tool.cogdoctor]\nignore = ["CD030"]\n'
                          'exclude = ["old/*"]\n')
        config = load_config(path)
        self.assertEqual(config.ignore, {"CD030"})
        self.assertEqual(config.exclude, ["old/*"])


if __name__ == "__main__":
    unittest.main()
