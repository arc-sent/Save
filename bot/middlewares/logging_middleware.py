import logging
import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject

logger = logging.getLogger(__name__)


class LoggingMiddleware(BaseMiddleware):
    """
    Middleware для логирования входящих сообщений.
    Записывает user_id, тип сообщения и время обработки.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        start_time = time.monotonic()

        if isinstance(event, Message):
            user = event.from_user
            user_info = f"user_id={user.id} username=@{user.username}" if user else "unknown"
            content_type = event.content_type
            text_preview = (event.text or "")[:50] if event.text else ""
            logger.info(f"[IN] {user_info} | type={content_type} | text='{text_preview}'")

        result = await handler(event, data)

        elapsed = (time.monotonic() - start_time) * 1000
        logger.debug(f"[DONE] Обработка заняла {elapsed:.1f} мс")

        return result
