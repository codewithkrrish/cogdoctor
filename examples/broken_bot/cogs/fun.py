import time

import requests
from discord.ext import commands


class Fun(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command()
    async def ping(self, ctx):
        time.sleep(2)  # freezes every other command for 2 seconds
        await ctx.send("pong")

    @commands.command()
    async def joke(self, ctx):
        try:
            data = requests.get("https://example.com/joke").json()
            await ctx.send(data["joke"])
        except:
            pass

    @commands.Cog.listener()
    async def on_member_join(self, member):
        # Needs the members intent, which main.py never enables.
        channel = member.guild.system_channel
        if channel:
            await channel.send(f"welcome {member.mention}")


# No setup() at all: load_extension("cogs.fun") would fail even if awaited.
