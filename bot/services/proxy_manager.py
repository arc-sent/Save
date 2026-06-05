import logging
import time
import requests

from config.settings import settings

logger = logging.getLogger(__name__)


class ProxyManager:
    def __init__(self, proxy_url: str):
        self.proxy_url = proxy_url
        self.enabled = bool(proxy_url)

    def toggle(self) -> bool:
        self.enabled = not self.enabled
        return self.enabled

    def get(self) -> str:
        """Возвращает URL прокси если включён, иначе пустую строку."""
        return self.proxy_url if self.enabled else ""

    def test(self) -> dict:
        """Проверяет доступность прокси. Возвращает dict с результатом."""
        proxies = {"http": self.proxy_url, "https": self.proxy_url}
        test_url = "http://httpbin.org/ip"
        try:
            start = time.monotonic()
            resp = requests.get(test_url, proxies=proxies, timeout=10)
            elapsed_ms = int((time.monotonic() - start) * 1000)
            ip = resp.json().get("origin", "?")
            return {"ok": True, "ping_ms": elapsed_ms, "ip": ip}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


proxy_manager = ProxyManager(settings.PROXY_URL)
