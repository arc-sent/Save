import asyncio
import logging
import os
import re
import uuid

import requests
import urllib3

from config.settings import settings
from utils.file_utils import get_temp_dir
from utils.http import make_session

urllib3.disable_warnings()

logger = logging.getLogger(__name__)

_LIKEE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/20A362"
    ),
    "Referer": "https://likee.video/",
}


def _meta(html: str, prop: str) -> str:
    m = re.search(
        r'<meta[^>]+(?:property|name)=["\']' + re.escape(prop) + r'["\'][^>]+content=["\']([^"\']+)["\']',
        html, re.IGNORECASE,
    ) or re.search(
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']' + re.escape(prop) + r'["\']',
        html, re.IGNORECASE,
    )
    return m.group(1) if m else ""


def _get_info_sync(url: str) -> dict:
    # Likee CDN не работает через стандартный прокси — подключаемся напрямую
    resp = make_session().get(
        url, headers=_LIKEE_HEADERS, allow_redirects=True,
        proxies=None, timeout=15,
    )
    final_url = resp.url
    html = resp.text
    logger.info("Likee redirect: %s → %s (%d chars)", url, final_url, len(html))

    video_url = _meta(html, "og:video:secure_url") or _meta(html, "og:video")
    if not video_url:
        raise ValueError(f"og:video не найден на странице: {final_url}")

    post_id = ""
    m = re.search(r'postid=(\d+)', html, re.IGNORECASE)
    if m:
        post_id = m.group(1)
    else:
        m = re.search(r'/video/(\d+)', final_url)
        if m:
            post_id = m.group(1)

    title = _meta(html, "og:title") or post_id
    cover = _meta(html, "og:image")
    author = ""
    m = re.search(r'/@([^/]+)/video', html)
    if m:
        author = m.group(1)

    return {
        "post_id":   post_id,
        "title":     title,
        "video_url": video_url,
        "cover_url": cover,
        "author":    author,
    }


def _download_sync(video_url: str, out_path: str) -> str:
    filepath = out_path + ".mp4"

    with make_session().get(
        video_url, headers=_LIKEE_HEADERS, stream=True,
        proxies=None, timeout=120,
    ) as r:
        r.raise_for_status()
        with open(filepath, "wb") as f:
            for chunk in r.iter_content(chunk_size=65536):
                f.write(chunk)

    return filepath


async def get_likee_info(url: str) -> dict:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _get_info_sync, url)


async def download_likee(url: str) -> tuple[str, dict]:
    """Возвращает (путь к файлу, info dict)."""
    loop = asyncio.get_event_loop()
    info = await loop.run_in_executor(None, _get_info_sync, url)

    temp_dir = get_temp_dir()
    out_path = os.path.join(temp_dir, f"likee_{uuid.uuid4().hex}")
    file_path = await loop.run_in_executor(None, _download_sync, info["video_url"], out_path)

    logger.info("Likee скачан: %s (%d bytes)", file_path, os.path.getsize(file_path))
    return file_path, info
