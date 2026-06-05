import re

_LIKEE_RE   = re.compile(r"https?://(?:l\.)?likee\.video/", re.IGNORECASE)
_VK_RE      = re.compile(r"https?://(?:www\.)?vk\.(?:com|ru)/", re.IGNORECASE)
_YOUTUBE_RE = re.compile(
    r"https?://(?:www\.)?(?:youtube\.com/(?:watch|shorts|embed|v/)|youtu\.be/)",
    re.IGNORECASE,
)
_TWITTER_RE = re.compile(
    r"https?://(?:www\.)?(?:twitter\.com|x\.com)/\w+/status/",
    re.IGNORECASE,
)
_TWITCH_RE    = re.compile(r"https?://(?:www\.)?twitch\.tv/", re.IGNORECASE)


def detect_handler(url: str) -> str:
    """
    'likee'   — кастомный загрузчик (yt-dlp не поддерживает)
    'vk'      — yt-dlp → кастомный парсер страницы
    'twitter' — yt-dlp → fxtwitter API
    'youtube'   — не поддерживается (требует куки)
    'twitch'    — не поддерживается
    'ytdlp'     — TikTok, Instagram, SoundCloud и др.
    """
    if _LIKEE_RE.match(url):
        return "likee"
    if _VK_RE.match(url):
        return "vk"
    if _TWITTER_RE.match(url):
        return "twitter"
    if _YOUTUBE_RE.match(url):
        return "youtube"
    if _TWITCH_RE.match(url):
        return "twitch"
    return "ytdlp"
