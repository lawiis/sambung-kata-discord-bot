import os
import subprocess
import sys
import threading
from pathlib import Path

import pystray
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).resolve().parent
BOT_SCRIPT = BASE_DIR / "bot.py"
LOG_FILE = BASE_DIR / "bot.log"
PID_FILE = BASE_DIR / "bot.pid"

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


def on_exit(icon: pystray.Icon, item: pystray.MenuItem) -> None:
    stop_bot()
    icon.stop()


def main() -> None:
    start_bot()
    menu = pystray.Menu(
        pystray.MenuItem("Sambung Kata Bot (Tray)", None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Restart Bot", on_restart),
        pystray.MenuItem("Buka Log (bot.log)", on_open_log),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Stop & Keluar", on_exit),
    )
    icon = pystray.Icon("sambung-kata-bot", create_icon_image(), "Sambung Kata Bot", menu)
    icon.run()


if __name__ == "__main__":
    main()
