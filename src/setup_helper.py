"""
Environment & prerequisite diagnostics for Dangbei Remote Mic on Windows:
1. Administrator privilege check (required for real-time BthPort ETW)
2. EtwLogSensitiveData registry check + one-click enable/restore
3. VB-Cable virtual audio device check
4. Dangbei BLE remote paired/connected check
"""

import ctypes
import subprocess
import winreg
from typing import Dict

from src.audio_sink import find_vbcable_device

BTHPORT_REG_PATH = r"SYSTEM\CurrentControlSet\Services\BthPort\Parameters"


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
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, BTHPORT_REG_PATH, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, "EtwLogSensitiveData", 0, winreg.REG_DWORD, 1)
            else:
                try:
                    winreg.DeleteValue(k, "EtwLogSensitiveData")
                except FileNotFoundError:
                    pass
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
        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=5)
        out = r.stdout.strip()
        if out:
            import json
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


def run_diagnostics() -> Dict:
    vbc = find_vbcable_device()
    remote = check_dangbei_paired()
    return {
        "is_admin": is_admin(),
        "etw_full_enabled": get_etw_sensitive_flag(),
        "vbcable_ready": vbc is not None,
        "vbcable_name": vbc["name"] if vbc else "",
        "remote": remote,
    }
