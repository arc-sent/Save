import ssl
import os
import re
import logging
import traceback
import threading

# SSL-патч: некоторые CDN обрывают TLS-рукопожатие при стандартных настройках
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

_orig_ssl_ctx = ssl.create_default_context

def _patched_ssl_ctx(*args, **kwargs):
    ctx = _orig_ssl_ctx(*args, **kwargs)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    if hasattr(ssl, "OP_LEGACY_SERVER_CONNECT"):
        ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
    return ctx

ssl.create_default_context = _patched_ssl_ctx

import requests as req_lib
import yt_dlp
from dotenv import load_dotenv
from flask import Flask, request, jsonify, send_from_directory

load_dotenv()

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

app = Flask(__name__)

DOWNLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "download")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

PROXY_URL = os.getenv("PROXY_URL", "")

downloads = {}
downloads_lock = threading.Lock()
task_counter = [0]

# Likee: мобильный User-Agent нужен чтобы короткая ссылка вела на страницу с postId
_LIKEE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/20A362"
    ),
    "Referer": "https://likee.video/",
}
# Ловит и короткие (l.likee.video) и длинные (likee.video/v/, likee.video/@user/video/)
_LIKEE_RE = re.compile(r"https?://(?:l\.)?likee\.video/", re.IGNORECASE)


