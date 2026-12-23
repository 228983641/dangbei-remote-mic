import json
import os
import sys
from pathlib import Path
from typing import Dict

APP_VERSION = "1.4.1"

if getattr(sys, "frozen", False):
    RESOURCE_ROOT = Path(sys._MEIPASS)
    APP_DIR = Path(sys.executable).resolve().parent
else:
    RESOURCE_ROOT = Path(__file__).resolve().parent.parent
    APP_DIR = RESOURCE_ROOT

PROJECT_ROOT = APP_DIR
_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(APP_DIR))) / "DangbeiRemoteMic"
_DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = _DATA_DIR / "config.json"
_LEGACY_CONFIG_PATH = APP_DIR / "config.json"

DEFAULT_CONFIG: Dict = {
    "ime_preset": "wetype",
    "ime_mode_override": "auto",
    "custom_hotkey": "lalt+z",
    "custom_mode": "hold",
    "gain_db": 14.0,
    "output_device": "",
    "auto_start_service": True,
    "hide_to_tray_on_close": True,
    "swallow_f5": True,
    "auto_send_after_voice": False,
    "voice_stop_timeout_ms": 300,
    "ai_key_mapping_enabled": True,
    "button_actions": {
        "power": "screen_toggle",
        "up": "scroll_up",
        "down": "scroll_down",
        "left": "smart_app_switch",
        "right": "smart_app_switch",
        "ok": "send",
        "back": "esc",
        "home": "task_view",
        "menu": "paste",
        "vol_up": "none",
        "vol_down": "none",
        "side_red": "undo",
        "side_white": "wetype_phrases",
    },
    "button_double_actions": {
        "side_red": "qq_screenshot",
        "side_white": "win_clipboard",
    },
    "button_codes": {
        "power": "cc:0x0030",
        "voice": "kbd:0x3e",
        "up": "kbd:0x52",
        "down": "kbd:0x51",
        "left": "kbd:0x50",
        "right": "kbd:0x4f",
        "ok": "kbd:0x28",
        "back": "cc:0x0224",
        "home": "cc:0x0223",
        "menu": "cc:0x0040",
        "vol_up": "cc:0x00e9",
        "vol_down": "cc:0x00ea",
        "side_red": "kbd:0x65",
        "side_white": "kbd:0x4a",
    },
    "port": 18765,
}


def load_config() -> Dict:
    cfg = dict(DEFAULT_CONFIG)
    src_path = CONFIG_PATH if CONFIG_PATH.exists() else _LEGACY_CONFIG_PATH
    if src_path.exists():
        try:
            saved = json.loads(src_path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    return cfg


def save_config(cfg: Dict):
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
