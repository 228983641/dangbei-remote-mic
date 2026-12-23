"""
Built-in GitHub Releases auto-updater for Dangbei Remote Mic.
Checks https://api.github.com/repos/228983641/dangbei-remote-mic/releases/latest,
downloads the new single-file DangbeiRemoteMic.exe with live progress,
and hot-replaces the running executable cleanly.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

GITHUB_REPO = "228983641/dangbei-remote-mic"
LATEST_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
CREATE_NO_WINDOW = 0x08000000

_state_lock = threading.Lock()
_update_state: Dict = {
    "status": "idle",  # idle | checking | downloading | applying | error
    "percent": 0,
    "message": "",
    "latest_version": "",
    "download_url": "",
    "release_url": "",
    "notes": "",
    "has_update": False,
}


def _parse_ver(v: str) -> Tuple[int, ...]:
    s = (v or "").strip().lstrip("vV")
    parts = []
    for tok in s.split("."):
        num = "".join(ch for ch in tok if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts) if parts else (0,)


def get_update_progress() -> Dict:
    with _state_lock:
        return dict(_update_state)


def check_for_updates(current_version: str) -> Dict:
    with _state_lock:
        _update_state["status"] = "checking"
        _update_state["message"] = "正在连接 GitHub 检查最新版本..."

    try:
        req = urllib.request.Request(
            LATEST_API_URL,
            headers={
                "User-Agent": f"DangbeiRemoteMic/{current_version}",
                "Accept": "application/vnd.github+json",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        tag = str(data.get("tag_name", "")).lstrip("vV")
        rel_url = str(data.get("html_url", f"https://github.com/{GITHUB_REPO}/releases"))
        notes = str(data.get("body", "") or "").strip()
        dl_url = ""
        size_bytes = 0
        for asset in data.get("assets", []):
            name = str(asset.get("name", ""))
            if name.lower().endswith(".exe"):
                dl_url = str(asset.get("browser_download_url", ""))
                size_bytes = int(asset.get("size", 0) or 0)
                break

        has_upd = _parse_ver(tag) > _parse_ver(current_version)
        res = {
            "ok": True,
            "current_version": current_version,
            "latest_version": tag,
            "has_update": has_upd,
            "download_url": dl_url,
            "size_mb": round(size_bytes / (1024 * 1024), 2) if size_bytes else 0,
            "release_url": rel_url,
            "notes": notes,
        }
        with _state_lock:
            _update_state.update({
                "status": "idle",
                "latest_version": tag,
                "has_update": has_upd,
                "download_url": dl_url,
                "release_url": rel_url,
                "notes": notes,
                "message": f"发现新版本 v{tag}" if has_upd else f"当前已是最新版本 (v{current_version})",
            })
        return res
    except Exception as e:
        with _state_lock:
            _update_state["status"] = "error"
            _update_state["message"] = f"检查更新失败：{e}"
        return {"ok": False, "error": str(e), "current_version": current_version}


def start_download_and_apply(
    download_url: str,
    on_before_exit: Optional[Callable[[], None]] = None,
) -> Dict:
    if not download_url:
        return {"ok": False, "error": "缺少下载地址，请先点击检查更新"}
    if not getattr(sys, "frozen", False):
        return {"ok": False, "error": "源码运行模式下请直接 git pull 更新"}

    with _state_lock:
        if _update_state["status"] in ("downloading", "applying"):
            return {"ok": True, "message": "already_updating"}
        _update_state.update({"status": "downloading", "percent": 0, "message": "正在下载新版安装包..."})

    def _worker():
        try:
            cur_exe = Path(sys.executable).resolve()
            new_exe = cur_exe.with_name("DangbeiRemoteMic.new.exe")
            req = urllib.request.Request(download_url, headers={"User-Agent": "DangbeiRemoteMic-Updater"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                total = int(resp.headers.get("Content-Length", "0") or "0")
                downloaded = 0
                with open(new_exe, "wb") as f:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = min(99, int(downloaded * 100 / total))
                            with _state_lock:
                                _update_state["percent"] = pct
                                _update_state["message"] = f"正在下载新版... {pct}% ({downloaded // (1024*1024)}/{total // (1024*1024)} MB)"

            with _state_lock:
                _update_state.update({"status": "applying", "percent": 100, "message": "下载完成，正在自动替换并重启..."})

            bat_path = Path(tempfile.gettempdir()) / "dangbei_apply_update.bat"
            bat_content = (
                "@echo off\r\n"
                "timeout /t 2 /nobreak >nul\r\n"
                f"taskkill /F /IM \"{cur_exe.name}\" >nul 2>&1\r\n"
                "timeout /t 1 /nobreak >nul\r\n"
                f"move /Y \"{new_exe}\" \"{cur_exe}\" >nul\r\n"
                f"start \"\" \"{cur_exe}\"\r\n"
                "del \"%~f0\" >nul 2>&1\r\n"
            )
            bat_path.write_text(bat_content, encoding="gbk", errors="ignore")

            subprocess.Popen(
                ["cmd.exe", "/c", str(bat_path)],
                creationflags=CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
                close_fds=True,
            )
            if on_before_exit:
                try:
                    on_before_exit()
                except Exception:
                    pass
            os._exit(0)
        except Exception as e:
            with _state_lock:
                _update_state["status"] = "error"
                _update_state["message"] = f"下载更新失败：{e}"

    threading.Thread(target=_worker, name="AutoUpdater", daemon=True).start()
    return {"ok": True}
