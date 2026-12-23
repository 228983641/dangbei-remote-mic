"""
Dangbei Remote Mic (当贝无线麦) — Windows Entry Point.
Starts the local Web dashboard, auto-starts the real-time ETW voice bridge (when elevated),
and runs a lightweight Windows system tray icon.
"""

import argparse
import threading
import webbrowser

import pystray
from PIL import Image, ImageDraw

from src.bridge import DangbeiMicBridge
from src.server import create_server
from src.setup_helper import is_admin


def _create_tray_icon_image(active: bool = True) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = (37, 99, 235, 255) if active else (100, 116, 139, 255)
    draw.ellipse((4, 4, 60, 60), fill=bg)
    # Minimal white microphone glyph
    draw.rounded_rectangle((24, 14, 40, 36), radius=8, fill=(255, 255, 255, 255))
    draw.arc((18, 22, 46, 44), start=0, end=180, fill=(255, 255, 255, 255), width=3)
    draw.line((32, 44, 32, 51), fill=(255, 255, 255, 255), width=3)
    draw.line((24, 51, 40, 51), fill=(255, 255, 255, 255), width=3)
    return img


def main():
    parser = argparse.ArgumentParser(description="Dangbei Remote Mic for Windows")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser UI")
    parser.add_argument("--no-tray", action="store_true", help="Run in headless console mode")
    args = parser.parse_args()

    bridge = DangbeiMicBridge()
    port = int(bridge.config.get("port", 18765))
    url = f"http://127.0.0.1:{port}"

    server = create_server(bridge, "127.0.0.1", port)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    print(f"Dangbei Remote Mic UI: {url}")

    if bridge.config.get("auto_start_service", True) and is_admin():
        res = bridge.start()
        print("Auto-start bridge:", res)

    if not args.no_browser:
        webbrowser.open(url)

    if args.no_tray:
        try:
            server_thread.join()
        except KeyboardInterrupt:
            pass
        finally:
            bridge.stop()
            server.shutdown()
        return

    def on_open(_icon, _item):
        webbrowser.open(url)

    def on_start(_icon, _item):
        bridge.start()

    def on_stop(_icon, _item):
        bridge.stop()

    def on_quit(icon, _item):
        bridge.stop()
        server.shutdown()
        icon.stop()

    icon = pystray.Icon(
        "DangbeiRemoteMic",
        _create_tray_icon_image(True),
        "当贝无线麦 (Dangbei Remote Mic)",
        menu=pystray.Menu(
            pystray.MenuItem("打开控制面板", on_open, default=True),
            pystray.MenuItem("启动语音桥接", on_start),
            pystray.MenuItem("停止语音桥接", on_stop),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", on_quit),
        ),
    )
    icon.run()


if __name__ == "__main__":
    main()
