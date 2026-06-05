from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from middlewares.subscription_middleware import get_unsubscribed

router = Router()

_SUPPORTED = "VK · TikTok · Twitter/X · SoundCloud · Likee"


@router.callback_query(F.data == "check_subscription")
async def cb_check_subscription(callback: CallbackQuery) -> None:
    missing = await get_unsubscribed(callback.bot, callback.from_user.id)

    if missing:
        buttons = [
            [InlineKeyboardButton(text=f"✅ {s['title']}", url=s["url"])]
            for s in missing
        ]
        buttons.append([
            InlineKeyboardButton(
                text="🔄 Проверить подписку",
                callback_data="check_subscription",
            )
        ])
        await callback.answer("Ты ещё не подписался на все каналы.")
        await callback.message.edit_reply_markup(
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
        )
    else:
        await callback.message.delete()
        await callback.answer("✅ Готово! Теперь отправь ссылку.", show_alert=True)


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    name = message.from_user.first_name if message.from_user else "друг"
    await message.answer(
        f"👋 Привет, <b>{name}</b>!\n\n"
        "Отправь ссылку на видео или аудио — я скачаю и пришлю файл.\n\n"
        "<b>Поддерживаемые платформы:</b>\n"
        f"{_SUPPORTED}\n\n"
        "<b>Ограничения:</b>\n"
        "· Максимальный размер файла — <b>50 МБ</b>\n"
        "· Очень длинные видео могут не поместиться\n\n"
        "Для видео предложу выбрать качество, "
        "аудио скачаю сразу. Отправляй ссылку 👇"
    )