def resolve_url(url: str) -> str:
    """Следует редиректам и возвращает финальный URL. Нужно для шортлинков (l.likee.video и др.)."""
    try:
        proxies = {"http": PROXY_URL, "https": PROXY_URL} if PROXY_URL else None
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,*/*",
        }
        resp = req_lib.get(
            url, allow_redirects=True, timeout=10,
            verify=False, proxies=proxies,
            headers=headers, stream=True,
        )
        resp.close()
        final = resp.url

        from urllib.parse import urlparse
        parsed = urlparse(final)
        if parsed.path in ("", "/"):
            log.warning("URL resolved to site root, using original: %s", url)
            return url

        if final != url:
            log.info("URL resolved: %s → %s", url, final)
        return final
    except Exception as exc:
        log.warning("URL resolve failed (%s), using original: %s", exc, url)
        return url


def _base_ydl_opts() -> dict:
    opts = {
        "outtmpl": os.path.join(DOWNLOAD_DIR, "%(title)s.%(ext)s"),
        "nocheckcertificate": True,
        "legacy_server_connect": True,
        "quiet": False,
        "no_warnings": False,
        "allow_unplayable_formats": True,
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        },
    }
    if PROXY_URL:
        opts["proxy"] = PROXY_URL
    return opts


# ---------------------------------------------------------------------------
# Likee
# ---------------------------------------------------------------------------

def _meta(html: str, prop: str) -> str:
    """Вытаскивает content из <meta property="..." content="..."> или name=..."""
    m = re.search(
        r'<meta[^>]+(?:property|name)=["\']' + re.escape(prop) + r'["\'][^>]+content=["\']([^"\']+)["\']',
        html, re.IGNORECASE,
    ) or re.search(
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']' + re.escape(prop) + r'["\']',
        html, re.IGNORECASE,
    )
    return m.group(1) if m else ""


def likee_get_video_info(short_url: str) -> dict:
    """
    Разворачивает короткую ссылку l.likee.video и достаёт всё из Open Graph тегов страницы.
    og:video содержит прямую MP4-ссылку — API Likee не нужен.
    """
    proxies = {"http": PROXY_URL, "https": PROXY_URL} if PROXY_URL else None

    # Шаг 1 — следуем редиректу мобильным UA (страница сразу возвращает HTML с og:video)
    resp = req_lib.get(
        short_url,
        headers=_LIKEE_HEADERS,
        allow_redirects=True,
        proxies=proxies,
        verify=False,
        timeout=15,
    )
    final_url = resp.url
    html = resp.text
    log.info("Likee redirect: %s → %s  (%d chars)", short_url, final_url, len(html))

    # Шаг 2 — извлекаем прямую ссылку на видео из og:video
    video_url = _meta(html, "og:video:secure_url") or _meta(html, "og:video")
    if not video_url:
        raise ValueError(f"og:video не найден на странице: {final_url}")

    # postId — из диплинка Android/iOS в теге al:android:url или canonical URL
    post_id = ""
    m = re.search(r'postid=(\d+)', html, re.IGNORECASE)
    if m:
        post_id = m.group(1)
    else:
        m = re.search(r'/video/(\d+)', final_url)
        if m:
            post_id = m.group(1)

    title   = _meta(html, "og:title") or post_id
    cover   = _meta(html, "og:image")
    # Автор: ищем @username в canonical или в тексте
    author = ""
    m = re.search(r'/@([^/]+)/video', html)
    if m:
        author = m.group(1)

    log.info("Likee ok: post_id=%s title=%s video_url=%s", post_id, title[:40], video_url[:60])
    return {
        "post_id":   post_id,
        "title":     title,
        "video_url": video_url,
        "cover_url": cover,
        "author":    author,
    }


def run_likee_download(task_id: str, url: str):
    """Качает видео с Likee напрямую через их API, без yt-dlp."""
    log.info("[task %s] Likee download: %s", task_id, url)
    try:
        info = likee_get_video_info(url)
        video_url = info["video_url"]
        fname = f"{info['post_id']}.mp4"
        filepath = os.path.join(DOWNLOAD_DIR, fname)

        proxies = {"http": PROXY_URL, "https": PROXY_URL} if PROXY_URL else None
        with req_lib.get(video_url, headers=_LIKEE_HEADERS, stream=True,
                         proxies=proxies, verify=False, timeout=120) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length", 0))
            downloaded = 0
            with open(filepath, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total:
                        log.debug("[task %s] %.1f%%", task_id, downloaded / total * 100)

        with downloads_lock:
            downloads[task_id]["status"] = "done"
            downloads[task_id]["filename"] = fname
            downloads[task_id]["filepath"] = filepath
            downloads[task_id]["title"] = info["title"]
        log.info("[task %s] Likee done → %s", task_id, filepath)

    except Exception as exc:
        tb = traceback.format_exc()
        log.error("[task %s] Likee failed: %s\n%s", task_id, exc, tb)
        with downloads_lock:
            downloads[task_id]["status"] = "error"
            downloads[task_id]["error"] = str(exc)
            downloads[task_id]["traceback"] = tb


# ---------------------------------------------------------------------------
# yt-dlp
# ---------------------------------------------------------------------------

def _detect_handler(url: str) -> str:
    """Возвращает 'likee' или 'ytdlp' в зависимости от домена."""
    if _LIKEE_RE.match(url):
        return "likee"
    return "ytdlp"


def run_download(task_id: str, url: str, extra_opts: dict):
    handler = _detect_handler(url)
    log.info("[task %s] handler=%s url=%s", task_id, handler, url)

    if handler == "likee":
        run_likee_download(task_id, url)
        return

    log.info("[task %s] start: %s", task_id, url)
    progress_info = {}

    def progress_hook(d):
        status = d.get("status")
        if status == "downloading":
            downloaded = d.get("downloaded_bytes", 0)
            total = d.get("total_bytes") or d.get("total_bytes_estimate", 0)
            progress_info.update({"downloaded": downloaded, "total": total})
            if total:
                log.debug("[task %s] %.1f%% (%d/%d)", task_id, downloaded / total * 100, downloaded, total)
        elif status == "finished":
            progress_info["filename"] = d.get("filename", "")
            log.info("[task %s] finished: %s", task_id, d.get("filename"))
        elif status == "error":
            log.error("[task %s] hook error: %s", task_id, d)

    ydl_opts = _base_ydl_opts()
    ydl_opts["progress_hooks"] = [progress_hook]
    ydl_opts.update(extra_opts)

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

        filename = progress_info.get("filename", "")
        with downloads_lock:
            downloads[task_id]["status"] = "done"
            downloads[task_id]["filename"] = os.path.basename(filename)
            downloads[task_id]["filepath"] = filename
        log.info("[task %s] done → %s", task_id, filename)

    except Exception as exc:
        tb = traceback.format_exc()
        log.error("[task %s] failed: %s\n%s", task_id, exc, tb)
        with downloads_lock:
            downloads[task_id]["status"] = "error"
            downloads[task_id]["error"] = str(exc)
            downloads[task_id]["traceback"] = tb


# ---------------------------------------------------------------------------
# Flask routes
# ---------------------------------------------------------------------------

@app.route("/", methods=["GET"])
def index():
    return jsonify({
        "proxy": PROXY_URL or "disabled",
        "download_dir": DOWNLOAD_DIR,
        "routing": {
            "likee  → custom": ["likee.video/*", "l.likee.video/*"],
            "ytdlp → yt-dlp":  ["tiktok.com", "soundcloud.com", "youtube.com", "instagram.com", "twitter.com", "и др."],
        },
        "endpoints": {
            "POST /download":     {
                "url":           "required",
                "format":        "optional (только для yt-dlp)",
                "extract_audio": "bool (только для yt-dlp)",
                "audio_format":  "mp3 (только для yt-dlp)",
            },
            "GET  /status/<id>":  "статус задачи",
            "GET  /tasks":        "все задачи",
            "POST /info":         "метаданные через yt-dlp (не работает для Likee)",
            "POST /likee/info":   "метаданные Likee: postId, title, author, video_url",
            "GET  /files":        "список файлов в папке download",
            "GET  /files/<name>": "скачать файл",
        }
    })


@app.route("/download", methods=["POST"])
def start_download():
    data = request.get_json(force=True, silent=True) or {}
    url = data.get("url", "").strip()

    if not url:
        return jsonify({"error": "url is required"}), 400

    extra_opts = {}

    if "format" in data:
        extra_opts["format"] = data["format"]

    if data.get("extract_audio"):
        extra_opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": data.get("audio_format", "mp3"),
        }]

    with downloads_lock:
        task_counter[0] += 1
        task_id = str(task_counter[0])
        downloads[task_id] = {
            "status": "downloading",
            "url": url,
            "filename": "",
            "filepath": "",
            "error": "",
            "traceback": "",
        }

    threading.Thread(target=run_download, args=(task_id, url, extra_opts), daemon=True).start()
    log.info("POST /download — task %s started for %s", task_id, url)

    return jsonify({"task_id": task_id, "status": "started"}), 202


@app.route("/status/<task_id>", methods=["GET"])
def get_status(task_id):
    with downloads_lock:
        task = downloads.get(task_id)

    if task is None:
        return jsonify({"error": "task not found"}), 404

    return jsonify({"task_id": task_id, **task})


@app.route("/tasks", methods=["GET"])
def list_tasks():
    with downloads_lock:
        snapshot = dict(downloads)

    return jsonify([{"task_id": tid, **info} for tid, info in snapshot.items()])


@app.route("/info", methods=["POST"])
def get_info():
    data = request.get_json(force=True, silent=True) or {}
    url = data.get("url", "").strip()

    if not url:
        return jsonify({"error": "url is required"}), 400

    ydl_opts = _base_ydl_opts()
    ydl_opts.pop("outtmpl", None)

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            return jsonify({
                "title":         info.get("title"),
                "duration":      info.get("duration"),
                "uploader":      info.get("uploader"),
                "extractor":     info.get("extractor"),
                "thumbnail":     info.get("thumbnail"),
                "formats_count": len(info.get("formats", [])),
            })
    except Exception as exc:
        tb = traceback.format_exc()
        log.error("POST /info error: %s\n%s", exc, tb)
        return jsonify({"error": str(exc), "traceback": tb}), 400


@app.route("/likee/info", methods=["POST"])
def likee_info():
    """Возвращает метаданные и прямую ссылку на mp4 по короткой ссылке Likee."""
    data = request.get_json(force=True, silent=True) or {}
    url = data.get("url", "").strip()
    if not url:
        return jsonify({"error": "url is required"}), 400

    try:
        info = likee_get_video_info(url)
        return jsonify(info)
    except Exception as exc:
        tb = traceback.format_exc()
        log.error("POST /likee/info error: %s\n%s", exc, tb)
        return jsonify({"error": str(exc), "traceback": tb}), 400


@app.route("/files", methods=["GET"])
def list_files():
    files = []
    for name in sorted(os.listdir(DOWNLOAD_DIR)):
        path = os.path.join(DOWNLOAD_DIR, name)
        if os.path.isfile(path):
            files.append({
                "name": name,
                "size_mb": round(os.path.getsize(path) / 1024 / 1024, 2),
            })
    return jsonify({"count": len(files), "files": files})


@app.route("/files/<path:filename>", methods=["GET"])
def serve_file(filename):
    return send_from_directory(DOWNLOAD_DIR, filename, as_attachment=True)


if __name__ == "__main__":
    log.info("Download folder : %s", DOWNLOAD_DIR)
    log.info("Proxy           : %s", PROXY_URL or "disabled")
    log.info("Starting server on http://0.0.0.0:5000")
    app.run(host="0.0.0.0", port=5000, debug=False)
