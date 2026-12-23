import json
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

import pystray
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).resolve().parent
BOT_SCRIPT = BASE_DIR / "bot.py"
LOG_FILE = BASE_DIR / "bot.log"
PID_FILE = BASE_DIR / "bot.pid"
SETTINGS_FILE = BASE_DIR / "data" / "settings.json"
DASHBOARD_URL_FILE = BASE_DIR / "data" / ".dashboard_url"

process_lock = threading.Lock()
bot_process: subprocess.Popen | None = None
log_handle = None


def create_icon_image() -> Image.Image:
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((2, 2, size - 3, size - 3), radius=14, fill=(88, 101, 242, 255))
    font = ImageFont.load_default()
    text = "SK"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text(((size - tw) / 2, (size - th) / 2 - 2), text, fill=(255, 255, 255, 255), font=font)
    return img


def start_bot() -> None:
    global bot_process, log_handle
    with process_lock:
        if bot_process is not None and bot_process.poll() is None:
            return
        log_handle = open(LOG_FILE, "a", encoding="utf-8")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        bot_process = subprocess.Popen(
            [sys.executable, str(BOT_SCRIPT)],
            cwd=str(BASE_DIR),
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        PID_FILE.write_text(str(bot_process.pid), encoding="utf-8")


def stop_bot() -> None:
    global bot_process, log_handle
    with process_lock:
        if bot_process is not None and bot_process.poll() is None:
            bot_process.terminate()
            try:
                bot_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                bot_process.kill()
        bot_process = None
        if PID_FILE.exists():
            try:
                PID_FILE.unlink()
            except OSError:
                pass
        if log_handle is not None:
            log_handle.close()
            log_handle = None


def on_restart(icon: pystray.Icon, item: pystray.MenuItem) -> None:
    stop_bot()
    start_bot()


def on_open_log(icon: pystray.Icon, item: pystray.MenuItem) -> None:
    if not LOG_FILE.exists():
        LOG_FILE.write_text("", encoding="utf-8")
    os.startfile(str(LOG_FILE))


def dashboard_url() -> str:
    """URL dashboard yang sedang hidup. Tray adalah proses terpisah dari bot,
    jadi alamatnya dibaca dari file yang ditulis dashboard saat start."""
    try:
        stored = DASHBOARD_URL_FILE.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    except OSError:
        pass

    port = 8787
    try:
        settings = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        port = int(settings["dashboard"]["port"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return f"http://127.0.0.1:{port}"


def on_open_dashboard(icon: pystray.Icon, item: pystray.MenuItem) -> None:
    webbrowser.open(dashboard_url())


def on_exit(icon: pystray.Icon, item: pystray.MenuItem) -> None:
    stop_bot()
    icon.stop()


def main() -> None:
    start_bot()
    menu = pystray.Menu(
        pystray.MenuItem("Sambung Kata Bot (Tray)", None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Buka Dashboard", on_open_dashboard),
        pystray.MenuItem("Restart Bot", on_restart),
        pystray.MenuItem("Buka Log (bot.log)", on_open_log),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Stop & Keluar", on_exit),
    )
    icon = pystray.Icon("sambung-kata-bot", create_icon_image(), "Sambung Kata Bot", menu)
    icon.run()


if __name__ == "__main__":
    main()
