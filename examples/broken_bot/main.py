"""A bot with the usual silent bugs. Run cogdoctor on this folder."""

import os

import discord
from discord.ext import commands

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


async def main():
    bot.load_extension("cogs.fun")  # never awaited: cog silently missing
    await bot.start(os.environ["DISCORD_TOKEN"])


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
