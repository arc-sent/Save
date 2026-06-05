from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from services.media_info import VideoQuality


class QualityCallback(CallbackData, prefix="q"):
    """
    Данные callback-кнопки выбора качества.
    Используем height (число), а не format_id — он универсален для любого сайта.
    format_id платформозависим и ненадёжен как ключ при скачивании.
    """
    height: int
    label: str  # "720p"


def build_quality_keyboard(qualities: list[VideoQuality]) -> InlineKeyboardMarkup:
    """Строит inline-клавиатуру с кнопками выбора качества видео."""
    builder = InlineKeyboardBuilder()

    for quality in qualities:
        label = quality.label
        if quality.filesize_approx:
            size_mb = quality.filesize_approx / (1024 * 1024)
            label += f"  (~{size_mb:.0f} МБ)"

        builder.add(InlineKeyboardButton(
            text=label,
            callback_data=QualityCallback(
                height=quality.height,
                label=quality.label,
            ).pack(),
        ))

    builder.adjust(1)
    return builder.as_markup()
