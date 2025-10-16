import os
from typing import Optional

import discord
from discord.ext import commands
from dotenv import load_dotenv

from pang import get_player, looks_like_url, cookie_status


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


async def notify_user(
    ctx: commands.Context,
    content: Optional[str] = None,
    *,
    embed: Optional[discord.Embed] = None,
    reaction: Optional[str] = None,
    fallback_delete_after: float = 10.0,
):
    """DM-only notification; falls back to short-lived channel message."""
    sent_dm = False
    try:
        if content or embed:
            await ctx.author.send(content=content, embed=embed)
            sent_dm = True
    except Exception:
        pass

    if not sent_dm and (content or embed):
        try:
            await ctx.reply(content=content, embed=embed, delete_after=fallback_delete_after)
        except Exception:
            pass

    if reaction:
        try:
            await ctx.message.add_reaction(reaction)
        except Exception:
            pass


@bot.command(name="h", aliases=["help", "คำสั่ง"])  # .h, .help, .คำสั่ง
async def help_cmd(ctx: commands.Context):
    lines = [
        "รายการคำสั่ง:",
        ".h, .คำสั่ง - ดูคำสั่ง",
        ".p, .play <ลิงก์/ชื่อเพลง> - เล่นเพลงหรือเพิ่มเข้าคิว",
        ".pl, .playlist <ลิงก์เพลย์ลิสต์> - เพิ่มเพลย์ลิสต์ (สูงสุด 50 เพลง)",
        ".q, .queue - ดูคิวเพลง",
        ".s, .skip - ข้ามเพลง",
        ".c, .clear - ลบคิวทั้งหมดและหยุดเพลง",
        ".l, .leave - ให้บอทออกจากห้องเสียง",
        ".pu, .pause - หยุดชั่วคราว",
        ".r, .resume - เล่นต่อ",
        "หมายเหตุ: บอทจะ DM แจ้งเฉพาะคุณเพื่อลดการรบกวนคนอื่น",
    ]
    await notify_user(ctx, "\n".join(lines), reaction="📬")


@bot.command(name="p", aliases=["play"])  # .p <query>
async def play_cmd(ctx: commands.Context, *, query: Optional[str] = None):
    if not query:
        return await notify_user(ctx, "โปรดระบุลิงก์หรือชื่อเพลง เช่น .p ลาลาลา", reaction="⚠️")

    channel = ensure_author_in_voice(ctx)
    if not channel:
        return await notify_user(ctx, "คุณต้องอยู่ในห้องเสียงก่อนนะ", reaction="⚠️")

    player = get_player(bot, ctx.guild)
    await player.connect(channel)
    try:
        track = await player.enqueue_query(query, requester=ctx.author.id)
    except Exception as e:
        msg = str(e)
        if "Sign in to confirm you're not a bot" in msg or "Sign in to confirm you’re not a bot" in msg:
            hint = (
                "YouTube ขอให้ยืนยันตัวตน/ล็อกอิน ทำให้ดึงเสียงไม่ได้.\n"
                "ตั้งค่าอย่างใดอย่างหนึ่งใน .env แล้วรันใหม่:\n"
                "- YTDLP_COOKIES_TEXT=<เนื้อหา cookies แบบ Netscape> (Render แนะนำ)\n"
                "- หรือ YTDLP_COOKIES_FILE=/app/cookies.txt (mount ไฟล์ cookies)\n"
                "- หรือ YTDLP_COOKIES_BROWSER=chrome:Default (ใช้เฉพาะตอน dev ในเครื่อง)\n"
                "ดูวิธีส่ง cookies: https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp"
            )
            return await notify_user(ctx, hint, reaction="⚠️")
        return await notify_user(ctx, f"เกิดข้อผิดพลาดจาก yt-dlp: {msg}", reaction="⚠️")

    items = list(player.queue._queue)  # snapshot of queue after enqueue
    now = player.current
    next_item = None
    if now:
        if items:
            next_item = items[0]
    else:
        if len(items) >= 2:
            next_item = items[1]

    embed = discord.Embed(title="เพิ่มเพลงเข้าคิวแล้ว", color=0x2ecc71)
    embed.add_field(name="เพลง", value=track.title, inline=False)
    if now:
        embed.add_field(name="กำลังเล่น", value=now.title, inline=False)
    if next_item:
        embed.add_field(name="ถัดไป", value=next_item.title, inline=False)
    await notify_user(ctx, embed=embed, reaction="📩")


