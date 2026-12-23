"""
Low-level Windows keyboard hook (WH_KEYBOARD_LL) + Rich Dangbei Remote Action Engine:
1. Swallows F5 (0x74) when Dangbei voice key is held so browsers/IDEs don't accidentally refresh.
2. Maps ALL 14 physical buttons on the Dangbei remote (front + right-edge red/white side keys)
   to high-level Windows / AI actions (Send, App Switch, Scroll Chat, Task View, Screen Off/On,
   Switch Voice IME, Undo, Screenshot, Boss Key, or any custom hotkey).
"""

import ctypes
import ctypes.wintypes as wt
import threading
import time
from typing import Callable, Dict, List, Optional

from src.ime_profiles import tap_hotkey

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
dwmapi = ctypes.windll.dwmapi
DWMWA_CLOAKED = 14
WS_EX_TOOLWINDOW = 0x00000080
SW_RESTORE = 9
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
VK_F5 = 0x74
VK_F6 = 0x75
VK_F7 = 0x76
VK_BROWSER_BACK = 0xA6
VK_BROWSER_HOME = 0xAC
LLKHF_INJECTED = 0x10

HWND_BROADCAST = 0xFFFF
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_WHEEL = 0x0800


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

# All physical buttons on the white Dangbei HBG RC remote (front + 2 side buttons)
REMOTE_BUTTONS: List[Dict] = [
    {"id": "power",      "name": "电源键 (多数仅红外)", "default_code": "cc:0x0030",  "default_action": "blackout_toggle", "desc": "注：多数当贝遥控器电源键为纯红外(不发蓝牙包)；如按下无反应，请用已绑好「全屏纯黑模拟息屏」的主页键！"},
    {"id": "voice",      "name": "语音键",     "default_code": "kbd:0x3e",   "default_action": "voice_ptt",     "desc": "内置语音麦克风主按键（按住说话、松手上屏）", "locked": True},
    {"id": "up",         "name": "方向上",     "default_code": "kbd:0x52",   "default_action": "pgup",          "desc": "圆环上键：默认对话向上翻页 (不受鼠标位置影响)"},
    {"id": "down",       "name": "方向下",     "default_code": "kbd:0x51",   "default_action": "pgdn",          "desc": "圆环下键：默认对话向下翻页 (不受鼠标位置影响)"},
    {"id": "left",       "name": "方向左",     "default_code": "kbd:0x50",   "default_action": "win_prev",      "desc": "圆环左键：原生 Win32 瞬间切换到上一个软件窗口（零延迟、零弹窗）"},
    {"id": "right",      "name": "方向右",     "default_code": "kbd:0x4f",   "default_action": "win_next",      "desc": "圆环右键：原生 Win32 瞬间切换到下一个软件窗口（连按依次轮换所有软件）"},
    {"id": "ok",         "name": "OK 确认键",  "default_code": "kbd:0x28",   "default_action": "send",          "desc": "圆环中心键：默认发送消息 (Enter)"},
    {"id": "back",       "name": "返回键",     "default_code": "cc:0x0224",  "default_action": "esc",           "desc": "方向环下方弧形键：默认返回/取消 (Esc)"},
    {"id": "home",       "name": "主页键",     "default_code": "cc:0x0223",  "default_action": "blackout_toggle", "desc": "左下房子键：已自动屏蔽浏览器首页，默认绑定「全屏纯黑模拟息屏」（按一下全屏黑屏，再按一下恢复）"},
    {"id": "menu",       "name": "菜单键 ☰",   "default_code": "cc:0x0040",  "default_action": "paste",         "desc": "右下三横菜单键：默认粘贴 (Ctrl+V)"},
    {"id": "vol_up",     "name": "音量 +",     "default_code": "cc:0x00e9",  "default_action": "none",          "desc": "音量加键：默认保持系统音量调节"},
    {"id": "vol_down",   "name": "音量 -",     "default_code": "cc:0x00ea",  "default_action": "none",          "desc": "音量减键：默认保持系统音量调节"},
    {"id": "side_red",   "name": "侧边红键",   "default_code": "kbd:0x40",   "default_action": "undo",                "default_double": "qq_screenshot",  "desc": "右侧上方红色键 (F7 已自动拦截防误触)：默认 单击=撤销重说 / 双击=QQ截图 (Ctrl+Alt+A)"},
    {"id": "side_white", "name": "侧边白键",   "default_code": "kbd:0x3f",   "default_action": "wetype_phrases",      "default_double": "win_clipboard",  "desc": "右侧下方白色键 (F6 已自动拦截防误触)：默认 单击=微信输入法常用词 (V3) / 双击=剪贴板 (Win+V)"},
]

