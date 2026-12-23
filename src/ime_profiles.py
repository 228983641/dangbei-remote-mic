"""
Built-in Chinese Voice IME presets & reliable Windows SendInput hotkey injector.
Supports hold-to-talk (按住说话) and toggle (按一下开始/松手结束) modes.
"""

import ctypes
import ctypes.wintypes as wt
import time
from typing import Dict, List

user32 = ctypes.windll.user32

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

VK_MAP: Dict[str, int] = {
    "lalt": 0xA4, "ralt": 0xA5, "alt": 0x12,
    "lctrl": 0xA2, "rctrl": 0xA3, "ctrl": 0x11,
    "lshift": 0xA0, "rshift": 0xA1, "shift": 0x10,
    "lwin": 0x5B, "rwin": 0x5C, "win": 0x5B,
    "enter": 0x0D, "esc": 0x1B, "space": 0x20, "tab": 0x09, "backspace": 0x08,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "pgup": 0x21, "pgdn": 0x22, "home": 0x24, "end": 0x23,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}
for ch in "abcdefghijklmnopqrstuvwxyz":
    VK_MAP[ch] = ord(ch.upper())
for d in "0123456789":
    VK_MAP[d] = ord(d)

EXTENDED_VKS = {0xA3, 0xA5, 0x5B, 0x5C, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28}


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_void_p),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUT_UNION)]


def _send_vk(vk: int, is_up: bool = False):
    flags = KEYEVENTF_KEYUP if is_up else 0
    if vk in EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    scan = user32.MapVirtualKeyW(vk, 0)
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki = KEYBDINPUT(vk, scan, flags, 0, None)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def parse_hotkey(hotkey_str: str) -> List[int]:
    if not hotkey_str:
        return []
    parts = [p.strip().lower() for p in hotkey_str.split("+") if p.strip()]
    return [VK_MAP[p] for p in parts if p in VK_MAP]


def tap_hotkey(hotkey_str: str):
    vks = parse_hotkey(hotkey_str)
    for idx, vk in enumerate(vks):
        _send_vk(vk, False)
        if idx < len(vks) - 1:
            time.sleep(0.015)
    time.sleep(0.04)
    for idx, vk in enumerate(reversed(vks)):
        _send_vk(vk, True)
        if idx < len(vks) - 1:
            time.sleep(0.015)


# Built-in mainstream voice IME presets
IME_PRESETS: Dict[str, Dict] = {
    "wetype": {
        "id": "wetype",
        "name": "微信输入法 (WeType)",
        "hotkey": "lalt+z",
        "mode": "hold",
        "tip": "在微信输入法设置中开启「语音输入」并将麦克风选为 CABLE Output。默认按住 Left Alt + Z 说话、松手结束（也可在下方切为点按切换模式）。",
    },
    "doubao": {
        "id": "doubao",
        "name": "豆包输入法 (Doubao IME)",
        "hotkey": "ralt",
        "mode": "hold",
        "tip": "在豆包输入法中将语音输入快捷键设为右 Alt（长按），系统默认麦克风选 CABLE Output。",
    },
    "sogou": {
        "id": "sogou",
        "name": "搜狗输入法 (Sogou)",
        "hotkey": "rctrl",
        "mode": "hold",
        "tip": "在搜狗输入法语音设置中绑定右 Ctrl 为按住说话，并选择 CABLE Output 为录音设备。",
    },
    "iflytek": {
        "id": "iflytek",
        "name": "讯飞输入法 (iFlyTek)",
        "hotkey": "f6",
        "mode": "toggle",
        "tip": "在讯飞输入法 PC 版设置语音快捷键为 F6（按下开始、松手自动再按一次结束）。",
    },
    "win_dictation": {
        "id": "win_dictation",
        "name": "Windows 系统语音输入 (Win+H)",
        "hotkey": "lwin+h",
        "mode": "toggle",
        "tip": "无需安装第三方输入法，直接调用 Windows 11 原生听写，需将系统默认麦克风设为 CABLE Output。",
    },
    "mic_only": {
        "id": "mic_only",
        "name": "纯无线麦克风模式（无热键）",
        "hotkey": "",
        "mode": "none",
        "tip": "不发送任何键盘热键，仅把当贝遥控器语音实时推流到 VB-Cable，供任意软件直接使用。",
    },
    "custom": {
        "id": "custom",
        "name": "自定义快捷键",
        "hotkey": "ralt",
        "mode": "hold",
        "tip": "自由填写任意组合键（如 lalt+z / ralt / rctrl / f8），支持按住模式或切换模式。",
    },
}


class HotkeyController:
    """Manages press/release transitions for hold or toggle IME voice hotkeys."""

    def __init__(self, hotkey: str = "lalt+z", mode: str = "hold"):
        self.hotkey = hotkey
        self.mode = mode
        self._active = False
        self._held_vks: List[int] = []

    def configure(self, hotkey: str, mode: str):
        if self._active:
            self.on_voice_stop()
        self.hotkey = hotkey
        self.mode = mode

    def on_voice_start(self):
        if self._active or self.mode == "none" or not self.hotkey:
            return
        vks = parse_hotkey(self.hotkey)
        if not vks:
            return
        self._active = True
        if self.mode == "hold":
            self._held_vks = vks
            for idx, vk in enumerate(vks):
                _send_vk(vk, False)
                if idx < len(vks) - 1:
                    time.sleep(0.015)
        elif self.mode == "toggle":
            tap_hotkey(self.hotkey)

    def on_voice_stop(self):
        if not self._active:
            return
        self._active = False
        if self.mode == "hold":
            for idx, vk in enumerate(reversed(self._held_vks)):
                _send_vk(vk, True)
                if idx < len(self._held_vks) - 1:
                    time.sleep(0.015)
            self._held_vks = []
        elif self.mode == "toggle":
            tap_hotkey(self.hotkey)
