import asyncio
import logging
import os
import re
import uuid

import requests
import urllib3

from utils.file_utils import get_temp_dir
from utils.http import make_session

urllib3.disable_warnings()
logger = logging.getLogger(__name__)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

# Публичные Invidious-инстансы (если один упал — пробуем следующий)
_INVIDIOUS = [
    "https://inv.nadeko.net",
    "https://invidious.nerdvpn.de",
    "https://yt.artemislena.eu",
    "https://invidious.privacyredirect.com",
    "https://invidious.flokinet.to",
    "https://iv.melmac.space",
]

# itag → качество (только комбинированные форматы video+audio, без ffmpeg)
_ITAG_QUALITY = {37: 1080, 22: 720, 59: 480, 18: 360}


def extract_yt_id(url: str) -> str | None:
    """Извлекает video ID из любого формата YouTube ссылки."""
    m = re.search(
        r'(?:youtu\.be/|youtube\.com/(?:watch\?v=|shorts/|embed/|v/))([a-zA-Z0-9_-]{11})',
        url,
    )
    return m.group(1) if m else None


def _get_info_sync(url: str) -> dict:
    vid_id = extract_yt_id(url)
    if not vid_id:
        raise ValueError(f"Не удалось извлечь ID видео из URL: {url}")

    session = make_session()
    last_err = None
    for instance in _INVIDIOUS:
        # Шаг 1: получаем метаданные и список доступных itag
        title = "YouTube видео"
        itags_available: list[tuple[int, int]] = []  # (itag, quality)

        try:
            resp = session.get(
                f"{instance}/api/v1/videos/{vid_id}",
                headers={"User-Agent": _UA},
                timeout=10,
            )
            if resp.status_code == 200:
                data = resp.json()
                if "error" not in data:
                    title = data.get("title", title)
                    # Собираем itag'и из formatStreams (combined video+audio)
                    for fmt in data.get("formatStreams", []):
                        res = fmt.get("resolution", "")
                        itag_m = re.search(r'itag=(\d+)', fmt.get("url", ""))
                        if res and itag_m:
                            q = int(res.rstrip("p"))
                            itags_available.append((int(itag_m.group(1)), q))
                    itags_available.sort(key=lambda x: x[1], reverse=True)
        except Exception as e:
            logger.debug("Invidious %s API: %s", instance, e)

        # Если API не дал itag'и — используем стандартный список
        if not itags_available:
            itags_available = list(_ITAG_QUALITY.items())

        # Шаг 2: скачиваем через прокси Invidious (local=true — Invidious проксирует сам)
        # Прямые YouTube CDN URL привязаны к IP Invidious-сервера — их нельзя качать напрямую
        for itag, quality in itags_available:
            proxy_url = f"{instance}/latest_version?id={vid_id}&itag={itag}&local=true"
            try:
                head = session.head(
                    proxy_url, headers={"User-Agent": _UA},
                    timeout=10, allow_redirects=True,
                )
                ct = head.headers.get("content-type", "")
                if head.status_code == 200 and "video" in ct:
                    logger.info("Invidious %s: прокси %dp (itag=%s) для %s", instance, quality, itag, vid_id)
                    return {"video_url": proxy_url, "quality": quality, "title": title}
                logger.debug("Invidious %s proxy itag=%s: HTTP %s ct=%s", instance, itag, head.status_code, ct)
            except Exception as e:
                last_err = e
                logger.debug("Invidious %s proxy itag=%s: %s", instance, itag, e)

    raise ValueError(
        f"Все Invidious-инстансы недоступны или видео заблокировано.\n"
        f"Последняя ошибка: {last_err}"
    )


def _download_sync(video_url: str, out_path: str) -> str:
    filepath = out_path + ".mp4"
    session = make_session()
    with session.get(
        video_url,
        headers={"User-Agent": _UA},
        stream=True,
        timeout=300,
    ) as r:
        r.raise_for_status()
        with open(filepath, "wb") as f:
            for chunk in r.iter_content(chunk_size=65536):
                f.write(chunk)
    return filepath


async def download_youtube_scraper(url: str) -> tuple[str, dict]:
    """Скачивает YouTube-видео через Invidious в обход yt-dlp."""
    loop = asyncio.get_event_loop()
    info = await loop.run_in_executor(None, _get_info_sync, url)

    temp_dir = get_temp_dir()
    out_path = os.path.join(temp_dir, f"yt_{uuid.uuid4().hex}")
    file_path = await loop.run_in_executor(None, _download_sync, info["video_url"], out_path)

    logger.info("YouTube скачан: %s (%d bytes)", file_path, os.path.getsize(file_path))
    return file_path, info