# Legacy alias for compatibility
DANGBEI_KEYS = [
    {"code": b["default_code"], "name": b["name"], "id": b["id"], "default": b["default_action"]}
    for b in REMOTE_BUTTONS if not b.get("locked")
]

# High-level action catalog for dropdown & visual remote editor
ACTION_CATALOG: List[Dict] = [
    {"id": "none",             "label": "保持系统默认（不映射）",       "group": "基础"},
    {"id": "send",             "label": "发送消息 (Enter)",             "group": "AI 对话"},
    {"id": "scroll_up",        "label": "对话向上滚动 (滚轮上)",        "group": "AI 对话"},
    {"id": "scroll_down",      "label": "对话向下滚动 (滚轮下)",        "group": "AI 对话"},
    {"id": "pgup",             "label": "向上翻页 (PageUp)",            "group": "AI 对话"},
    {"id": "pgdn",             "label": "向下翻页 (PageDown)",          "group": "AI 对话"},
    {"id": "new_chat",         "label": "新建对话 (Ctrl+N)",            "group": "AI 对话"},
    {"id": "toggle_auto_send", "label": "⚡ 开关「松手自动发送」极速模式", "group": "AI 对话"},
    {"id": "clear_input",      "label": "🧹 一键清空输入框重说 (Ctrl+A+退格)", "group": "AI 对话"},
    {"id": "wetype_phrases",   "label": "💬 打开微信输入法常用词 (V3)",    "group": "AI 对话"},
    {"id": "wetype_clipboard", "label": "📋 打开微信输入法剪贴板 (V2)",    "group": "AI 对话"},
    {"id": "switch_ime",       "label": "🔄 一键切换语音输入法",          "group": "AI 对话"},
    {"id": "undo",             "label": "撤销重说 (Ctrl+Z)",            "group": "编辑"},
    {"id": "win_clipboard",    "label": "📋 打开系统剪贴板 (Win+V)",       "group": "编辑"},
    {"id": "copy",             "label": "复制 (Ctrl+C)",                "group": "编辑"},
    {"id": "paste",            "label": "粘贴 (Ctrl+V)",                "group": "编辑"},
    {"id": "esc",              "label": "返回 / 取消 (Esc)",            "group": "编辑"},
    {"id": "win_next",         "label": "🪟 切换到下一个软件窗口 (原生零延迟)", "group": "窗口与系统"},
    {"id": "win_prev",         "label": "🪟 切换到上一个软件窗口 (原生零延迟)", "group": "窗口与系统"},
    {"id": "win_task_view",    "label": "打开 Windows 任务视图 (Win+Tab)", "group": "窗口与系统"},
    {"id": "toggle_always_on_top", "label": "📌 当前窗口一键置顶 / 取消置顶", "group": "窗口与系统"},
    {"id": "blackout_toggle",  "label": "🖤 全屏纯黑模拟息屏 / 退出黑屏", "group": "窗口与系统"},
    {"id": "screen_toggle",    "label": "🌙 硬件显示器息屏 / 开屏切换",    "group": "窗口与系统"},
    {"id": "qq_screenshot",    "label": "📸 QQ 截图 (Ctrl+Alt+A)",        "group": "窗口与系统"},
    {"id": "screenshot",       "label": "📸 Windows 区域截图 (Win+Shift+S)", "group": "窗口与系统"},
    {"id": "show_desktop",     "label": "老板键 / 返回桌面 (Win+D)",    "group": "窗口与系统"},
    {"id": "system_mute",      "label": "🔇 系统全局静音 / 取消静音",     "group": "媒体"},
    {"id": "media_play_pause", "label": "⏯️ 播放 / 暂停媒体",             "group": "媒体"},
]

AI_CODING_PRESET_BINDINGS: Dict[str, str] = {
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
}

AI_CODING_PRESET_DOUBLE_BINDINGS: Dict[str, str] = {
    "side_red": "qq_screenshot",
    "side_white": "win_clipboard",
}

DEFAULT_BUTTON_CODES: Dict[str, str] = {b["id"]: b["default_code"] for b in REMOTE_BUTTONS}

_screen_is_off = False
_screen_lock = threading.Lock()
_last_screen_toggle = 0.0


def _mouse_wheel(delta: int):
    for _ in range(3):
        user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, delta, 0)
        time.sleep(0.015)


def _toggle_screen_power():
    global _screen_is_off, _last_screen_toggle
    with _screen_lock:
        now = time.time()
        if now - _last_screen_toggle < 0.8:
            return
        _last_screen_toggle = now
        if not _screen_is_off:
            _screen_is_off = True
            # Brief delay so key-up doesn't immediately wake monitor
            time.sleep(0.25)
            user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2)
        else:
            _screen_is_off = False
            user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, -1)
            user32.mouse_event(MOUSEEVENTF_MOVE, 1, 0, 0, 0)
            time.sleep(0.02)
            user32.mouse_event(MOUSEEVENTF_MOVE, -1, 0, 0, 0)


