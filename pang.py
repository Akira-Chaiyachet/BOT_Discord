import asyncio
import os
import re
import base64
from dataclasses import dataclass
from typing import Optional, List, Dict

import discord
from discord import VoiceChannel
from discord.ext import commands
import yt_dlp as yt_dlp


# Basic URL detector
_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def looks_like_url(text: str) -> bool:
    return bool(_URL_RE.match(text.strip()))


# yt-dlp configurations
BASE_YTDL_OPTS = {
    "format": "bestaudio/best",
    "quiet": True,
    "default_search": "auto",
    "source_address": "0.0.0.0",
    "retries": 3,
    "socket_timeout": 20,
    # Prefer web client to reduce oddities
    "extractor_args": {
        "youtube": {
            "player_client": ["web"],
        }
    },
}


def _cookie_opts() -> dict:
    opts: dict = {}
    cookie_file = os.getenv("YTDLP_COOKIES_FILE")
    cookies_b64 = os.getenv("YTDLP_COOKIES_B64")
    cookies_text = os.getenv("YTDLP_COOKIES_TEXT")
    browser = os.getenv("YTDLP_COOKIES_BROWSER")

    # 1) Explicit cookie file path
    if cookie_file and os.path.exists(cookie_file):
        opts["cookiefile"] = cookie_file
        return opts

    # 2) Cookies provided as base64-encoded text (best for Render; preserves newlines)
    if cookies_b64:
        target_path = os.getenv("YTDLP_COOKIES_TEXT_PATH", "/tmp/yt_cookies.txt")
        try:
            data = base64.b64decode(cookies_b64)
            with open(target_path, "wb") as f:
                f.write(data)
            opts["cookiefile"] = target_path
            if os.getenv("YTDLP_DEBUG") in ("1", "true", "True"):
                print(f"yt-dlp cookies: using B64 -> {target_path}")
            return opts
        except Exception as e:
            print(f"Failed to decode YTDLP_COOKIES_B64: {e}")

    # 3) Cookies provided directly as env text (Render secrets allow multiline)
    if cookies_text:
        target_path = os.getenv("YTDLP_COOKIES_TEXT_PATH", "/tmp/yt_cookies.txt")
        try:
            with open(target_path, "w", encoding="utf-8") as f:
                f.write(cookies_text)
            opts["cookiefile"] = target_path
            if os.getenv("YTDLP_DEBUG") in ("1", "true", "True"):
                print(f"yt-dlp cookies: using TEXT -> {target_path}")
            return opts
        except Exception as e:
            print(f"Failed to write cookies text to file: {e}")

    # 4) Read directly from a local browser profile (dev-only; not for cloud)
    if browser:
        parts = [p for p in browser.split(":") if p]
        if len(parts) >= 2:
            opts["cookiesfrombrowser"] = (parts[0], parts[1])
        elif len(parts) == 1:
            opts["cookiesfrombrowser"] = (parts[0],)
        if os.getenv("YTDLP_DEBUG") in ("1", "true", "True"):
            print(f"yt-dlp cookies: using BROWSER -> {opts.get('cookiesfrombrowser')}")
    return opts


def cookie_status() -> dict:
    """Return a small status dict about cookie configuration for diagnostics."""
    status = {
        "method": "none",
        "file": None,
        "browser": None,
    }
    cookie_file = os.getenv("YTDLP_COOKIES_FILE")
    if cookie_file and os.path.exists(cookie_file):
        status["method"] = "file"
        status["file"] = cookie_file
        return status
    if os.getenv("YTDLP_COOKIES_B64"):
        status["method"] = "b64"
        status["file"] = os.getenv("YTDLP_COOKIES_TEXT_PATH", "/tmp/yt_cookies.txt")
        return status
    if os.getenv("YTDLP_COOKIES_TEXT"):
        status["method"] = "text"
        status["file"] = os.getenv("YTDLP_COOKIES_TEXT_PATH", "/tmp/yt_cookies.txt")
        return status
    browser = os.getenv("YTDLP_COOKIES_BROWSER")
    if browser:
        status["method"] = "browser"
        status["browser"] = browser
        return status
    return status


def _build_ytdl_opts(*, playlist: bool, limit: Optional[int] = None, extract_flat: Optional[str] = None) -> dict:
    opts = dict(BASE_YTDL_OPTS)
    if playlist:
        opts["noplaylist"] = False
        if extract_flat:
            opts["extract_flat"] = extract_flat
        if limit and limit > 0:
            opts["playlistend"] = int(limit)
    else:
        opts["noplaylist"] = True
    # Merge cookie options
    opts.update(_cookie_opts())
    return opts


FFMPEG_BEFORE_OPTS = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
FFMPEG_OPTIONS = "-vn"


@dataclass
class Track:
    title: str
    webpage_url: str
    duration: Optional[int]
    requester: Optional[int] = None  # Discord user ID


