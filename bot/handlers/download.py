import logging
import os
from urllib.parse import urlparse

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, Message

from config.settings import settings
from db.database import log_request
from keyboards.quality import QualityCallback, build_quality_keyboard
from services.downloader import download_audio, download_video
from services.likee import download_likee
from services.twitter import download_twitter
from services.vk import download_vk
from services.media_info import MediaInfo, get_media_info
from states.download_states import DownloadStates
from utils.file_utils import get_file_size_mb, safe_delete
from utils.url_detector import detect_handler
from utils.validators import is_valid_url

logger = logging.getLogger(__name__)
router = Router()

_SUPPORTED  = "VK · TikTok · Twitter/X · SoundCloud · Likee"
_WATERMARK  = "\n\n📥 Скачано при помощи @nexyDowland_bot"


def _platform(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower().replace("www.", "")
        return host.split(".")[0]
    except Exception:
        return "unknown"


def _fmt_duration(seconds: int | None) -> str:
    if not seconds:
        return "неизвестно"
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _too_large_text(size_mb: float) -> str:
    return (
        f"⚠️ <b>Файл слишком большой</b>\n\n"
        f"Размер: <b>{size_mb:.1f} МБ</b> — превышает лимит Telegram (50 МБ).\n"
        "Попробуй выбрать качество пониже."
    )


# ─── Входящий URL ─────────────────────────────────────────────────────────────

@router.message(F.text)
async def handle_url(message: Message, state: FSMContext) -> None:
    url = (message.text or "").strip()

    if not is_valid_url(url):
        await message.answer(
            "❌ <b>Неверная ссылка</b>\n\n"
            "Отправь прямую ссылку на видео или аудио.\n\n"
            f"<b>Поддерживается:</b> {_SUPPORTED}"
        )
        return

    handler = detect_handler(url)
    user_id = message.from_user.id

    # Платформы без поддержки — сразу сообщаем, запрос не начинаем
    if handler == "youtube":
        await log_request(user_id, url, "youtube", "fail", "not supported")
        await message.answer(
            "⛔ <b>YouTube не поддерживается</b>\n\n"
            "Скачивание с YouTube требует авторизацию (куки браузера), "
            "которая не настроена на этом сервере.\n\n"
            f"<b>Поддерживается:</b> {_SUPPORTED}"
        )
        return

    if handler == "twitch":
        await log_request(user_id, url, "twitch", "fail", "not supported")
        await message.answer(
            "⛔ <b>Twitch не поддерживается</b>\n\n"
            "Скачивание с Twitch недоступно.\n\n"
            f"<b>Поддерживается:</b> {_SUPPORTED}"
        )
        return

    status_msg = await message.answer("⏳ Получаю информацию…")

    if handler == "likee":
        await _handle_likee(message, status_msg, url, user_id)
        return

    if handler == "vk":
        await _handle_vk(message, status_msg, url, user_id)
        return

    if handler == "twitter":
        await _handle_twitter(message, status_msg, url, user_id)
        return

    # ── yt-dlp: TikTok, Instagram, SoundCloud и др. ──────────────────────────
    try:
        media_info: MediaInfo = await get_media_info(url)
    except Exception as e:
        logger.warning("yt-dlp error: %s — %s", url, e, exc_info=True)
        await log_request(user_id, url, _platform(url), "fail", str(e))
        await status_msg.edit_text(
            "❌ <b>Не удалось получить информацию</b>\n\n"
            "Возможно, ссылка устарела или платформа не поддерживается.\n\n"
            f"<b>Поддерживается:</b> {_SUPPORTED}"
        )
        return

    if media_info.is_audio_only:
        await status_msg.edit_text(
            f"🎵 <b>{media_info.title}</b>\n"
            f"⏱ {_fmt_duration(media_info.duration)}\n\n"
            "⬇️ Скачиваю аудио…"
        )
        await _process_audio(message, status_msg, media_info, user_id)
        return

    if not media_info.qualities:
        await status_msg.edit_text(
            "❌ <b>Форматы видео не найдены</b>\n\n"
            "Не удалось определить доступные качества. Попробуй другую ссылку."
        )
        return

    await state.set_state(DownloadStates.waiting_for_quality)
    await state.update_data(url=url, title=media_info.title, user_id=user_id)
    await status_msg.edit_text(
        f"🎬 <b>{media_info.title}</b>\n"
        f"⏱ {_fmt_duration(media_info.duration)}\n\n"
        "Выбери качество видео:",
        reply_markup=build_quality_keyboard(media_info.qualities),
    )


# ─── Выбор качества ───────────────────────────────────────────────────────────

@router.callback_query(QualityCallback.filter(), DownloadStates.waiting_for_quality)
async def handle_quality_choice(
    callback: CallbackQuery,
    callback_data: QualityCallback,
    state: FSMContext,
) -> None:
    await callback.answer()

    fsm_data = await state.get_data()
    url: str = fsm_data.get("url", "")
    title: str = fsm_data.get("title", "Видео")
    user_id: int = fsm_data.get("user_id", callback.from_user.id)
    await state.clear()

    if not url:
        await callback.message.edit_text(
            "❌ <b>Сессия истекла</b>\n\nОтправь ссылку заново."
        )
        return

    quality_label = callback_data.label
    await callback.message.edit_text(
        f"🎬 <b>{title}</b>\n"
        f"📐 {quality_label}\n\n"
        "⬇️ Скачиваю…",
        reply_markup=None,
    )

    file_path: str | None = None
    try:
        file_path = await download_video(url, callback_data.height, quality_label)
        await _send_video(callback.message, file_path, title, quality_label)
        await log_request(user_id, url, _platform(url), "success")
    except Exception as e:
        logger.error("Ошибка скачивания: %s — %s", url, e, exc_info=True)
        await log_request(user_id, url, _platform(url), "fail", str(e))
        await callback.message.edit_text(
            "❌ <b>Ошибка при скачивании</b>\n\n"
            "Попробуй выбрать другое качество или отправь ссылку заново."
        )
    finally:
        if file_path:
            safe_delete(file_path)


# ─── VK ──────────────────────────────────────────────────────────────────────

async def _handle_vk(message: Message, status_msg, url: str, user_id: int) -> None:
    file_path: str | None = None

    try:
        await status_msg.edit_text("⏳ Получаю информацию…")
        media_info = await get_media_info(url)

        if media_info.is_audio_only:
            await status_msg.edit_text(
                f"🎵 <b>{media_info.title}</b>\n"
                f"⏱ {_fmt_duration(media_info.duration)}\n\n"
                "⬇️ Скачиваю аудио…"
            )
            await _process_audio(message, status_msg, media_info, user_id)
            return

        if media_info.qualities:
            await state_stub_vk(message, status_msg, url, media_info, user_id)
            return

        raise ValueError("yt-dlp не нашёл форматы")

    except Exception as ytdlp_err:
        logger.warning("VK yt-dlp: %s", ytdlp_err)

    # Fallback: кастомный парсер
    try:
        await status_msg.edit_text("⏳ Скачиваю…")
        file_path, info = await download_vk(url)

        size_bytes = os.path.getsize(file_path)
        if size_bytes > settings.MAX_FILE_SIZE_BYTES:
            size_mb = size_bytes / 1024 / 1024
            await log_request(user_id, url, "vk", "fail", f"too large: {size_mb:.1f}MB")
            await status_msg.edit_text(_too_large_text(size_mb))
            return

        title = info.get("title", "VK видео")
        quality = info.get("quality", "")
        await status_msg.edit_text(f"🎬 <b>{title}</b>\n\n📤 Отправляю…")

        await message.answer_video(
            video=FSInputFile(file_path, filename=f"vk_{quality}p.mp4"),
            caption=_WATERMARK.strip(),
            supports_streaming=True,
        )
        await status_msg.delete()
        await log_request(user_id, url, "vk", "success")

    except Exception as e:
        logger.error("VK failed: %s — %s", url, e, exc_info=True)
        await log_request(user_id, url, "vk", "fail", str(e))
        await status_msg.edit_text(
            "❌ <b>Не удалось скачать видео с VK</b>\n\n"
            "Попробуй отправить ссылку ещё раз."
        )
    finally:
        if file_path:
            safe_delete(file_path)


async def state_stub_vk(message, status_msg, url, media_info, user_id):
    """Показывает выбор качества для VK через yt-dlp."""
    await status_msg.edit_text(
        f"🎬 <b>{media_info.title}</b>\n"
        f"⏱ {_fmt_duration(media_info.duration)}\n\n"
        "Выбери качество видео:",
        reply_markup=build_quality_keyboard(media_info.qualities),
    )


# ─── Twitter/X ────────────────────────────────────────────────────────────────

async def _handle_twitter(message: Message, status_msg, url: str, user_id: int) -> None:
    file_path: str | None = None

    try:
        await status_msg.edit_text("⏳ Получаю информацию…")
        media_info = await get_media_info(url)

        if media_info.qualities:
            await status_msg.edit_text(
                f"🎬 <b>{media_info.title}</b>\n\n"
                "Выбери качество видео:",
                reply_markup=build_quality_keyboard(media_info.qualities),
            )
            return

        if media_info.is_audio_only:
            await _process_audio(message, status_msg, media_info, user_id)
            return

    except Exception as e:
        logger.warning("Twitter yt-dlp: %s", e)

    # Fallback: fxtwitter
    try:
        await status_msg.edit_text("⏳ Скачиваю…")
        file_path, info = await download_twitter(url)

        size_bytes = os.path.getsize(file_path)
        if size_bytes > settings.MAX_FILE_SIZE_BYTES:
            size_mb = size_bytes / 1024 / 1024
            await log_request(user_id, url, "twitter", "fail", f"too large: {size_mb:.1f}MB")
            await status_msg.edit_text(_too_large_text(size_mb))
            return

        title = info.get("title", "Twitter/X видео")
        await status_msg.edit_text(f"🎬 <b>{title}</b>\n\n📤 Отправляю…")

        await message.answer_video(
            video=FSInputFile(file_path, filename="twitter_video.mp4"),
            caption=_WATERMARK.strip(),
            supports_streaming=True,
        )
        await status_msg.delete()
        await log_request(user_id, url, "twitter", "success")

    except Exception as e:
        logger.error("Twitter failed: %s — %s", url, e, exc_info=True)
        await log_request(user_id, url, "twitter", "fail", str(e))
        await status_msg.edit_text(
            "❌ <b>Не удалось скачать видео из Twitter/X</b>\n\n"
            "Попробуй отправить ссылку ещё раз."
        )
    finally:
        if file_path:
            safe_delete(file_path)


# ─── Likee ────────────────────────────────────────────────────────────────────

async def _handle_likee(message: Message, status_msg, url: str, user_id: int) -> None:
    file_path: str | None = None
    try:
        await status_msg.edit_text("⏳ Скачиваю…")
        file_path, info = await download_likee(url)

        size_bytes = os.path.getsize(file_path)
        if size_bytes > settings.MAX_FILE_SIZE_BYTES:
            size_mb = size_bytes / 1024 / 1024
            await log_request(user_id, url, "likee", "fail", f"too large: {size_mb:.1f}MB")
            await status_msg.edit_text(_too_large_text(size_mb))
            return

        title = info.get("title", "Likee видео")
        author = info.get("author", "")
        caption = _WATERMARK.strip()

        await status_msg.edit_text(f"🎬 <b>{title}</b>\n\n📤 Отправляю…")
        await message.answer_video(
            video=FSInputFile(file_path, filename=f"{info.get('post_id', 'likee')}.mp4"),
            caption=caption,
            supports_streaming=True,
        )
        await status_msg.delete()
        await log_request(user_id, url, "likee", "success")

    except Exception as e:
        logger.error("Likee failed: %s — %s", url, e, exc_info=True)
        await log_request(user_id, url, "likee", "fail", str(e))
        await status_msg.edit_text(
            "❌ <b>Не удалось скачать видео с Likee</b>\n\n"
            "Попробуй отправить ссылку ещё раз."
        )
    finally:
        if file_path:
            safe_delete(file_path)


# ─── Общие хелперы ────────────────────────────────────────────────────────────

async def _process_audio(message: Message, status_msg, media_info: MediaInfo, user_id: int) -> None:
    file_path: str | None = None
    try:
        file_path = await download_audio(media_info.url)

        if os.path.getsize(file_path) > settings.MAX_FILE_SIZE_BYTES:
            size_mb = get_file_size_mb(file_path)
            await log_request(user_id, media_info.url, _platform(media_info.url), "fail", f"too large: {size_mb:.1f}MB")
            await status_msg.edit_text(_too_large_text(size_mb))
            return

        await status_msg.edit_text(f"🎵 <b>{media_info.title}</b>\n\n📤 Отправляю…")

        ext = os.path.splitext(file_path)[1] or ".mp3"
        await message.answer_audio(
            audio=FSInputFile(file_path, filename=f"{media_info.title[:50]}{ext}"),
            title=media_info.title[:64],
            caption=_WATERMARK.strip(),
        )
        await status_msg.delete()
        await log_request(user_id, media_info.url, _platform(media_info.url), "success")

    except Exception as e:
        logger.error("Audio failed: %s — %s", media_info.url, e, exc_info=True)
        await log_request(user_id, media_info.url, _platform(media_info.url), "fail", str(e))
        await status_msg.edit_text(
            "❌ <b>Не удалось скачать аудио</b>\n\n"
            "Попробуй отправить ссылку ещё раз."
        )
    finally:
        if file_path:
            safe_delete(file_path)


async def _send_video(message: Message, file_path: str, title: str, quality_label: str) -> None:
    size_mb = get_file_size_mb(file_path)

    if os.path.getsize(file_path) > settings.MAX_FILE_SIZE_BYTES:
        await message.edit_text(_too_large_text(size_mb))
        return

    await message.edit_text(
        f"🎬 <b>{title}</b>\n"
        f"📐 {quality_label}\n\n"
        "📤 Отправляю…"
    )
    await message.answer_video(
        video=FSInputFile(file_path, filename=f"{title[:50]}_{quality_label}.mp4"),
        caption=_WATERMARK.strip(),
        supports_streaming=True,
    )
    await message.delete()
