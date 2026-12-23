"""
Dangbei Remote Mic (当贝无线麦) — Native Windows Desktop App Entry Point.
Renders a native Windows WebView2 desktop window (no browser tab!) with system tray support.
"""

import argparse
import os
import subprocess
import sys
import threading
import time

import pystray
import webview
from PIL import Image, ImageDraw

from src.bridge import DangbeiMicBridge
from src.config import APP_VERSION
from src.server import create_server
from src.setup_helper import is_admin

CREATE_NO_WINDOW = 0x08000000


def _take_over_existing_instances():
    """Automatically close any older running DangbeiRemoteMic*.exe so users never have to manually exit tray."""
    if not getattr(sys, "frozen", False):
        return
    my_pid = os.getpid()
    parent_pid = os.getppid()
    try:
        ps = (
            f"Get-Process | Where-Object {{ $_.ProcessName -like 'DangbeiRemoteMic*' "
            f"-and $_.Id -ne {my_pid} -and $_.Id -ne {parent_pid} }} | "
            f"Stop-Process -Force -ErrorAction SilentlyContinue"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
            capture_output=True,
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
        time.sleep(0.35)
    except Exception:
        pass


def _create_tray_icon_image(active: bool = True) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = (26, 115, 232, 255) if active else (100, 116, 139, 255)
    draw.ellipse((4, 4, 60, 60), fill=bg)
    draw.rounded_rectangle((24, 14, 40, 36), radius=8, fill=(255, 255, 255, 255))
    draw.arc((18, 22, 46, 44), start=0, end=180, fill=(255, 255, 255, 255), width=3)
    draw.line((32, 44, 32, 51), fill=(255, 255, 255, 255), width=3)
    draw.line((24, 51, 40, 51), fill=(255, 255, 255, 255), width=3)
    return img


def main():
    parser = argparse.ArgumentParser(description="Dangbei Remote Mic for Windows")
    parser.add_argument("--minimized", action="store_true", help="Start hidden in system tray")
    parser.add_argument("--headless", action="store_true", help="Run HTTP API server only (no GUI)")
    args = parser.parse_args()

    _take_over_existing_instances()

    bridge = DangbeiMicBridge()
    port = int(bridge.config.get("port", 18765))
    url = f"http://127.0.0.1:{port}"

    server = create_server(bridge, "127.0.0.1", port)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    if bridge.config.get("auto_start_service", True) and is_admin():
        # Start audio sink + ETW on a dedicated background thread AFTER WebView2 initializes
        # so PortAudio WASAPI COM never collides with WebView2's main-thread STA COM apartment.
        if args.headless:
            bridge.start()
        else:
            threading.Timer(0.8, bridge.start).start()

    if args.headless:
        try:
            server_thread.join()
        except KeyboardInterrupt:
            pass
        finally:
            bridge.stop()
            server.shutdown()
        return

    quitting = {"flag": False}
    window_ref = {"win": None}
    tray_ref = {"icon": None}

    def do_quit():
        quitting["flag"] = True
        bridge.stop()
        server.shutdown()
        if tray_ref["icon"]:
            try:
                tray_ref["icon"].stop()
            except Exception:
                pass
        if window_ref["win"]:
            try:
                window_ref["win"].destroy()
            except Exception:
                pass
        os._exit(0)

    def show_window(_icon=None, _item=None):
        if window_ref["win"]:
            try:
                window_ref["win"].show()
                window_ref["win"].restore()
            except Exception:
                pass

    def run_tray():
        icon = pystray.Icon(
            "DangbeiRemoteMic",
            _create_tray_icon_image(True),
            f"当贝无线麦 {APP_VERSION}",
            menu=pystray.Menu(
                pystray.MenuItem("打开主窗口", show_window, default=True),
                pystray.MenuItem("启动语音桥接", lambda *_: bridge.start()),
                pystray.MenuItem("停止语音桥接", lambda *_: bridge.stop()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("完全退出", lambda *_: do_quit()),
            ),
        )
        tray_ref["icon"] = icon
        icon.run()

    threading.Thread(target=run_tray, daemon=True).start()

    win = webview.create_window(
        title=f"当贝无线麦 {APP_VERSION}",
        url=url,
        width=1040,
        height=720,
        min_size=(920, 620),
        hidden=args.minimized,
    )
    window_ref["win"] = win

    def on_closing():
        if quitting["flag"]:
            return True
        if bridge.config.get("hide_to_tray_on_close", True):
            win.hide()
            return False  # cancel close, stay in tray
        do_quit()
        return True

    win.events.closing += on_closing
    webview.start(gui="edgechromium")


if __name__ == "__main__":
    main()
