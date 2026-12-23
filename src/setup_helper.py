"""
Environment & prerequisite diagnostics + Windows system helpers for Dangbei Remote Mic:
1. Administrator privilege check
2. EtwLogSensitiveData registry check + one-click enable/restore
3. VB-Cable virtual audio device check
4. Dangbei BLE remote paired/connected check (cached, zero flashing console windows)
5. Run-at-login via elevated Windows Scheduled Task (zero UAC popup on boot)
6. Quick launchers for Windows Bluetooth Settings & Sound Settings
"""

import ctypes
import json
import os
import subprocess
import sys
import time
import winreg
from typing import Dict, Optional

from src.audio_sink import find_vbcable_device

BTHPORT_REG_PATH = r"SYSTEM\CurrentControlSet\Services\BthPort\Parameters"
STARTUP_TASK_NAME = "DangbeiRemoteMicAutoStart"
CREATE_NO_WINDOW = 0x08000000

_diag_cache: Optional[Dict] = None
_diag_cache_ts: float = 0.0
_DIAG_TTL_SEC = 15.0


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def get_etw_sensitive_flag() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, BTHPORT_REG_PATH, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, "EtwLogSensitiveData")
            return int(val) == 1
    except Exception:
        return False


def set_etw_sensitive_flag(enabled: bool) -> bool:
    global _diag_cache_ts
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, BTHPORT_REG_PATH, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, "EtwLogSensitiveData", 0, winreg.REG_DWORD, 1)
            else:
                try:
                    winreg.DeleteValue(k, "EtwLogSensitiveData")
                except FileNotFoundError:
                    pass
        _diag_cache_ts = 0.0
        return True
    except Exception:
        return False


def get_startup_enabled() -> bool:
    try:
        r = subprocess.run(
            ["schtasks", "/Query", "/TN", STARTUP_TASK_NAME],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="ignore",
            timeout=4,
            creationflags=CREATE_NO_WINDOW,
        )
        return r.returncode == 0
    except Exception:
        return False


def set_startup_enabled(enabled: bool) -> bool:
    global _diag_cache_ts
    try:
        if enabled:
            if getattr(sys, "frozen", False):
                tr = f'"{sys.executable}" --minimized'
            else:
                tr = f'"{sys.executable}" "{os.path.abspath("main.py")}" --minimized'
            r = subprocess.run(
                [
                    "schtasks", "/Create", "/F",
                    "/TN", STARTUP_TASK_NAME,
                    "/SC", "ONLOGON",
                    "/RL", "HIGHEST",
                    "/TR", tr,
                ],
                capture_output=True,
                text=True,
                timeout=6,
                creationflags=CREATE_NO_WINDOW,
            )
            ok = r.returncode == 0
        else:
            r = subprocess.run(
                ["schtasks", "/Delete", "/F", "/TN", STARTUP_TASK_NAME],
                capture_output=True,
                text=True,
                timeout=6,
                creationflags=CREATE_NO_WINDOW,
            )
            ok = (r.returncode == 0) or ("not find" in (r.stderr or "").lower())
        _diag_cache_ts = 0.0
        return ok
    except Exception:
        return False


def get_desktop_dir() -> str:
    """Resolve the user's real Windows Desktop folder (handles F:\\Desktop, OneDrive Desktop, etc.)."""
    try:
        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY = 0x0010
        if ctypes.windll.shell32.SHGetFolderPathW(0, 0x0010, 0, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def get_desktop_shortcut_path() -> str:
    return os.path.join(get_desktop_dir(), "当贝无线麦.lnk")


def has_desktop_shortcut() -> bool:
    return os.path.exists(get_desktop_shortcut_path())


def create_desktop_shortcut() -> bool:
    global _diag_cache_ts
    try:
        lnk_path = get_desktop_shortcut_path()
        if getattr(sys, "frozen", False):
            target = sys.executable
            args = ""
            workdir = os.path.dirname(sys.executable)
            icon = f"{sys.executable},0"
        else:
            target = sys.executable
            args = f'"{os.path.abspath("main.py")}"'
            workdir = os.path.abspath(".")
            ico_file = os.path.abspath(os.path.join("assets", "app.ico"))
            icon = ico_file if os.path.exists(ico_file) else f"{sys.executable},0"

        ps = (
            f"$ws = New-Object -ComObject WScript.Shell; "
            f"$sc = $ws.CreateShortcut('{lnk_path}'); "
            f"$sc.TargetPath = '{target}'; "
            f"$sc.Arguments = '{args}'; "
            f"$sc.WorkingDirectory = '{workdir}'; "
            f"$sc.IconLocation = '{icon}'; "
            f"$sc.Description = '当贝无线麦 - Dangbei Remote Mic'; "
            f"$sc.Save()"
        )
        r = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=CREATE_NO_WINDOW,
        )
        _diag_cache_ts = 0.0
        return r.returncode == 0 and os.path.exists(lnk_path)
    except Exception:
        return False


def set_browser_home_disabled(disabled: bool = True) -> bool:
    """Suppress Windows Explorer AppKey\\7 (AC Home) so Dangbei Home key never opens random browser tabs."""
    key_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\AppKey\7"
    try:
        if disabled:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as k:
                winreg.SetValueEx(k, "ShellExecute", 0, winreg.REG_SZ, "")
        else:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
            except FileNotFoundError:
                pass
        return True
    except Exception:
        return False


def open_bluetooth_settings():
    os.startfile("ms-settings:bluetooth")


def open_sound_settings():
    os.startfile("ms-settings:sound")


def check_dangbei_paired() -> Dict:
    try:
        cmd = (
            "Get-PnpDevice -Class Bluetooth | "
            "Where-Object { $_.FriendlyName -match 'Dangbei' -or $_.InstanceId -match '1D5A|C081' } | "
            "Select-Object -First 1 Status, Present, FriendlyName | ConvertTo-Json"
        )
        r = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
        out = r.stdout.strip()
        if out:
            info = json.loads(out)
            return {
                "found": True,
                "name": info.get("FriendlyName", "Dangbei"),
                "connected": bool(info.get("Present")),
                "status": info.get("Status", "OK"),
            }
    except Exception:
        pass
    return {"found": False, "name": "", "connected": False, "status": "NotFound"}


def run_diagnostics(force: bool = False) -> Dict:
    global _diag_cache, _diag_cache_ts
    now = time.time()
    if not force and _diag_cache is not None and (now - _diag_cache_ts) < _DIAG_TTL_SEC:
        return _diag_cache
    vbc = find_vbcable_device()
    remote = check_dangbei_paired()
    _diag_cache = {
        "is_admin": is_admin(),
        "etw_full_enabled": get_etw_sensitive_flag(),
        "vbcable_ready": vbc is not None,
        "vbcable_name": vbc["name"] if vbc else "",
        "remote": remote,
        "startup_enabled": get_startup_enabled(),
        "desktop_shortcut_exists": has_desktop_shortcut(),
    }
    _diag_cache_ts = now
    return _diag_cache
