import asyncio
import glob as glob_module
import logging
import os
import uuid

import yt_dlp

from config.settings import settings
from services.proxy_manager import proxy_manager
from utils.file_utils import get_temp_dir

logger = logging.getLogger(__name__)


def _find_downloaded_file(base_path: str) -> str:
    """
    Находит файл, который yt-dlp создал на основе базового пути.
    yt-dlp самостоятельно добавляет расширение и временные суффиксы
    (например video_abc.f137.mp4 → video_abc.mp4 после мержа).
    """
    matches = glob_module.glob(f"{base_path}*")
    # Отфильтровываем временные файлы yt-dlp
    finals = [
        f for f in matches
        if not any(f.endswith(s) for s in (".part", ".ytdl", ".temp"))
    ]
    if not finals:
        raise FileNotFoundError(f"Файл не найден после скачивания: {base_path}*")

    # Предпочитаем финальные форматы (mp4 в первую очередь)
    for preferred_ext in (".mp4", ".mkv", ".webm", ".mp3", ".m4a", ".ogg", ".opus"):
        for f in finals:
            if f.endswith(preferred_ext):
                return f
    return finals[0]


def _download_only(url: str, ydl_opts: dict) -> None:
    """Запускает yt-dlp для скачивания. Поиск файла — отдельно."""
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])


async def download_video(url: str, height: int, quality_label: str) -> str:
    """
    Асинхронно скачивает видео с заданной максимальной высотой.

    Стратегия формата (ffmpeg не требуется):
    1. Лучший готовый mp4 ≤ height с видео и аудио в одном файле
    2. Любой готовый формат ≤ height с видео и аудио
    3. Лучший mp4 с обоими потоками без ограничения высоты
    4. Абсолютный fallback — лучшее доступное
    """
    temp_dir = get_temp_dir()
    output_path = os.path.join(temp_dir, f"video_{uuid.uuid4().hex}")

    # Только форматы где видео+аудио уже объединены — ffmpeg не нужен.
    # YouTube отдаёт комбинированные потоки до ~720p; TikTok, Reels — обычно один файл.
    fmt_string = (
        f"best[height<={height}][ext=mp4][vcodec!=none][acodec!=none]/"
        f"best[height<={height}][vcodec!=none][acodec!=none]/"
        f"best[ext=mp4][vcodec!=none][acodec!=none]/"
        f"best[vcodec!=none][acodec!=none]/"
        f"best"
    )

    ydl_opts = {
        "format": fmt_string,
        "outtmpl": output_path,
        "quiet": True,
        "no_warnings": True,
        "nocheckcertificate": True,
        "legacy_server_connect": True,
        "proxy": proxy_manager.get(),
    }
    if os.path.exists(settings.COOKIES_FILE):
        ydl_opts["cookiefile"] = settings.COOKIES_FILE

    logger.info(f"Скачивание видео: {url} | качество={quality_label} | height<={height}")

    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _download_only, url, ydl_opts)

    file_path = _find_downloaded_file(output_path)
    logger.info(f"Видео скачано: {file_path}")
    return file_path


async def download_audio(url: str) -> str:
    """
    Скачивает лучшее аудио без конвертации (ffmpeg не нужен).
    SoundCloud → mp3 напрямую, YouTube/др. → m4a/opus в нативном формате.
    """
    temp_dir = get_temp_dir()
    output_path = os.path.join(temp_dir, f"audio_{uuid.uuid4().hex}")

    # Приоритет: mp3 → m4a → opus → что есть. Конвертации нет — ffmpeg не нужен.
    ydl_opts = {
        "format": "bestaudio[ext=mp3]/bestaudio[ext=m4a]/bestaudio[ext=opus]/bestaudio/best",
        "outtmpl": output_path,
        "quiet": True,
        "no_warnings": True,
        "nocheckcertificate": True,
        "legacy_server_connect": True,
        "proxy": proxy_manager.get(),
    }
    if os.path.exists(settings.COOKIES_FILE):
        ydl_opts["cookiefile"] = settings.COOKIES_FILE

    logger.info(f"Скачивание аудио: {url}")

    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _download_only, url, ydl_opts)

    file_path = _find_downloaded_file(output_path)
    logger.info(f"Аудио скачано: {file_path}")
    return file_path
