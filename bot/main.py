"""
Точка входа в приложение.
Инициализирует бота, регистрирует роутеры и запускает polling.
"""
import ssl
import asyncio
import logging
import sys

# Патч SSL для urllib3/requests (используется yt-dlp внутри).
# Некоторые CDN (SoundCloud, Likee) обрывают TLS-рукопожатие —
# патчим контекст напрямую в urllib3, а не только в stdlib ssl.
try:
    import urllib3.util.ssl_ as _urllib3_ssl
    import urllib3

    _orig_urllib3_ctx = _urllib3_ssl.create_urllib3_context

    def _patched_urllib3_ctx(*args, **kwargs):
        ctx = _orig_urllib3_ctx(*args, **kwargs)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        if hasattr(ssl, "OP_LEGACY_SERVER_CONNECT"):
            ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
        return ctx

    _urllib3_ssl.create_urllib3_context = _patched_urllib3_ctx
    urllib3.disable_warnings()
except Exception:
    pass

# Патч стандартного ssl — для остальных библиотек
_orig_ssl_ctx = ssl.create_default_context

def _patched_ssl_ctx(*args, **kwargs):
    ctx = _orig_ssl_ctx(*args, **kwargs)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    if hasattr(ssl, "OP_LEGACY_SERVER_CONNECT"):
        ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
    return ctx

ssl.create_default_context = _patched_ssl_ctx

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from config.settings import settings
from db.database import init_db
from handlers import admin as admin_handler
from handlers import download, start
from handlers import proxy as proxy_handler
from middlewares.logging_middleware import LoggingMiddleware
from middlewares.subscription_middleware import SubscriptionMiddleware
from services.proxy_manager import proxy_manager


def setup_logging() -> None:
    """Настраивает формат логов."""
    log_level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)

    # На Windows stdout может использовать cp1251 — принудительно UTF-8
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
        ],
    )
    # Убираем лишние логи от библиотек
    logging.getLogger("aiogram").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)


async def _test_proxy(logger: logging.Logger) -> None:
    """Тестирует прокси при старте и выводит результат в лог."""
    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, proxy_manager.test)
    if result["ok"]:
        logger.info(
            "Прокси ✅ %s | пинг %d мс | внешний IP: %s",
            proxy_manager.proxy_url, result["ping_ms"], result["ip"],
        )
    else:
        logger.warning(
            "Прокси ❌ %s | ошибка: %s",
            proxy_manager.proxy_url, result["error"],
        )


async def main() -> None:
    setup_logging()
    logger = logging.getLogger(__name__)

    # Проверяем конфигурацию
    try:
        settings.validate()
    except ValueError as e:
        logger.critical(str(e))
        sys.exit(1)

    await _test_proxy(logger)
    await init_db()
    logger.info("База данных инициализирована.")

    # Инициализируем бота
    bot = Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    # MemoryStorage хранит FSM-состояния в памяти (для production лучше RedisStorage)
    storage = MemoryStorage()
    dp = Dispatcher(storage=storage)

    # Подключаем middleware (порядок важен: subscription перед logging)
    dp.message.middleware(SubscriptionMiddleware())
    dp.message.middleware(LoggingMiddleware())

    # Регистрируем роутеры (порядок важен: admin и start раньше download)
    dp.include_router(admin_handler.router)
    dp.include_router(start.router)
    dp.include_router(proxy_handler.router)
    dp.include_router(download.router)

    # Сбрасываем webhook и очищаем накопившиеся обновления при старте
    await bot.delete_webhook(drop_pending_updates=True)

    logger.info("Бот запущен. Ожидаю сообщения…")

    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()
        logger.info("Бот остановлен.")


if __name__ == "__main__":
    asyncio.run(main())
