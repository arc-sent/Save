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

# fxtwitter — открытый прокси, возвращает прямые CDN-ссылки Twitter
_FXTWITTER_API = "https://api.fxtwitter.com/status/{tweet_id}"


def extract_tweet_id(url: str) -> str | None:
    m = re.search(r'(?:twitter\.com|x\.com)/\w+/status/(\d+)', url)
    return m.group(1) if m else None


def _get_info_sync(url: str) -> dict:
    tweet_id = extract_tweet_id(url)
    if not tweet_id:
        raise ValueError(f"Не удалось извлечь ID твита из URL: {url}")

    session = make_session()
    resp = session.get(
        _FXTWITTER_API.format(tweet_id=tweet_id),
        headers={"User-Agent": _UA},
        timeout=15,
    )

    if resp.status_code != 200:
        raise ValueError(f"fxtwitter вернул HTTP {resp.status_code}")

    data = resp.json()
    logger.debug("fxtwitter ответ: %s", str(data)[:300])

    tweet = data.get("tweet", {})
    media = tweet.get("media", {})
    videos = media.get("videos", [])

    if not videos:
        raise ValueError(
            "Видео не найдено в твите. "
            "Возможно, твит содержит только текст или изображения."
        )

    # Берём видео с наибольшим разрешением
    best = max(videos, key=lambda v: v.get("width", 0) * v.get("height", 0))
    quality = best.get("height", 0)
    title = (tweet.get("text") or "Twitter видео")[:100]

    logger.info("fxtwitter: нашёл %dp для твита %s", quality, tweet_id)
    return {"video_url": best["url"], "quality": quality, "title": title}


def _download_sync(video_url: str, out_path: str) -> str:
    filepath = out_path + ".mp4"
    session = make_session()
    with session.get(
        video_url,
        headers={"User-Agent": _UA, "Referer": "https://x.com/"},
        stream=True,
        timeout=180,
    ) as r:
        r.raise_for_status()
        with open(filepath, "wb") as f:
            for chunk in r.iter_content(chunk_size=65536):
                f.write(chunk)
    return filepath


async def download_twitter(url: str) -> tuple[str, dict]:
    """Скачивает видео из Twitter/X через fxtwitter API."""
    loop = asyncio.get_event_loop()
    info = await loop.run_in_executor(None, _get_info_sync, url)

    temp_dir = get_temp_dir()
    out_path = os.path.join(temp_dir, f"twt_{uuid.uuid4().hex}")
    file_path = await loop.run_in_executor(None, _download_sync, info["video_url"], out_path)

    logger.info("Twitter скачан: %s (%d bytes)", file_path, os.path.getsize(file_path))
    return file_path, info
