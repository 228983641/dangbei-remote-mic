import json
import sys
from pathlib import Path
from typing import Dict

APP_VERSION = "1.1.3"

if getattr(sys, "frozen", False):
    RESOURCE_ROOT = Path(sys._MEIPASS)
    APP_DIR = Path(sys.executable).resolve().parent
else:
    RESOURCE_ROOT = Path(__file__).resolve().parent.parent
    APP_DIR = RESOURCE_ROOT

PROJECT_ROOT = APP_DIR
CONFIG_PATH = APP_DIR / "config.json"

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
    "voice_stop_timeout_ms": 300,
    "ai_key_mapping_enabled": False,
    "key_bindings": {
        "0x52": "",
        "0x51": "",
        "0x50": "",
        "0x4f": "",
        "0x28": "enter",
        "0x29": "esc",
        "0x4a": "",
        "0x65": "",
    },
    "port": 18765,
}


def load_config() -> Dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    return cfg


def save_config(cfg: Dict):
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
