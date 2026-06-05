import asyncio
import logging

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, CallbackQuery

from services.proxy_manager import proxy_manager

logger = logging.getLogger(__name__)
router = Router()


def _status_text() -> str:
    state = "✅ Включён" if proxy_manager.enabled else "❌ Выключен"
    return (
        f"<b>Прокси</b>\n"
        f"Адрес: <code>{proxy_manager.proxy_url}</code>\n"
        f"Статус: {state}"
    )


def _keyboard() -> InlineKeyboardMarkup:
    label = "Выключить прокси" if proxy_manager.enabled else "Включить прокси"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data="proxy_toggle")],
        [InlineKeyboardButton(text="Проверить пинг", callback_data="proxy_ping")],
    ])


@router.message(Command("proxy"))
async def cmd_proxy(message: Message) -> None:
    await message.answer(_status_text(), reply_markup=_keyboard())


@router.callback_query(lambda c: c.data == "proxy_toggle")
async def cb_toggle(callback: CallbackQuery) -> None:
    await callback.answer()
    proxy_manager.toggle()
    logger.info("Прокси %s", "включён" if proxy_manager.enabled else "выключен")
    await callback.message.edit_text(_status_text(), reply_markup=_keyboard())


@router.callback_query(lambda c: c.data == "proxy_ping")
async def cb_ping(callback: CallbackQuery) -> None:
    await callback.answer("Проверяю…")
    await callback.message.edit_text("🔄 Проверяю прокси…", reply_markup=None)

    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, proxy_manager.test)

    if result["ok"]:
        text = (
            f"✅ Прокси работает\n"
            f"Пинг: <b>{result['ping_ms']} мс</b>\n"
            f"Внешний IP: <code>{result['ip']}</code>"
        )
    else:
        text = f"❌ Прокси недоступен\n<code>{result['error']}</code>"

    await callback.message.edit_text(text, reply_markup=_keyboard())
