import asyncio
import logging
import os
from dataclasses import dataclass, field
from typing import Optional

import yt_dlp

from config.settings import settings
from services.proxy_manager import proxy_manager

logger = logging.getLogger(__name__)


@dataclass
class VideoQuality:
    """Описывает одно доступное качество видео."""
    label: str          # Человекочитаемое название, например "1080p"
    format_id: str      # Идентификатор формата в yt-dlp
    height: int         # Высота в пикселях
    filesize_approx: Optional[int] = None  # Примерный размер в байтах


@dataclass
class MediaInfo:
    """Результат анализа ссылки."""
    title: str
    url: str
    is_audio_only: bool                    # True — только аудио (музыка/подкаст)
    duration: Optional[int] = None         # Длительность в секундах
    qualities: list[VideoQuality] = field(default_factory=list)  # Варианты качества для видео
    thumbnail: Optional[str] = None        # URL обложки


def _extract_info_sync(url: str) -> dict:
    """
    Синхронная обёртка над yt-dlp для получения метаданных.
    Запускается в отдельном потоке, чтобы не блокировать event loop.
    """
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": False,
        "skip_download": True,
        "nocheckcertificate": True,
        "legacy_server_connect": True,
        "proxy": proxy_manager.get(),
    }
    if os.path.exists(settings.COOKIES_FILE):
        ydl_opts["cookiefile"] = settings.COOKIES_FILE
        logger.debug("Используется cookies.txt: %s", settings.COOKIES_FILE)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        return ydl.sanitize_info(info)


def _parse_qualities(formats: list[dict]) -> list[VideoQuality]:
    """
    Разбирает список форматов yt-dlp и возвращает уникальные варианты видео-качества.
    Берём только форматы, содержащие видео-поток.
    """
    seen_heights = set()
    qualities = []

    # Стандартные шаги высоты, которые предлагаем пользователю
    preferred_heights = [2160, 1440, 1080, 720, 480, 360, 240, 144]

    for fmt in formats:
        height = fmt.get("height")
        vcodec = fmt.get("vcodec", "none")

        # Пропускаем форматы без видео
        if not height or vcodec == "none":
            continue

        if height in seen_heights:
            continue

        seen_heights.add(height)
        qualities.append(VideoQuality(
            label=f"{height}p",
            format_id=fmt.get("format_id", ""),
            height=height,
            filesize_approx=fmt.get("filesize") or fmt.get("filesize_approx"),
        ))

    # Сортируем по убыванию качества
    qualities.sort(key=lambda q: q.height, reverse=True)

    # Оставляем только стандартные шаги + "наилучшее"
    filtered = [q for q in qualities if q.height in preferred_heights]

    # Если вообще нет стандартных — берём все доступные (до 5 штук)
    if not filtered:
        filtered = qualities[:5]

    return filtered


async def get_media_info(url: str) -> MediaInfo:
    """
    Асинхронно получает информацию о медиа по ссылке.
    Возвращает MediaInfo или бросает исключение при ошибке.
    """
    loop = asyncio.get_event_loop()

    # yt-dlp синхронный — запускаем в пуле потоков
    info = await loop.run_in_executor(None, _extract_info_sync, url)

    formats: list[dict] = info.get("formats", [])
    title: str = info.get("title", "Без названия")
    duration: Optional[int] = info.get("duration")
    thumbnail: Optional[str] = info.get("thumbnail")

    # Определяем, есть ли вообще видео-форматы
    has_video = any(
        f.get("vcodec", "none") != "none" and f.get("height")
        for f in formats
    )

    if has_video:
        qualities = _parse_qualities(formats)
        return MediaInfo(
            title=title,
            url=url,
            is_audio_only=False,
            duration=duration,
            qualities=qualities,
            thumbnail=thumbnail,
        )
    else:
        # Нет видео — только аудио
        return MediaInfo(
            title=title,
            url=url,
            is_audio_only=True,
            duration=duration,
            thumbnail=thumbnail,
        )
