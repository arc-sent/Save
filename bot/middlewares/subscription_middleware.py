import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, TelegramObject

from config.settings import settings
from db.database import get_required_subscriptions, upsert_user

logger = logging.getLogger(__name__)


async def get_unsubscribed(bot, user_id: int) -> list[dict]:
    """Returns required subscriptions the user hasn't joined yet."""
    required = await get_required_subscriptions()
    missing = []
    for sub in required:
        try:
            member = await bot.get_chat_member(sub["channel_id"], user_id)
            if member.status in ("left", "kicked"):
                missing.append(sub)
            else:
                logger.debug(
                    "Подписка %s: user=%s status=%s",
                    sub["channel_id"], user_id, member.status,
                )
        except TelegramAPIError as e:
            err = str(e).lower()
            if "chat not found" in err or "invalid peer id" in err:
                # Канал не существует — ошибка конфигурации, не блокируем юзера
                logger.error(
                    "Канал не найден: %s — проверь channel_id в настройках подписок",
                    sub["channel_id"],
                )
            else:
                # Бот не является администратором канала или другая ошибка API.
                # Считаем пользователя неподписанным, чтобы не пропустить никого.
                # Решение: добавь бота в канал как администратора.
                logger.warning(
                    "Не удалось проверить подписку %s (бот не является администратором?): %s",
                    sub["channel_id"], e,
                )
                missing.append(sub)
    return missing


class SubscriptionMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, Message):
            return await handler(event, data)

        user = event.from_user
        if not user:
            return await handler(event, data)

        # Always save / refresh user record
        await upsert_user(user.id, user.username, user.first_name)

        # Admins bypass subscription check
        if user.id in settings.ADMIN_IDS:
            return await handler(event, data)

        bot = data.get("bot")
        if not bot:
            return await handler(event, data)

        missing = await get_unsubscribed(bot, user.id)
        if missing:
            buttons = [
                [InlineKeyboardButton(text=f"✅ {s['title']}", url=s["url"])]
                for s in missing
            ]
            buttons.append([
                InlineKeyboardButton(
                    text="🔄 Я подписался — проверить",
                    callback_data="check_subscription",
                )
            ])
            await event.answer(
                "🔒 <b>Для использования бота необходимо подписаться:</b>",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
            )
            return

        return await handler(event, data)
