import os
from dotenv import load_dotenv

load_dotenv()

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Settings:
    # Telegram bot token (обязательно)
    BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")

    # Максимальный размер файла для отправки через Telegram (в байтах)
    MAX_FILE_SIZE_BYTES: int = int(os.getenv("MAX_FILE_SIZE_MB", "50")) * 1024 * 1024

    # Таймаут для операций скачивания (секунды)
    DOWNLOAD_TIMEOUT: int = int(os.getenv("DOWNLOAD_TIMEOUT", "300"))

    # Уровень логирования
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")

    # Путь к файлу cookies.txt (экспорт из браузера)
    COOKIES_FILE: str = os.path.join(_BASE_DIR, "cookies.txt")

    # Прокси для yt-dlp. Пустая строка — без прокси.
    PROXY_URL: str = os.getenv("PROXY_URL", "")

    # VK API сервисный токен (необязательно, но повышает надёжность)
    # Получить: vk.com/apps → создать приложение → Сервисный ключ
    VK_API_TOKEN: str = os.getenv("VK_API_TOKEN", "")

    # Список user_id администраторов (через запятую в .env)
    ADMIN_IDS: list[int] = [
        int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()
    ]

    # Путь к SQLite базе данных (можно переопределить через env для Docker)
    DB_PATH: str = os.getenv("DB_PATH", os.path.join(_BASE_DIR, "bot.db"))

    def validate(self) -> None:
        if not self.BOT_TOKEN:
            raise ValueError("BOT_TOKEN не задан в .env файле!")
        if not self.ADMIN_IDS:
            raise ValueError("ADMIN_IDS не задан в .env файле! Укажи свой Telegram user_id.")


settings = Settings()