class MusicPlayer:
    """Per-guild music controller with an internal queue and player loop."""

    def __init__(self, bot: commands.Bot, guild: discord.Guild):
        self.bot = bot
        self.guild = guild
        self.queue: asyncio.Queue[Track] = asyncio.Queue()
        self.current: Optional[Track] = None
        self.voice_client: Optional[discord.VoiceClient] = None
        self._player_task: Optional[asyncio.Task] = None
        self._next = asyncio.Event()
        self._volume = 0.5
        self._lock = asyncio.Lock()

    async def connect(self, channel: VoiceChannel):
        if self.voice_client and self.voice_client.is_connected():
            if self.voice_client.channel.id != channel.id:
                await self.voice_client.move_to(channel)
        else:
            self.voice_client = await channel.connect()

    def ensure_player(self):
        if self._player_task is None or self._player_task.done():
            self._player_task = self.bot.loop.create_task(self._player_loop())

    async def enqueue_query(self, query: str, requester: Optional[int] = None) -> Track:
        info = await self._extract_single(query)
        track = Track(
            title=info.get("title") or "Unknown",
            webpage_url=info.get("webpage_url") or info.get("url"),
            duration=info.get("duration"),
            requester=requester,
        )
        await self.queue.put(track)
        self.ensure_player()
        return track

    async def enqueue_playlist(self, url: str, requester: Optional[int] = None, limit: int = 50) -> List[Track]:
        entries = await self._extract_playlist_entries(url, limit=limit)
        tracks: List[Track] = []
        for e in entries[: max(0, int(limit)) or 0]:
            webpage_url = e.get("webpage_url") or e.get("url")
            if not webpage_url:
                vid = e.get("id")
                if vid:
                    webpage_url = f"https://www.youtube.com/watch?v={vid}"
            if not webpage_url:
                continue
            title = e.get("title") or "Unknown"
            t = Track(title=title, webpage_url=webpage_url, duration=e.get("duration"), requester=requester)
            await self.queue.put(t)
            tracks.append(t)
        if tracks:
            self.ensure_player()
        return tracks

    async def skip(self) -> bool:
        if self.voice_client and self.voice_client.is_playing():
            self.voice_client.stop()
            return True
        return False

    async def clear(self) -> int:
        drained = 0
        try:
            while True:
                self.queue.get_nowait()
                self.queue.task_done()
                drained += 1
        except asyncio.QueueEmpty:
            pass
        # Also stop current
        if self.voice_client and (self.voice_client.is_playing() or self.voice_client.is_paused()):
            self.voice_client.stop()
        return drained

    async def pause(self) -> bool:
        if self.voice_client and self.voice_client.is_playing():
            self.voice_client.pause()
            return True
        return False

    async def resume(self) -> bool:
        if self.voice_client and self.voice_client.is_paused():
            self.voice_client.resume()
            return True
        return False

    async def stop_and_disconnect(self):
        await self.clear()
        if self.voice_client and self.voice_client.is_connected():
            try:
                await self.voice_client.disconnect(force=True)
            except Exception:
                pass
        self.voice_client = None
        if self._player_task and not self._player_task.done():
            self._player_task.cancel()
            try:
                await self._player_task
            except Exception:
                pass
        self._player_task = None

    async def _player_loop(self):
        await self.bot.wait_until_ready()
        while True:
            self._next.clear()
            track: Track = await self.queue.get()
            self.current = track

            if not self.voice_client or not self.voice_client.is_connected():
                # If not connected, drop the track and continue
                self.queue.task_done()
                self.current = None
                continue

            try:
                info = await self._extract_single(track.webpage_url)
                stream_url = info.get("url")
                if not stream_url:
                    raise RuntimeError("No stream URL from extractor")

                source = discord.FFmpegPCMAudio(
                    stream_url,
                    before_options=FFMPEG_BEFORE_OPTS,
                    options=FFMPEG_OPTIONS,
                )
                audio = discord.PCMVolumeTransformer(source, volume=self._volume)

                def _after_play(err: Optional[Exception]):
                    if err:
                        # Log to console; avoid raising across threads
                        print(f"Player error: {err}")
                    self.bot.loop.call_soon_threadsafe(self._next.set)

                self.voice_client.play(audio, after=_after_play)
                await self._next.wait()
            except Exception as e:
                print(f"Playback error: {e}")
            finally:
                self.queue.task_done()
                self.current = None

    async def _extract_single(self, query: str) -> dict:
        loop = asyncio.get_running_loop()

        def _work():
            opts = _build_ytdl_opts(playlist=False)
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(query, download=False)

        info = await loop.run_in_executor(None, _work)
        # If this was a search result, pick the first entry
        if info is None:
            raise RuntimeError("Extraction failed")
        if "entries" in info and isinstance(info["entries"], list) and info["entries"]:
            first = info["entries"][0]
            # Some search entries are flat; attempt to resolve webpage_url
            if not first.get("webpage_url") and first.get("id"):
                first["webpage_url"] = f"https://www.youtube.com/watch?v={first['id']}"
            return first
        return info

    async def _extract_playlist_entries(self, url: str, limit: Optional[int] = None) -> List[dict]:
        loop = asyncio.get_running_loop()

        def _work():
            opts = _build_ytdl_opts(playlist=True, limit=limit, extract_flat="in_playlist")
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(url, download=False)

        info = await loop.run_in_executor(None, _work)
        if not info:
            return []
        entries = info.get("entries") or []
        # Normalize: ensure each has webpage_url if possible
        normalized: List[dict] = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            if not e.get("webpage_url") and e.get("id"):
                e["webpage_url"] = f"https://www.youtube.com/watch?v={e['id']}"
            normalized.append(e)
        return normalized


_players: Dict[int, MusicPlayer] = {}


def get_player(bot: commands.Bot, guild: discord.Guild) -> MusicPlayer:
    player = _players.get(guild.id)
    if not player:
        player = MusicPlayer(bot, guild)
        _players[guild.id] = player
    return player