_win_cycle_lock = threading.Lock()
_win_cycle_list: List = []
_win_cycle_idx: int = 0
_win_cycle_ts: float = 0.0


def _list_real_windows() -> List:
    wins = []

    @WNDENUMPROC
    def _cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex & WS_EX_TOOLWINDOW:
            return True
        cloaked = wt.DWORD(0)
        dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title or title in ("Program Manager", "Windows Input Experience"):
            return True
        wins.append((hwnd, title))
        return True

    user32.EnumWindows(_cb, 0)
    return wins


def _switch_window_native(step: int) -> str:
    """Instant native Win32 window cycling (bypasses Windows 11 Alt+Tab / Win+Tab restrictions)."""
    global _win_cycle_list, _win_cycle_idx, _win_cycle_ts
    with _win_cycle_lock:
        now = time.time()
        if not _win_cycle_list or (now - _win_cycle_ts) > 4.0:
            _win_cycle_list = _list_real_windows()
            fg = user32.GetForegroundWindow()
            _win_cycle_idx = 0
            for i, (h, _) in enumerate(_win_cycle_list):
                if h == fg:
                    _win_cycle_idx = i
                    break
        if len(_win_cycle_list) < 2:
            return ""
        _win_cycle_idx = (_win_cycle_idx + step) % len(_win_cycle_list)
        _win_cycle_ts = now
        hwnd, title = _win_cycle_list[_win_cycle_idx]
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        # Brief Alt tap unlocks SetForegroundWindow on Windows 11
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(hwnd)
        return title[:28]


_blackout_lock = threading.Lock()
_blackout_hwnd: Optional[int] = None
_blackout_tid: Optional[int] = None
_blackout_wndproc_ref = None
_blackout_class_registered = False

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HICON),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


