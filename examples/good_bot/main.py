"""The same bot, fixed. cogdoctor should report no problems here."""

import asyncio
import os

import discord
from discord.ext import commands

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)


@bot.event
async def on_command_error(ctx, error):
    await ctx.send(f"Something went wrong: {error}")


async def main():
    async with bot:
        await bot.load_extension("cogs.fun")
        await bot.start(os.environ["DISCORD_TOKEN"])


if __name__ == "__main__":
    asyncio.run(main())
