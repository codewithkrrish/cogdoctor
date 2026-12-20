import asyncio

from discord.ext import commands


class Fun(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command()
    async def ping(self, ctx):
        await asyncio.sleep(0)  # placeholder for real async work
        await ctx.send("pong")

    @commands.Cog.listener()
    async def on_member_join(self, member):
        channel = member.guild.system_channel
        if channel:
            await channel.send(f"welcome {member.mention}")


async def setup(bot):
    await bot.add_cog(Fun(bot))
