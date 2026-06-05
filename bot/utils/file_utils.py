import os
import tempfile
import logging

logger = logging.getLogger(__name__)


def get_temp_dir() -> str:
    """Возвращает путь к временной директории для скачивания файлов."""
    temp_dir = os.path.join(tempfile.gettempdir(), "tg_downloader_bot")
    os.makedirs(temp_dir, exist_ok=True)
    return temp_dir


def safe_delete(file_path: str) -> None:
    """Безопасно удаляет файл, не бросая исключений при ошибке."""
    try:
        if file_path and os.path.exists(file_path):
            os.remove(file_path)
            logger.debug(f"Файл удалён: {file_path}")
    except OSError as e:
        logger.warning(f"Не удалось удалить файл {file_path}: {e}")


def get_file_size_mb(file_path: str) -> float:
    """Возвращает размер файла в мегабайтах."""
    try:
        return os.path.getsize(file_path) / (1024 * 1024)
    except OSError:
        return 0.0