@bot.command(name="pl", aliases=["playlist"])  # .pl <playlist_url>
async def playlist_cmd(ctx: commands.Context, *, url: Optional[str] = None):
    if not url or not looks_like_url(url):
        return await notify_user(ctx, "โปรดใส่ลิงก์เพลย์ลิสต์ เช่น .pl https://youtube.com/...", reaction="⚠️")

    channel = ensure_author_in_voice(ctx)
    if not channel:
        return await notify_user(ctx, "คุณต้องอยู่ในห้องเสียงก่อนนะ", reaction="⚠️")

    player = get_player(bot, ctx.guild)
    await player.connect(channel)
    try:
        tracks = await player.enqueue_playlist(url, requester=ctx.author.id, limit=50)
    except Exception as e:
        msg = str(e)
        if "Sign in to confirm you're not a bot" in msg or "Sign in to confirm you’re not a bot" in msg:
            hint = (
                "YouTube ขอให้ยืนยันตัวตน/ล็อกอิน ทำให้ดึงเพลย์ลิสต์ไม่ได้.\n"
                "ตั้งค่าอย่างใดอย่างหนึ่งใน .env:\n"
                "- YTDLP_COOKIES_TEXT=<เนื้อหา cookies แบบ Netscape> (Render แนะนำ)\n"
                "- หรือ YTDLP_COOKIES_FILE=/app/cookies.txt (mount ไฟล์ cookies)\n"
                "- หรือ YTDLP_COOKIES_BROWSER=chrome:Default (dev เท่านั้น)\n"
                "คู่มือ: https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp"
            )
            return await notify_user(ctx, hint, reaction="⚠️")
        return await notify_user(ctx, f"เกิดข้อผิดพลาดจาก yt-dlp: {msg}", reaction="⚠️")

    now = player.current
    try:
        next_item = player.queue._queue[0]  # type: ignore[index]
    except Exception:
        next_item = None

    embed = discord.Embed(title="เพิ่มเพลย์ลิสต์แล้ว", description=f"ทั้งหมด {len(tracks)} เพลง (จำกัด 50)", color=0x3498db)
    if now:
        embed.add_field(name="กำลังเล่น", value=now.title, inline=False)
    if next_item:
        embed.add_field(name="ถัดไป", value=next_item.title, inline=False)
    await notify_user(ctx, embed=embed, reaction="📩")


@bot.command(name="q", aliases=["queue"])  # .q
async def queue_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    items = list(player.queue._queue)  # type: ignore[attr-defined]

    if player.current is None and not items:
        return await notify_user(ctx, "ตอนนี้ไม่มีเพลงในคิว", reaction="ℹ️")

    lines = []
    if player.current:
        lines.append(f"กำลังเล่น: {player.current.title}")
    if items:
        lines.append("ถัดไป:")
        for i, t in enumerate(items[:10], start=1):
            lines.append(f"{i}. {t.title}")
        if len(items) > 10:
            lines.append(f"...และอีก {len(items) - 10} เพลง")
    await notify_user(ctx, "\n".join(lines), reaction="📬")


@bot.command(name="s", aliases=["skip"])  # .s
async def skip_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    if await player.skip():
        await notify_user(ctx, "ข้ามเพลงแล้ว", reaction="⏭️")
    else:
        await notify_user(ctx, "ไม่มีเพลงที่กำลังเล่นอยู่", reaction="⚠️")


@bot.command(name="c", aliases=["clear"])  # .c
async def clear_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    n = await player.clear()
    await notify_user(ctx, f"ลบคิวแล้ว {n} เพลง และหยุดการเล่น", reaction="🗑️")


@bot.command(name="l", aliases=["leave"])  # .l
async def leave_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    await player.stop_and_disconnect()
    await notify_user(ctx, "ออกจากห้องเสียงแล้ว", reaction="👋")


@bot.command(name="pu", aliases=["pause"])  # .pu
async def pause_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    if await player.pause():
        await notify_user(ctx, "หยุดเล่นชั่วคราว", reaction="⏸️")
    else:
        await notify_user(ctx, "ไม่มีการเล่นอยู่หรือหยุดไม่ได้", reaction="⚠️")


@bot.command(name="r", aliases=["resume"])  # .r
async def resume_cmd(ctx: commands.Context):
    player = get_player(bot, ctx.guild)
    if await player.resume():
        await notify_user(ctx, "เล่นต่อแล้ว", reaction="▶️")
    else:
        await notify_user(ctx, "ไม่มีเพลงที่หยุดไว้", reaction="⚠️")


@bot.command(name="diag")
async def diag_cmd(ctx: commands.Context):
    """แสดงสถานะ cookies ของ yt-dlp และ intents แบบย่อ (DM เท่านั้น)."""
    cs = cookie_status()
    lines = [
        f"yt-dlp cookies method: {cs.get('method')}",
    ]
    if cs.get("file"):
        lines.append(f"cookies file path: {cs.get('file')}")
    if cs.get("browser"):
        lines.append(f"cookies browser: {cs.get('browser')}")
    lines.append(f"message_content intent: {bot.intents.message_content}")
    await notify_user(ctx, "\n".join(lines), reaction="🧪")


def main():
    if not TOKEN:
        raise SystemExit("DISCORD_TOKEN ไม่ถูกตั้งค่าใน .env")
    bot.run(TOKEN)


if __name__ == "__main__":
    main()
