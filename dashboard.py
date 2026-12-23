"""Server web dashboard untuk owner bot. Menempel di event loop bot.py (aiohttp)."""

import asyncio
import json
import os
import re
import secrets
import time
from collections import deque
from itertools import islice
from pathlib import Path
from typing import Any, Callable

from aiohttp import web

from config import DEFAULT_SETTINGS, VALID_MODES, VALID_SORTS, get_settings, reset_settings, save_settings

WEB_DIR = Path(__file__).resolve().parent / "web"
TOKEN_FILE = Path("data/.dashboard_token")
URL_FILE = Path("data/.dashboard_url")
SESSION_COOKIE = "sk_session"
MAX_PASTE_BYTES = 8 * 1024 * 1024

_activity: deque[dict[str, Any]] = deque(maxlen=200)
_started_at = time.time()
_write_lock = asyncio.Lock()
last_url: str | None = None


class Bridge:
    """Kontrak yang dipenuhi proses pemilik bot (lihat DashboardBridge di bot.py)."""

    def word_count(self) -> int:
        raise NotImplementedError

    def stats(self) -> dict[str, Any]:
        raise NotImplementedError

    def browse(self, query: str, mode: str, sorting: str, page: int, size: int) -> tuple[list[str], int]:
        raise NotImplementedError

    def classify(self, candidates: list[str]) -> dict[str, list[str]]:
        raise NotImplementedError

    def bot_status(self) -> dict[str, Any]:
        raise NotImplementedError

    def list_channels(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def read_log(self, lines: int) -> str:
        raise NotImplementedError

    def apply_settings(self) -> None:
        raise NotImplementedError

    async def apply_changes(self, add: list[str], remove: list[str]) -> dict[str, Any]:
        raise NotImplementedError

    async def reload_dictionary(self) -> dict[str, Any]:
        raise NotImplementedError

    async def check_word(self, word: str) -> dict[str, Any]:
        raise NotImplementedError

    async def drop_channel(self, user_id: int) -> dict[str, Any]:
        raise NotImplementedError


def log_event(kind: str, detail: str) -> None:
    _activity.appendleft({"at": time.time(), "kind": kind, "detail": detail})


def get_activity(limit: int = 60) -> list[dict[str, Any]]:
    return list(islice(_activity, max(1, min(limit, 200))))


def resolve_token() -> tuple[str, str]:
    """Token akses dashboard. Mengembalikan (token, sumbernya)."""
    from_env = os.getenv("DASHBOARD_TOKEN", "").strip()
    if from_env:
        return from_env, "env"

    existing = os.getenv("DASHBOARD_TOKEN_FILE", "").strip()
    token_path = Path(existing) if existing else TOKEN_FILE
    try:
        if token_path.exists():
            stored = token_path.read_text(encoding="utf-8").strip()
            if stored:
                return stored, "file"
    except OSError:
        pass

    token = secrets.token_urlsafe(18)
    try:
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(token, encoding="utf-8")
    except OSError:
        return token, "session"
    return token, "file"


def _strict_dumps(obj: Any) -> str:
    return json.dumps(obj, allow_nan=False)


def json_response(payload: Any, status: int = 200) -> web.Response:
    # allow_nan=False: NaN/Infinity bukan JSON valid. Tanpa ini browser gagal mem-parse
    # seluruh respons dan dashboard tampak "tidak terhubung" tanpa pesan error apa pun.
    return web.json_response(payload, status=status, dumps=_strict_dumps)


def _json_error(message: str, status: int = 400, **extra: Any) -> web.Response:
    return json_response({"ok": False, "error": message, **extra}, status=status)


async def _payload(request: web.Request) -> Any:
    try:
        return await request.json()
    except (json.JSONDecodeError, ValueError):
        raise web.HTTPBadRequest(text="Body harus JSON yang valid.")


def _word_list(value: Any, field: str, limit: int = 5000) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [part for part in value.replace(",", " ").replace(";", " ").split()]
    if not isinstance(value, list):
        raise web.HTTPBadRequest(text=f"`{field}` harus array kata.")
    if len(value) > limit:
        raise web.HTTPBadRequest(text=f"`{field}` maksimal {limit} entri sekali jalan.")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise web.HTTPBadRequest(text=f"`{field}` hanya boleh berisi teks.")
        cleaned = item.strip().lower()
        if cleaned:
            out.append(cleaned)
    return out


def _supplied_token(request: web.Request) -> str:
    cookie = request.cookies.get(SESSION_COOKIE, "")
    if cookie:
        return cookie
    header = request.headers.get("Authorization", "")
    if header[:7].lower() == "bearer ":
        return header[7:].strip()
    return ""


def _authorised(request: web.Request, token: str) -> bool:
    return secrets.compare_digest(_supplied_token(request), token)


def create_app(bridge: Bridge, token: str) -> web.Application:
    app = web.Application(client_max_size=MAX_PASTE_BYTES)
    app["bridge"] = bridge
    app["token"] = token

    @web.middleware
    async def guard(request: web.Request, handler: Callable) -> web.StreamResponse:
        path = request.path
        public = (
            not path.startswith("/api/")
            or path == "/api/login"
            or path == "/api/session"
        )
        if not public and not _authorised(request, token):
            return _json_error("Sesi dashboard belum valid. Masukkan token dulu.", 401)
        try:
            response = await handler(request)
        except web.HTTPException:
            raise
        except NotImplementedError:
            return _json_error("Fitur ini tidak tersedia pada proses ini.", 501)
        except Exception as exc:  # noqa: BLE001 - laporkan apa adanya ke UI
            log_event("error", f"{type(exc).__name__}: {exc}")
            return _json_error(f"{type(exc).__name__}: {exc}"[:400], 500)

        # Asset UI tidak boleh di-cache supaya perubahan tampilan langsung terlihat.
        if path == "/" or path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.middlewares.append(guard)

    async def index(request: web.Request) -> web.Response:
        return web.FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})

    async def api_session(request: web.Request) -> web.Response:
        return json_response({"ok": True, "authenticated": _authorised(request, token)})

    async def api_login(request: web.Request) -> web.Response:
        data = await _payload(request)
        supplied = str(data.get("token", "")) if isinstance(data, dict) else ""
        if not secrets.compare_digest(supplied, token):
            log_event("auth", "Percobaan login dengan token salah")
            return _json_error("Token salah.", 401)
        response = json_response({"ok": True})
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=7 * 24 * 3600,
            httponly=True,
            samesite="Strict",
            path="/",
        )
        log_event("auth", "Login dashboard berhasil")
        return response

    async def api_logout(request: web.Request) -> web.Response:
        response = json_response({"ok": True})
        response.del_cookie(SESSION_COOKIE, path="/")
        return response

    async def api_overview(request: web.Request) -> web.Response:
        loop = asyncio.get_running_loop()
        status = await loop.run_in_executor(None, bridge.bot_status)
        stats = await loop.run_in_executor(None, bridge.stats)
        return json_response(
            {
                "ok": True,
                "bot": status,
                "dictionary": stats,
                "activity": get_activity(12),
                "server_uptime_s": int(time.time() - _started_at),
            }
        )

    async def api_words_get(request: web.Request) -> web.Response:
        query = request.query.get("q", "").strip().lower()
        mode = request.query.get("mode", "prefix")
        sorting = request.query.get("sort", "az")
        if query and not re.fullmatch(r"[a-z]+", query):
            return _json_error("Query hanya boleh huruf a-z, atau dikosongkan untuk menjelajah semua kata.")
        if mode not in VALID_MODES:
            return _json_error(f"Mode harus salah satu dari: {', '.join(VALID_MODES)}.")
        if sorting not in VALID_SORTS:
            return _json_error(f"Urutan harus salah satu dari: {', '.join(VALID_SORTS)}.")
        try:
            page = max(0, int(request.query.get("page", 0)))
            size = max(1, min(200, int(request.query.get("size", 40))))
        except ValueError:
            return _json_error("`page` dan `size` harus angka.")

        loop = asyncio.get_running_loop()
        items, total = await loop.run_in_executor(
            None, bridge.browse, query, mode, sorting, page, size
        )
        return json_response(
            {
                "ok": True,
                "items": items,
                "total": total,
                "page": page,
                "size": size,
                "pages": max(1, (total + size - 1) // size),
            }
        )

    async def api_words_preview(request: web.Request) -> web.Response:
        data = await _payload(request)
        text = data.get("text", "") if isinstance(data, dict) else ""
        if not isinstance(text, str):
            return _json_error("`text` harus berupa teks.")
        if len(text) > 400_000:
            return _json_error("Tempelan terlalu besar (maksimal 400 ribu karakter).")

        candidates = [part.strip().lower() for part in re.split(r"[\s,;]+", text) if part.strip()]
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, bridge.classify, candidates)
        result["parsed"] = len(candidates)
        return json_response({"ok": True, **result})

    async def api_words_post(request: web.Request) -> web.Response:
        data = await _payload(request)
        if not isinstance(data, dict):
            return _json_error("Body harus berupa object.")
        add = _word_list(data.get("add"), "add")
        remove = _word_list(data.get("remove"), "remove")
        if not add and not remove:
            return _json_error("Tidak ada kata yang diminta untuk diubah.")

        async with _write_lock:
            report = await bridge.apply_changes(add, remove)

        if report["added"]:
            log_event("tambah", f"{len(report['added'])} kata ditambahkan via dashboard")
        if report["removed"]:
            log_event("hapus", f"{len(report['removed'])} kata dihapus via dashboard")
        return json_response({"ok": True, **report})

    async def api_words_check(request: web.Request) -> web.Response:
        data = await _payload(request)
        word = str(data.get("word", "")).strip().lower() if isinstance(data, dict) else ""
        if not re.fullmatch(r"[a-z]+", word):
            return _json_error("Masukkan satu kata dengan huruf a-z.")
        result = await bridge.check_word(word)
        return json_response({"ok": True, **result})

    async def api_reload(request: web.Request) -> web.Response:
        async with _write_lock:
            result = await bridge.reload_dictionary()
        log_event("reload", f"Kamus dimuat ulang: {result['count']:,} kata dalam {result['ms']} ms")
        return json_response({"ok": True, **result})

    async def api_settings_get(request: web.Request) -> web.Response:
        return json_response({"ok": True, "settings": get_settings(), "defaults": DEFAULT_SETTINGS})

    async def api_settings_put(request: web.Request) -> web.Response:
        data = await _payload(request)
        cleaned, errors = save_settings(data)
        if errors:
            return _json_error("Setting belum valid.", 422, errors=errors)

        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, bridge.apply_settings)
        log_event("setting", "Setting bot diperbarui via dashboard")
        return json_response({"ok": True, "settings": cleaned})

    async def api_settings_reset(request: web.Request) -> web.Response:
        loop = asyncio.get_running_loop()
        async with _write_lock:
            settings = await loop.run_in_executor(None, reset_settings)
            await loop.run_in_executor(None, bridge.apply_settings)
        log_event("setting", "Setting dikembalikan ke bawaan")
        return json_response({"ok": True, "settings": settings})

    async def api_channels_get(request: web.Request) -> web.Response:
        loop = asyncio.get_running_loop()
        rows = await loop.run_in_executor(None, bridge.list_channels)
        return json_response({"ok": True, "channels": rows})

    async def api_channels_delete(request: web.Request) -> web.Response:
        data = await _payload(request)
        raw = data.get("user_id") if isinstance(data, dict) else None
        try:
            user_id = int(str(raw))
        except (TypeError, ValueError):
            return _json_error("`user_id` harus berupa angka.")
        result = await bridge.drop_channel(user_id)
        log_event("channel", f"Hapus channel pribadi {user_id}: {result['message']}")
        return json_response({"ok": bool(result["ok"]), **result})

    async def api_activity(request: web.Request) -> web.Response:
        try:
            limit = max(1, min(200, int(request.query.get("limit", 60))))
        except ValueError:
            limit = 60
        return json_response({"ok": True, "activity": get_activity(limit)})

    async def api_log(request: web.Request) -> web.Response:
        try:
            lines = max(1, min(2000, int(request.query.get("lines", 200))))
        except ValueError:
            lines = 200
        loop = asyncio.get_running_loop()
        text = await loop.run_in_executor(None, bridge.read_log, lines)
        return web.Response(text=text)

    app.router.add_get("/", index)
    app.router.add_get("/api/session", api_session)
    app.router.add_post("/api/login", api_login)
    app.router.add_post("/api/logout", api_logout)
    app.router.add_get("/api/overview", api_overview)
    app.router.add_get("/api/words", api_words_get)
    app.router.add_post("/api/words/preview", api_words_preview)
    app.router.add_post("/api/words", api_words_post)
    app.router.add_post("/api/words/check", api_words_check)
    app.router.add_post("/api/dictionary/reload", api_reload)
    app.router.add_get("/api/settings", api_settings_get)
    app.router.add_put("/api/settings", api_settings_put)
    app.router.add_post("/api/settings/reset", api_settings_reset)
    app.router.add_get("/api/channels", api_channels_get)
    app.router.add_post("/api/channels/delete", api_channels_delete)
    app.router.add_get("/api/activity", api_activity)
    app.router.add_get("/api/log", api_log)
    app.router.add_static("/static", WEB_DIR, show_index=False)
    return app


