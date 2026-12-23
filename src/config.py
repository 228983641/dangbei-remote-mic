import copy
import json
import os
import sys
from pathlib import Path
from typing import Dict

APP_VERSION = "1.5.4"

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
        "power": "blackout_toggle",
        "up": "pgup",
        "down": "pgdn",
        "left": "win_prev",
        "right": "win_next",
        "ok": "send",
        "back": "esc",
        "home": "blackout_toggle",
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
    "button_long_actions": {
        "side_red": "toggle_auto_send",
        "side_white": "toggle_always_on_top",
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
        "side_red": "kbd:0x40",
        "side_white": "kbd:0x3f",
    },
    "port": 18765,
}


_NESTED_DICT_KEYS = (
    "button_actions",
    "button_double_actions",
    "button_long_actions",
    "button_codes",
)


def load_config() -> Dict:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    src_path = CONFIG_PATH if CONFIG_PATH.exists() else _LEGACY_CONFIG_PATH
    if src_path.exists():
        try:
            saved = json.loads(src_path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                for k, v in saved.items():
                    if k in _NESTED_DICT_KEYS and isinstance(v, dict) and isinstance(cfg.get(k), dict):
                        merged = dict(cfg[k])
                        merged.update(v)
                        cfg[k] = merged
                    else:
                        cfg[k] = v
        except Exception:
            pass
    return cfg


def save_config(cfg: Dict):
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
