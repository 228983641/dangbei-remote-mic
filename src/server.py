"""
Local HTTP API & UI server for Dangbei Remote Mic native desktop window.
"""

import json
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from src.audio_sink import list_output_devices
from src.bridge import TEST_WAV_PATH, DangbeiMicBridge
from src.config import APP_VERSION, RESOURCE_ROOT
from src.setup_helper import (
    create_desktop_shortcut,
    open_bluetooth_settings,
    open_sound_settings,
    set_etw_sensitive_flag,
    set_startup_enabled,
)
from src.updater import check_for_updates, get_update_progress, start_download_and_apply

UI_INDEX = RESOURCE_ROOT / "ui" / "index.html"


def create_server(bridge: DangbeiMicBridge, host: str = "127.0.0.1", port: int = 18765) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, obj, code: int = 200):
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self):
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                html = UI_INDEX.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return
            if path == "/api/status":
                force = "force=1" in self.path
                self._send_json(bridge.get_status(force_diag=force))
                return
            if path == "/api/devices":
                do_refresh = "refresh=1" in self.path
                self._send_json({"devices": bridge.get_output_devices(refresh=do_refresh)})
                return
            if path == "/api/update/check":
                self._send_json(check_for_updates(APP_VERSION))
                return
            if path == "/api/update/progress":
                self._send_json(get_update_progress())
                return
            if path in ("/assets/donate_wechat.png", "/assets/donate_alipay.jpg"):
                fname = path.split("/")[-1]
                fp = RESOURCE_ROOT / "assets" / fname
                if not fp.exists():
                    self._send_json({"error": "not_found"}, 404)
                    return
                ctype = "image/png" if fname.endswith(".png") else "image/jpeg"
                raw = fp.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "public, max-age=3600")
                self.end_headers()
                self.wfile.write(raw)
                return
            if path == "/api/test/audio.wav":
                if not TEST_WAV_PATH.exists():
                    self._send_json({"error": "no_recording"}, 404)
                    return
                wav_bytes = TEST_WAV_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(wav_bytes)
                return
            self._send_json({"error": "not_found"}, 404)

        def do_POST(self):
            path = self.path.split("?")[0]
            body = self._read_json()
            if path == "/api/service/start":
                self._send_json(bridge.start())
                return
            if path == "/api/service/stop":
                bridge.stop()
                self._send_json({"ok": True})
                return
            if path == "/api/config":
                updated = bridge.update_config(body)
                self._send_json({"ok": True, "config": updated})
                return
            if path == "/api/keys/preset-ai":
                updated = bridge.apply_ai_key_preset()
                self._send_json({"ok": True, "config": updated})
                return
            if path == "/api/keys/learn":
                btn_id = body.get("button_id")
                self._send_json(bridge.start_learn_button(btn_id))
                return
            if path == "/api/setup/desktop-shortcut":
                ok = create_desktop_shortcut()
                self._send_json({"ok": ok})
                return
            if path == "/api/update/apply":
                url = str(body.get("download_url", ""))
                self._send_json(start_download_and_apply(url, on_before_exit=bridge.stop))
                return
            if path == "/api/setup/etw":
                enabled = bool(body.get("enabled", True))
                ok = set_etw_sensitive_flag(enabled)
                self._send_json({"ok": ok, "enabled": enabled})
                return
            if path == "/api/setup/startup":
                enabled = bool(body.get("enabled", False))
                ok = set_startup_enabled(enabled)
                self._send_json({"ok": ok, "enabled": enabled})
                return
            if path == "/api/system/bluetooth":
                open_bluetooth_settings()
                self._send_json({"ok": True})
                return
            if path == "/api/system/sound":
                open_sound_settings()
                self._send_json({"ok": True})
                return
            if path == "/api/system/open-url":
                url = str(body.get("url", ""))
                if url.startswith(("https://", "http://")):
                    webbrowser.open(url)
                self._send_json({"ok": True})
                return
            if path == "/api/test/start":
                self._send_json(bridge.start_mic_test())
                return
            self._send_json({"error": "not_found"}, 404)

    return ThreadingHTTPServer((host, port), Handler)
