import re
from urllib.parse import urlparse


# Минимальный паттерн для определения URL
URL_PATTERN = re.compile(
    r"https?://"          # схема
    r"(?:[-\w.]|(?:%[\da-fA-F]{2}))+"  # домен
    r"(?:/[^\s]*)?"       # путь (опционально)
)


def is_valid_url(text: str) -> bool:
    """Проверяет, является ли строка корректным URL."""
    text = text.strip()
    if not URL_PATTERN.match(text):
        return False
    try:
        parsed = urlparse(text)
        return bool(parsed.scheme in ("http", "https") and parsed.netloc)
    except Exception:
        return False


def extract_url(text: str) -> str | None:
    """Извлекает первый URL из текста. Возвращает None, если URL не найден."""
    match = URL_PATTERN.search(text)
    return match.group(0) if match else None
