import os
import asyncio
from typing import Optional

import discord
from discord.ext import commands
from dotenv import load_dotenv

from pang import get_player, looks_like_url


load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")


intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.members = False
intents.voice_states = True

bot = commands.Bot(command_prefix='.', intents=intents, help_command=None)


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")
    print("------")


def ensure_author_in_voice(ctx: commands.Context) -> Optional[discord.VoiceChannel]:
    if not ctx.author or not isinstance(ctx.author, discord.Member) or not ctx.author.voice or not ctx.author.voice.channel:
        return None
    return ctx.author.voice.channel


@bot.command(name="h", aliases=["help", "คำสั่ง"])  # .h, .help, .คำสั่ง
async def help_cmd(ctx: commands.Context):
    lines = [
        "รายการคำสั่ง:",
        ".h, .คำสั่ง - ดูคำสั่ง",
        ".p, .play <ลิงก์/ชื่อเพลง> - เล่นเพลงหรือเพิ่มเข้าคิว",
        ".pl, .playlist <ลิงก์เพลย์ลิสต์> - เพิ่มทั้งเพลย์ลิสต์",
        ".q, .queue - ดูคิวเพลง",
        ".s, .skip - ข้ามเพลง",
        ".c, .clear - ลบคิวทั้งหมดและหยุดเพลง",
        ".l, .leave - ให้บอทออกจากห้องเสียง",
        ".pu, .pause - หยุดชั่วคราว",
        ".r, .resume - เล่นต่อ",
    ]
    await ctx.reply("\n".join(lines))


@bot.command(name="p", aliases=["play"])  # .p <query>
async def play_cmd(ctx: commands.Context, *, query: Optional[str] = None):
    if not query:
        return await ctx.reply("โปรดระบุลิงก์หรือชื่อเพลง เช่น .p ลาลาลา")

    channel = ensure_author_in_voice(ctx)
    if not channel:
        return await ctx.reply("คุณต้องอยู่ในห้องเสียงก่อนนะ")

    player = get_player(bot, ctx.guild)
    await player.connect(channel)
    track = await player.enqueue_query(query, requester=str(ctx.author))
    await ctx.reply(f"เพิ่มเข้า คิว: {track.title}")


@bot.command(name="pl", aliases=["playlist"])  # .pl <playlist_url>
async def playlist_cmd(ctx: commands.Context, *, url: Optional[str] = None):
    if not url or not looks_like_url(url):
        return await ctx.reply("โปรดใส่ลิงก์เพลย์ลิสต์ เช่น .pl https://youtube.com/...")

    channel = ensure_author_in_voice(ctx)
    if not channel:
        return await ctx.reply("คุณต้องอยู่ในห้องเสียงก่อนนะ")

    player = get_player(bot, ctx.guild)
    await player.connect(channel)

    msg = await ctx.reply("กำลังเพิ่มเพลย์ลิสต์ โปรดรอสักครู่...")
    tracks = await player.enqueue_playlist(url, requester=str(ctx.author))
    await msg.edit(content=f"เพิ่มเพลย์ลิสต์แล้วทั้งหมด {len(tracks)} เพลง")


@bot.command(name="q", aliases=["queue"])  # .q
async def queue_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    items = list(player.queue._queue)  # type: ignore[attr-defined]

    if player.current is None and not items:
        return await ctx.reply("ตอนนี้ไม่มีเพลงในคิว")

    lines = []
    if player.current:
        lines.append(f"กำลังเล่น: {player.current.title}")
    if items:
        lines.append("ถัดไป:")
        for i, t in enumerate(items[:10], start=1):
            lines.append(f"{i}. {t.title}")
        if len(items) > 10:
            lines.append(f"...และอีก {len(items) - 10} เพลง")
    await ctx.reply("\n".join(lines))


@bot.command(name="s", aliases=["skip"])  # .s
async def skip_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    if await player.skip():
        await ctx.reply("ข้ามเพลงแล้ว")
    else:
        await ctx.reply("ไม่มีเพลงที่กำลังเล่นอยู่")


@bot.command(name="c", aliases=["clear"])  # .c
async def clear_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    n = await player.clear()
    await ctx.reply(f"ลบคิวแล้ว {n} เพลง และหยุดการเล่น")


@bot.command(name="l", aliases=["leave"])  # .l
async def leave_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    await player.stop_and_disconnect()
    await ctx.reply("ออกจากห้องเสียงแล้ว")


@bot.command(name="pu", aliases=["pause"])  # .pu
async def pause_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    if await player.pause():
        await ctx.reply("หยุดเล่นชั่วคราว")
    else:
        await ctx.reply("ไม่มีการเล่นอยู่หรือหยุดไม่ได้")


@bot.command(name="r", aliases=["resume"])  # .r
async def resume_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    if await player.resume():
        await ctx.reply("เล่นต่อแล้ว")
    else:
        await ctx.reply("ไม่มีเพลงที่หยุดไว้")


def main():
    if not TOKEN:
        raise SystemExit("DISCORD_TOKEN ไม่ถูกตั้งค่าใน .env")
    bot.run(TOKEN)


if __name__ == "__main__":
    main()