def _toggle_blackout_overlay() -> bool:
    """Toggle a borderless topmost pure-black window across all monitors (simulated screen-off)."""
    global _blackout_hwnd, _blackout_tid, _blackout_wndproc_ref, _blackout_class_registered
    with _blackout_lock:
        if _blackout_hwnd:
            hwnd = _blackout_hwnd
            tid = _blackout_tid
            _blackout_hwnd = None
            _blackout_tid = None
            try:
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                if tid:
                    user32.PostThreadMessageW(tid, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass
            return False

        def _blackout_thread():
            global _blackout_hwnd, _blackout_tid, _blackout_wndproc_ref, _blackout_class_registered
            _blackout_tid = kernel32.GetCurrentThreadId()
            hinst = kernel32.GetModuleHandleW(None)
            cls_name = "DangbeiBlackoutOverlay"

            @WNDPROC
            def _wndproc(hwnd, msg, wp, lp):
                if msg in (0x0002, 0x0010):  # WM_DESTROY / WM_CLOSE
                    user32.DestroyWindow(hwnd)
                    user32.PostQuitMessage(0)
                    return 0
                if msg == 0x0100 and wp == 0x1B:  # Esc exits blackout
                    user32.PostMessageW(hwnd, 0x0010, 0, 0)
                    return 0
                if msg == 0x0201:  # Left mouse click also exits blackout safely
                    user32.PostMessageW(hwnd, 0x0010, 0, 0)
                    return 0
                return user32.DefWindowProcW(hwnd, msg, wp, lp)

            _blackout_wndproc_ref = _wndproc
            if not _blackout_class_registered:
                wc = WNDCLASSW()
                wc.lpfnWndProc = _blackout_wndproc_ref
                wc.hInstance = hinst
                wc.hbrBackground = ctypes.windll.gdi32.GetStockObject(4)  # BLACK_BRUSH
                wc.lpszClassName = cls_name
                user32.RegisterClassW(ctypes.byref(wc))
                _blackout_class_registered = True

            vx = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
            vy = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
            vw = user32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
            vh = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
            if vw <= 0 or vh <= 0:
                vx, vy = 0, 0
                vw = user32.GetSystemMetrics(0)
                vh = user32.GetSystemMetrics(1)

            WS_POPUP = 0x80000000
            WS_VISIBLE = 0x10000000
            WS_EX_TOPMOST_TOOL = 0x00000008 | 0x00000080
            hwnd = user32.CreateWindowExW(
                WS_EX_TOPMOST_TOOL, cls_name, "", WS_POPUP | WS_VISIBLE,
                vx, vy, vw, vh, None, None, hinst, None,
            )
            _blackout_hwnd = hwnd
            if hwnd:
                user32.SetWindowPos(hwnd, HWND_TOPMOST, vx, vy, vw, vh, 0x0040)
                user32.SetForegroundWindow(hwnd)
                msg = wt.MSG()
                while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
            with _blackout_lock:
                if _blackout_hwnd == hwnd:
                    _blackout_hwnd = None
                    _blackout_tid = None

        threading.Thread(target=_blackout_thread, name="BlackoutOverlay", daemon=True).start()
        return True


def _toggle_always_on_top() -> bool:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    is_top = bool(ex_style & WS_EX_TOPMOST)
    target = HWND_NOTOPMOST if is_top else HWND_TOPMOST
    user32.SetWindowPos(hwnd, target, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)
    return not is_top


def execute_action(
    action_id: str,
    on_switch_ime: Optional[Callable[[], None]] = None,
    on_toggle_auto_send: Optional[Callable[[], None]] = None,
    on_notify: Optional[Callable[[str], None]] = None,
):
    if not action_id or action_id == "none" or action_id == "voice_ptt":
        return
    if action_id == "send":
        tap_hotkey("enter")
    elif action_id in ("win_next", "app_next", "smart_app_switch"):
        title = _switch_window_native(+1)
        if title and on_notify:
            on_notify(f"🪟 切换窗口：{title}")
    elif action_id in ("win_prev", "app_prev"):
        title = _switch_window_native(-1)
        if title and on_notify:
            on_notify(f"🪟 切换窗口：{title}")
    elif action_id == "scroll_up":
        _mouse_wheel(120)
    elif action_id == "scroll_down":
        _mouse_wheel(-120)
    elif action_id == "pgup":
        tap_hotkey("pgup")
    elif action_id == "pgdn":
        tap_hotkey("pgdn")
    elif action_id in ("task_view", "win_task_view"):
        tap_hotkey("lwin+tab")
    elif action_id == "blackout_toggle":
        _toggle_blackout_overlay()
    elif action_id == "screen_toggle":
        _toggle_screen_power()
    elif action_id == "switch_ime":
        if on_switch_ime:
            on_switch_ime()
    elif action_id == "toggle_auto_send":
        if on_toggle_auto_send:
            on_toggle_auto_send()
    elif action_id == "clear_input":
        tap_hotkey("lctrl+a")
        time.sleep(0.03)
        tap_hotkey("backspace")
    elif action_id == "qq_screenshot":
        tap_hotkey("lctrl+lalt+a")
    elif action_id == "wetype_phrases":
        # Give WeType's Flutter V-command popup ~150ms to open before pressing '3'
        tap_hotkey("v")
        time.sleep(0.15)
        tap_hotkey("3")
    elif action_id == "wetype_clipboard":
        tap_hotkey("v")
        time.sleep(0.15)
        tap_hotkey("2")
    elif action_id == "win_clipboard":
        tap_hotkey("lwin+v")
    elif action_id == "toggle_always_on_top":
        now_top = _toggle_always_on_top()
        if on_notify:
            on_notify("📌 已置顶当前窗口" if now_top else "📌 已取消窗口置顶")
    elif action_id == "system_mute":
        user32.keybd_event(0xAD, 0, 0, 0)
        time.sleep(0.02)
        user32.keybd_event(0xAD, 0, 2, 0)
    elif action_id == "esc":
        tap_hotkey("esc")
    elif action_id == "undo":
        tap_hotkey("lctrl+z")
    elif action_id == "new_chat":
        tap_hotkey("lctrl+n")
    elif action_id == "screenshot":
        tap_hotkey("lwin+lshift+s")
    elif action_id == "copy":
        tap_hotkey("lctrl+c")
    elif action_id == "paste":
        tap_hotkey("lctrl+v")
    elif action_id == "show_desktop":
        tap_hotkey("lwin+d")
    elif action_id == "media_play_pause":
        user32.keybd_event(0xB3, 0, 0, 0)
        time.sleep(0.02)
        user32.keybd_event(0xB3, 0, 2, 0)
    elif action_id.startswith("custom:"):
        tap_hotkey(action_id[7:].strip())
    else:
        tap_hotkey(action_id)


class F5SwallowHook:
    """Swallows F5 key events while enabled and fires instant on_f5_down / on_f5_up callbacks (<1ms)."""

    def __init__(
        self,
        on_f5_down: Optional[Callable[[], None]] = None,
        on_f5_up: Optional[Callable[[], None]] = None,
    ):
        self.enabled = True
        self.swallow_browser_keys = True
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
                if not (kb.flags & LLKHF_INJECTED):
                    if kb.vkCode == VK_F5:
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
                    elif self.swallow_browser_keys and kb.vkCode in (VK_BROWSER_HOME, VK_BROWSER_BACK, VK_F6, VK_F7):
                        return 1  # swallow Home/Back + F6/F7 (Dangbei side buttons) to prevent browser side-effects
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
