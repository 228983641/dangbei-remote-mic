"""
Environment & prerequisite diagnostics for Dangbei Remote Mic on Windows:
1. Administrator privilege check (required for real-time BthPort ETW)
2. EtwLogSensitiveData registry check + one-click enable/restore
3. VB-Cable virtual audio device check
4. Dangbei BLE remote paired/connected check (silently cached, zero flashing console windows)
"""

import ctypes
import json
import subprocess
import time
import winreg
from typing import Dict, Optional

from src.audio_sink import find_vbcable_device

BTHPORT_REG_PATH = r"SYSTEM\CurrentControlSet\Services\BthPort\Parameters"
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
    }
    _diag_cache_ts = now
    return _diag_cache
