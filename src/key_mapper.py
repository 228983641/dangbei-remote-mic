"""
Low-level Windows keyboard hook (WH_KEYBOARD_LL) for:
1. Swallowing F5 (0x74) when Dangbei voice key is held so browsers/IDEs don't accidentally refresh!
2. Mapping physical Dangbei remote keys (via ETW HID report 0x002F) to custom shortcuts / AI actions.
"""

import ctypes
import ctypes.wintypes as wt
import threading
import time
from typing import Callable, Dict, Optional

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
VK_F5 = 0x74
LLKHF_INJECTED = 0x10


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HHOOK
user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
user32.UnhookWindowsHookEx.restype = wt.BOOL
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostThreadMessageW.restype = wt.BOOL

# Known Dangbei HID Keyboard usage codes (from handle 0x002F report[2])
DANGBEI_KEYS = [
    {"code": "0x52", "name": "方向上 (Up)", "default": ""},
    {"code": "0x51", "name": "方向下 (Down)", "default": ""},
    {"code": "0x50", "name": "方向左 (Left)", "default": ""},
    {"code": "0x4f", "name": "方向右 (Right)", "default": ""},
    {"code": "0x28", "name": "确认键 (OK)", "default": "enter"},
    {"code": "0x29", "name": "返回键 (Back)", "default": "esc"},
    {"code": "0x4a", "name": "主页键 (Home)", "default": ""},
    {"code": "0x65", "name": "菜单键 (Menu)", "default": ""},
]

AI_CODING_PRESET_BINDINGS = {
    "0x52": "pgup",
    "0x51": "pgdn",
    "0x50": "lctrl+z",
    "0x4f": "tab",
    "0x28": "enter",
    "0x29": "esc",
    "0x4a": "lalt+tab",
    "0x65": "lctrl+v",
}


class F5SwallowHook:
    """Swallows F5 key events while enabled and fires instant on_f5_down / on_f5_up callbacks (<1ms)."""

    def __init__(
        self,
        on_f5_down: Optional[Callable[[], None]] = None,
        on_f5_up: Optional[Callable[[], None]] = None,
    ):
        self.enabled = True
        self.on_f5_down = on_f5_down
        self.on_f5_up = on_f5_up
        self._f5_held = False
        self._hook = None
        self._thread: Optional[threading.Thread] = None
        self._tid: Optional[int] = None
        self._cb_ref = None
        self._running = False

    def start(self):
        if self._running:
            return
        self._running = True
        self._f5_held = False
        self._thread = threading.Thread(target=self._loop, name="F5SwallowHook", daemon=True)
        self._thread.start()

    def _loop(self):
        self._tid = kernel32.GetCurrentThreadId()

        @HOOKPROC
        def _proc(nCode, wParam, lParam):
            if nCode >= 0:
                kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if kb.vkCode == VK_F5 and not (kb.flags & LLKHF_INJECTED):
                    if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        if not self._f5_held:
                            self._f5_held = True
                            if self.on_f5_down:
                                threading.Thread(target=self.on_f5_down, daemon=True).start()
                    elif wParam in (WM_KEYUP, WM_SYSKEYUP):
                        if self._f5_held:
                            self._f5_held = False
                            if self.on_f5_up:
                                threading.Thread(target=self.on_f5_up, daemon=True).start()
                    if self.enabled:
                        return 1  # swallow F5
            return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

        self._cb_ref = _proc
        self._hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._cb_ref, None, 0)
        if not self._hook:
            self._running = False
            return

        msg = wt.MSG()
        while self._running and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None

    def stop(self):
        self._running = False
        if self._tid:
            user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
