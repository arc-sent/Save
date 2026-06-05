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

_DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
_MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 12; Pixel 6) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Mobile Safari/537.36"
)

_QUALITY_ORDER = [2160, 1440, 1080, 720, 480, 360, 240]


def _find_mp4(text: str) -> tuple[str, int] | None:
    """Ищет прямой MP4 URL в любом тексте (HTML, JSON, JS)."""
    for height in _QUALITY_ORDER:
        for key in (f"mp4_{height}", f"url{height}"):
            m = re.search(r'"' + re.escape(key) + r'"\s*:\s*"([^"]+)"', text)
            if m:
                url = m.group(1).replace("\\/", "/")
                if url.startswith("http"):
                    return url, height
    return None


def _extract_ids(url: str) -> tuple[str, str] | None:
    m = re.search(r'(?:clip|video)(-?\d+)_(\d+)', url)
    return (m.group(1), m.group(2)) if m else None


def _to_vkcom(url: str) -> str:
    return re.sub(r'https?://(?:www\.)?vk\.ru/', 'https://vk.com/', url, flags=re.IGNORECASE)


def _og_title(html: str) -> str:
    m = re.search(
        r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']',
        html, re.IGNORECASE,
    ) or re.search(
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:title["\']',
        html, re.IGNORECASE,
    )
    return m.group(1).strip() if m else ""


# ─── Метод 1: video_ext.php — статичный embed-плеер ──────────────────────────

def _try_embed(session: requests.Session, oid: str, vid: str) -> tuple[str, int] | None:
    url = f"https://vk.com/video_ext.php?oid={oid}&id={vid}&hd=1"
    try:
        resp = session.get(
            url,
            headers={"User-Agent": _DESKTOP_UA, "Accept-Language": "ru-RU,ru;q=0.9"},
            verify=False, timeout=20,
        )
        result = _find_mp4(resp.text)
        logger.debug("embed HTML preview: %s", resp.text[:400])
        return result
    except Exception as e:
        logger.debug("embed failed: %s", e)
        return None


# ─── Метод 2: al_video.php — внутренний AJAX-API VK ──────────────────────────

def _try_ajax(session: requests.Session, oid: str, vid: str) -> tuple[str, int] | None:
    try:
        # Сначала заходим на главную, чтобы получить сессионные куки
        session.get(
            "https://vk.com/",
            headers={"User-Agent": _DESKTOP_UA},
            verify=False, timeout=15,
        )
    except Exception:
        pass

    try:
        resp = session.post(
            "https://vk.com/al_video.php",
            data={"act": "show", "al": "1", "video": f"{oid}_{vid}"},
            headers={
                "User-Agent": _DESKTOP_UA,
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "text/javascript, text/html, application/xml, text/xml, */*",
                "Origin": "https://vk.com",
                "Referer": f"https://vk.com/video{oid}_{vid}",
                "Accept-Language": "ru-RU,ru;q=0.9",
            },
            verify=False, timeout=20,
        )
        result = _find_mp4(resp.text)
        logger.debug("ajax response preview: %s", resp.text[:400])
        return result
    except Exception as e:
        logger.debug("ajax failed: %s", e)
        return None


# ─── Метод 3: мобильная версия ────────────────────────────────────────────────

def _try_mobile(session: requests.Session, url: str) -> tuple[tuple[str, int] | None, str]:
    mobile_url = re.sub(r'https://vk\.com/', 'https://m.vk.com/', url, flags=re.IGNORECASE)
    try:
        resp = session.get(
            mobile_url,
            headers={"User-Agent": _MOBILE_UA, "Accept-Language": "ru-RU,ru;q=0.9"},
            allow_redirects=True, verify=False, timeout=20,
        )
        logger.debug("mobile HTML preview: %s", resp.text[:400])
        return _find_mp4(resp.text), _og_title(resp.text)
    except Exception as e:
        logger.debug("mobile failed: %s", e)
        return None, ""


# ─── Метод 4: VK API (нужен токен) ───────────────────────────────────────────

def _try_api(oid: str, vid: str, token: str) -> tuple[str, int] | None:
    try:
        resp = make_session().get(
            "https://api.vk.com/method/video.get",
            params={
                "videos": f"{oid}_{vid}",
                "access_token": token,
                "v": "5.199",
            },
            timeout=15,
        )
        data = resp.json()
        items = data.get("response", {}).get("items", [])
        if not items:
            logger.debug("VK API: нет items в ответе: %s", data)
            return None
        files = items[0].get("files", {})
        for height in _QUALITY_ORDER:
            key = f"mp4_{height}"
            if key in files:
                return files[key], height
    except Exception as e:
        logger.debug("api failed: %s", e)
    return None


# ─── Главная функция ──────────────────────────────────────────────────────────

def _get_info_sync(url: str) -> dict:
    url = _to_vkcom(url)
    ids = _extract_ids(url)
    session = make_session()

    title = "VK видео"

    if ids:
        oid, vid = ids
        logger.debug("VK ids: oid=%s vid=%s", oid, vid)

        # Метод 1: embed-плеер
        result = _try_embed(session, oid, vid)
        if result:
            video_url, quality = result
            logger.info("VK embed: нашёл %dp", quality)
            return {"video_url": video_url, "quality": quality, "title": title}

        # Метод 2: AJAX API
        result = _try_ajax(session, oid, vid)
        if result:
            video_url, quality = result
            logger.info("VK ajax: нашёл %dp", quality)
            return {"video_url": video_url, "quality": quality, "title": title}

        # Метод 3: VK API (если задан токен)
        from config.settings import settings
        if getattr(settings, "VK_API_TOKEN", ""):
            result = _try_api(oid, vid, settings.VK_API_TOKEN)
            if result:
                video_url, quality = result
                logger.info("VK api: нашёл %dp", quality)
                return {"video_url": video_url, "quality": quality, "title": title}

    # Метод 4: мобильная версия (последний шанс)
    result, og_title = _try_mobile(session, url)
    if result:
        video_url, quality = result
        logger.info("VK mobile: нашёл %dp", quality)
        return {"video_url": video_url, "quality": quality, "title": og_title or title}

    raise ValueError(
        "Не удалось извлечь ссылку на видео VK.\n"
        "Видео может быть приватным или требовать авторизации.\n"
        "Добавь VK_API_TOKEN в .env для надёжного доступа."
    )


def _download_sync(video_url: str, out_path: str) -> str:
    filepath = out_path + ".mp4"
    with make_session().get(
        video_url,
        headers={"User-Agent": _DESKTOP_UA, "Referer": "https://vk.com/"},
        stream=True, timeout=180,
    ) as r:
        r.raise_for_status()
        with open(filepath, "wb") as f:
            for chunk in r.iter_content(chunk_size=65536):
                f.write(chunk)
    return filepath


async def download_vk(url: str) -> tuple[str, dict]:
    loop = asyncio.get_event_loop()
    info = await loop.run_in_executor(None, _get_info_sync, url)

    temp_dir = get_temp_dir()
    out_path = os.path.join(temp_dir, f"vk_{uuid.uuid4().hex}")
    file_path = await loop.run_in_executor(None, _download_sync, info["video_url"], out_path)

    logger.info("VK скачан: %s (%d bytes)", file_path, os.path.getsize(file_path))
    return file_path, info