async def start(bridge: Bridge) -> web.AppRunner | None:
    """Jalankan server dashboard. Mengembalikan runner (atau None jika gagal)."""
    global last_url
    token, source = resolve_token()
    config = get_settings()["dashboard"]
    host = config["host"]
    port = int(config["port"])

    # URL sisa dari proses sebelumnya dihapus dulu supaya tray tidak membuka port mati.
    try:
        URL_FILE.unlink()
    except OSError:
        pass

    app = create_app(bridge, token)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()

    for attempt in range(12):
        candidate = port + attempt
        try:
            site = web.TCPSite(runner, host, candidate, shutdown_timeout=5.0)
            await site.start()
        except OSError as exc:
            if attempt == 11:
                print(f"[ERROR] Dashboard tidak bisa dijalankan di {host}:{port} ({exc})")
                await runner.cleanup()
                return None
            continue
        port = candidate
        break

    print("=" * 62)
    print(f"  Dashboard : http://{host}:{port}")
    print(f"  Token     : {token}   (sumber: {source})")
    print("=" * 62)
    last_url = f"http://{host}:{port}"
    try:
        URL_FILE.parent.mkdir(parents=True, exist_ok=True)
        URL_FILE.write_bytes(last_url.encode("utf-8"))
    except OSError:
        pass
    log_event("sistem", f"Dashboard aktif di {last_url}")
    return runner


async def stop(runner: web.AppRunner) -> None:
    try:
        URL_FILE.unlink()
    except OSError:
        pass
    try:
        await runner.cleanup()
    except Exception:  # noqa: BLE001 - cleanup terbaik saat bot mati
        pass
