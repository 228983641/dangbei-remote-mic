"""
Main bridge orchestrator connecting:
  BthEtwSniffer -> StreamingHbgDecoder -> VirtualMicSink + HotkeyController + F5SwallowHook + TestRecorder
"""

from collections import deque
import threading
import time
import wave
from typing import Dict, Optional

from src.audio_sink import VirtualMicSink, list_output_devices
from src.config import APP_VERSION, PROJECT_ROOT, load_config, save_config
from src.etw_hci import BthEtwSniffer
from src.hbg_decoder import StreamingHbgDecoder
from src.ime_profiles import IME_PRESETS, HotkeyController
from src.key_mapper import (
    ACTION_CATALOG,
    AI_CODING_PRESET_BINDINGS,
    AI_CODING_PRESET_DOUBLE_BINDINGS,
    DEFAULT_BUTTON_CODES,
    REMOTE_BUTTONS,
    F5SwallowHook,
    execute_action,
)
from src.setup_helper import run_diagnostics, set_browser_home_disabled

TEST_WAV_PATH = PROJECT_ROOT / "last_test.wav"
BUTTON_NAME_MAP = {b["id"]: b["name"] for b in REMOTE_BUTTONS}
IME_CYCLE_ORDER = ["wetype", "doubao", "win_dictation"]


class DangbeiMicBridge:
    def __init__(self):
        self.config = load_config()
        self.decoder = StreamingHbgDecoder(gain_db=float(self.config.get("gain_db", 8.0)))
        self.sink = VirtualMicSink(device_name=self.config.get("output_device", ""))
        self.hotkeys = HotkeyController()
        self.f5_hook = F5SwallowHook(
            on_f5_down=self._on_f5_down,
            on_f5_up=self._on_f5_up,
        )
        self.f5_hook.enabled = bool(self.config.get("swallow_f5", True))
        self._apply_ime_config()

        self.sniffer: Optional[BthEtwSniffer] = None
        self._lock = threading.Lock()
        self._voice_lock = threading.Lock()
        self._running = False
        self._voice_active = False
        self._f5_held = False
        self._f5_released_t = 0.0
        self._last_voice_t = 0.0
        self._level = 0.0
        self._error = ""
        self._truncated_warning = False
        self._event_log = deque(maxlen=60)
        self._session_frames = 0

        # Last received key info for UI feedback + interactive key learning
        self._last_key_code = ""
        self._last_key_id = ""
        self._last_key_name = ""
        self._last_key_at = 0.0
        self._learning_button_id: Optional[str] = None
        self._toast_message = ""
        self._toast_at = 0.0
        # Smart Task View state machine (so Home / Left / Right open Task View and D-pad navigates smoothly)
        self._task_view_open = False
        self._task_view_ts = 0.0
        # Double-click & long-press gesture timers per button_id
        self._click_timers: Dict[str, threading.Timer] = {}
        self._long_timers: Dict[str, threading.Timer] = {}
        self._held_by_chan: Dict[str, str] = {}
        self._long_fired = set()
        self._click_lock = threading.Lock()

        # Test recording state
        self._test_mode = False
        self._test_pcm = bytearray()
        self._has_test_wav = TEST_WAV_PATH.exists()

        self._watchdog_stop = threading.Event()
        self._watchdog_thread: Optional[threading.Thread] = None

    def _log_event(self, kind: str, detail: str = ""):
        self._event_log.append({
            "t": round(time.time(), 3),
            "kind": kind,
            "detail": detail,
        })

    def _apply_ime_config(self):
        preset_id = self.config.get("ime_preset", "wetype")
        if preset_id == "custom":
            hk = self.config.get("custom_hotkey", "ralt")
            mode = self.config.get("custom_mode", "hold")
        else:
            p = IME_PRESETS.get(preset_id, IME_PRESETS["wetype"])
            hk = p["hotkey"]
            mode = p["mode"]
            override = self.config.get("ime_mode_override", "auto")
            if override in ("hold", "toggle") and mode != "none":
                mode = override
        self.hotkeys.configure(hk, mode)

    def update_config(self, patch: Dict) -> Dict:
        with self._lock:
            self.config.update(patch)
            save_config(self.config)
            self.decoder.set_gain_db(float(self.config.get("gain_db", 8.0)))
            self.f5_hook.enabled = bool(self.config.get("swallow_f5", True))
            self.f5_hook.swallow_browser_keys = bool(self.config.get("ai_key_mapping_enabled", True))
            if self.f5_hook.swallow_browser_keys:
                set_browser_home_disabled(True)
            self._apply_ime_config()
            if "output_device" in patch:
                self.sink.device_name = self.config.get("output_device", "")
                if self._running:
                    self.sink.start()
            return dict(self.config)

    def get_output_devices(self, refresh: bool = False):
        if not refresh:
            return list_output_devices(refresh=False)
        with self._lock:
            was_running = self._running
            if was_running:
                self.sink.stop()
            devs = list_output_devices(refresh=True)
            if was_running:
                self.sink.start()
            return devs

    def apply_ai_key_preset(self) -> Dict:
        return self.update_config({
            "ai_key_mapping_enabled": True,
            "auto_send_after_voice": False,
            "button_actions": dict(AI_CODING_PRESET_BINDINGS),
            "button_double_actions": dict(AI_CODING_PRESET_DOUBLE_BINDINGS),
            "button_long_actions": {
                "side_red": "clear_input",
                "side_white": "toggle_always_on_top",
            },
        })

    def start_learn_button(self, button_id: Optional[str]) -> Dict:
        self._learning_button_id = button_id or None
        return {"ok": True, "learning_button_id": self._learning_button_id}

    def _emit_toast(self, msg: str):
        self._toast_message = msg
        self._toast_at = time.time()

    def _toggle_auto_send(self):
        new_val = not bool(self.config.get("auto_send_after_voice", False))
        self.update_config({"auto_send_after_voice": new_val})
        self._emit_toast("⚡ 已开启「松手自动发送」极速对话模式" if new_val else "已关闭「松手自动发送」")
        self._log_event("toggle_auto_send", str(new_val))

    def _cycle_ime_preset(self):
        cur = self.config.get("ime_preset", "wetype")
        try:
            idx = IME_CYCLE_ORDER.index(cur)
            nxt = IME_CYCLE_ORDER[(idx + 1) % len(IME_CYCLE_ORDER)]
        except ValueError:
            nxt = IME_CYCLE_ORDER[0]
        self.update_config({"ime_preset": nxt})
        name = IME_PRESETS.get(nxt, {}).get("name", nxt)
        self._emit_toast(f"🔄 已切换语音输入法：{name}")
        self._log_event("switch_ime", name)

    def start(self) -> Dict:
        with self._lock:
            if self._running:
                return {"ok": True, "message": "already_running"}
            self._error = ""
            self._truncated_warning = False
            self.decoder.reset()
            self.sink.device_name = self.config.get("output_device", "")
            sink_ok = self.sink.start()

            self.sniffer = BthEtwSniffer(
                on_voice_frame=self._on_voice_frame,
                on_key_report=self._on_key_report,
                on_consumer_report=self._on_consumer_report,
                on_raw_notify=self._on_raw_notify,
                on_truncated=self._on_truncated,
            )
            try:
                self.sniffer.start()
            except Exception as e:
                self.sink.stop()
                self._error = str(e)
                return {"ok": False, "error": str(e)}

            self.f5_hook.enabled = bool(self.config.get("swallow_f5", True))
            self.f5_hook.swallow_browser_keys = bool(self.config.get("ai_key_mapping_enabled", True))
            if self.f5_hook.swallow_browser_keys:
                set_browser_home_disabled(True)
            self.f5_hook.start()

            self._running = True
            self._watchdog_stop.clear()
            self._watchdog_thread = threading.Thread(target=self._watchdog_loop, daemon=True)
            self._watchdog_thread.start()
            return {"ok": True, "sink_ready": sink_ok}

    def stop(self):
        with self._lock:
            self._watchdog_stop.set()
            if self._voice_active:
                self._end_voice_session()
            self.f5_hook.stop()
            if self.sniffer:
                self.sniffer.stop()
                self.sniffer = None
            self.sink.stop()
            self._running = False
            self._level = 0.0

    def start_mic_test(self) -> Dict:
        if not self._running:
            res = self.start()
            if not res.get("ok"):
                return res
        with self._lock:
            self._test_pcm = bytearray()
            self._test_mode = True
        return {"ok": True}

    def _on_truncated(self):
        self._truncated_warning = True

    def _dispatch_tap_or_double(self, btn_id: str, action_id: str):
        double_action = self.config.get("button_double_actions", {}).get(btn_id, "none")
        if double_action and double_action != "none":
            with self._click_lock:
                existing = self._click_timers.pop(btn_id, None)
                if existing is not None:
                    existing.cancel()
                    threading.Thread(
                        target=execute_action,
                        args=(double_action, self._cycle_ime_preset, self._toggle_auto_send, self._emit_toast),
                        daemon=True,
                    ).start()
                else:
                    def _fire_single(aid=action_id, bid=btn_id):
                        with self._click_lock:
                            self._click_timers.pop(bid, None)
                        if aid and aid != "none":
                            execute_action(aid, self._cycle_ime_preset, self._toggle_auto_send, self._emit_toast)
                    t = threading.Timer(0.26, _fire_single)
                    t.daemon = True
                    self._click_timers[btn_id] = t
                    t.start()
            return

        if action_id and action_id != "none":
            threading.Thread(
                target=execute_action,
                args=(action_id, self._cycle_ime_preset, self._toggle_auto_send, self._emit_toast),
                daemon=True,
            ).start()

    def _handle_remote_release(self, chan: str):
        with self._click_lock:
            btn_id = self._held_by_chan.pop(chan, "")
            if not btn_id:
                return
            lt = self._long_timers.pop(btn_id, None)
            if lt is not None:
                lt.cancel()
            if btn_id in self._long_fired:
                self._long_fired.discard(btn_id)
                return
        # Short press released before long-press threshold -> trigger single/double click
        action_id = self.config.get("button_actions", {}).get(btn_id, "none")
        self._dispatch_tap_or_double(btn_id, action_id)

    def _handle_remote_code(self, code_str: str):
        now = time.time()
        # Learning mode: bind the pressed remote code to the selected button
        if self._learning_button_id and code_str != "kbd:0x3e":
            btn_id = self._learning_button_id
            self._learning_button_id = None
            codes = dict(DEFAULT_BUTTON_CODES)
            codes.update(self.config.get("button_codes", {}))
            codes[btn_id] = code_str
            self.update_config({"button_codes": codes})
            btn_name = BUTTON_NAME_MAP.get(btn_id, btn_id)
            self._last_key_code = code_str
            self._last_key_id = btn_id
            self._last_key_name = f"{btn_name} (已绑定 {code_str})"
            self._last_key_at = now
            self._toast_message = f"已成功学习「{btn_name}」的键码：{code_str}"
            self._toast_at = now
            return

        # Reverse lookup button_id from button_codes
        codes = dict(DEFAULT_BUTTON_CODES)
        codes.update(self.config.get("button_codes", {}))
        btn_id = ""
        for bid, bcode in codes.items():
            if bcode.lower() == code_str.lower():
                btn_id = bid
                break

        self._last_key_code = code_str
        self._last_key_id = btn_id
        self._last_key_name = BUTTON_NAME_MAP.get(btn_id, f"按键 {code_str}")
        self._last_key_at = now

        if self.config.get("ai_key_mapping_enabled") and btn_id and btn_id != "voice":
            action_id = self.config.get("button_actions", {}).get(btn_id, "none")
            long_action = self.config.get("button_long_actions", {}).get(btn_id, "none")
            chan = code_str.split(":")[0] if ":" in code_str else "raw"

            if long_action and long_action != "none" and chan in ("kbd", "cc"):
                with self._click_lock:
                    old_lt = self._long_timers.pop(btn_id, None)
                    if old_lt is not None:
                        old_lt.cancel()
                    self._long_fired.discard(btn_id)
                    self._held_by_chan[chan] = btn_id

                    def _fire_long(laid=long_action, bid=btn_id):
                        with self._click_lock:
                            self._long_timers.pop(bid, None)
                            self._long_fired.add(bid)
                        execute_action(laid, self._cycle_ime_preset, self._toggle_auto_send, self._emit_toast)

                    lt = threading.Timer(0.55, _fire_long)
                    lt.daemon = True
                    self._long_timers[btn_id] = lt
                    lt.start()
                return

            self._dispatch_tap_or_double(btn_id, action_id)

    def _on_key_report(self, report8: bytes):
        if len(report8) < 3:
            return
        code = report8[2]
        if code == 0x00:
            self._handle_remote_release("kbd")
            return
        self._handle_remote_code(f"kbd:0x{code:02x}")

    def _on_consumer_report(self, report6: bytes):
        if len(report6) < 2:
            return
        usage = int.from_bytes(report6[0:2], "little")
        if usage == 0:
            self._handle_remote_release("cc")
            return
        self._handle_remote_code(f"cc:0x{usage:04x}")

    def _on_raw_notify(self, handle: int, payload: bytes):
        self._handle_remote_code(f"h{handle:04x}:{payload[:4].hex()}")

    def _on_f5_down(self):
        with self._voice_lock:
            self._f5_held = True
            self._last_key_code = "0x3e"
            self._last_key_name = "语音键 (F5)"
            self._last_key_at = time.time()
            self._log_event("f5_down", f"active={self._voice_active}")
            if not self._voice_active:
                self._voice_active = True
                self._session_frames = 0
                self._last_voice_t = time.time()
                self.decoder.reset()
                if not self._test_mode:
                    self._log_event("hotkey_start", f"{self.hotkeys.hotkey} ({self.hotkeys.mode})")
                    self.hotkeys.on_voice_start()

    def _on_f5_up(self):
        with self._voice_lock:
            self._f5_held = False
            self._f5_released_t = time.time()
            self._log_event("f5_up", f"frames={self._session_frames}")

    def _on_voice_frame(self, frame60: bytes):
        now = time.time()
        with self._voice_lock:
            self._last_voice_t = now
            self._session_frames += 1
            if self._session_frames == 1:
                self._log_event("voice_first_frame", f"f5_held={self._f5_held}")
            if not self._voice_active:
                self._voice_active = True
                self.decoder.reset()
                if not self._test_mode:
                    self._log_event("hotkey_start_etw", f"{self.hotkeys.hotkey} ({self.hotkeys.mode})")
                    self.hotkeys.on_voice_start()

        pcm, rms = self.decoder.decode_frame60(frame60)
        self._level = min(1.0, rms * 4.5)
        if self._test_mode:
            self._test_pcm.extend(pcm.tobytes())
        else:
            self.sink.push_pcm_16k(pcm)

    def _end_voice_session(self):
        with self._voice_lock:
            if not self._voice_active:
                return
            self._voice_active = False
            self._f5_held = False
            self._level = 0.0
            self._log_event("voice_end", f"frames={self._session_frames}")
            if self._test_mode:
                self._test_mode = False
                if len(self._test_pcm) > 3200:
                    with wave.open(str(TEST_WAV_PATH), "wb") as wf:
                        wf.setnchannels(1)
                        wf.setsampwidth(2)
                        wf.setframerate(16000)
                        wf.writeframes(bytes(self._test_pcm))
                    self._has_test_wav = True
            else:
                self._log_event("hotkey_stop", f"{self.hotkeys.hotkey} ({self.hotkeys.mode})")
                self.hotkeys.on_voice_stop()
                if self.config.get("auto_send_after_voice", False) and self._session_frames >= 15:
                    # Wait briefly for IME to commit recognized text, then press Enter automatically
                    def _delayed_send():
                        time.sleep(0.65)
                        execute_action("send")
                    threading.Thread(target=_delayed_send, daemon=True).start()

    def _watchdog_loop(self):
        while not self._watchdog_stop.is_set():
            if self._voice_active and not self._f5_held:
                # With 40ms active ETW flushing, tail audio arrives quickly after F5 release
                tail_s = max(0.18, float(self.config.get("voice_stop_timeout_ms", 300)) / 1000.0)
                now = time.time()
                since_release = (now - self._f5_released_t) if self._f5_released_t > 0 else 999.0
                since_audio = now - self._last_voice_t
                if since_release >= tail_s and since_audio >= 0.18:
                    self._end_voice_session()
            time.sleep(0.025)

    def get_status(self, force_diag: bool = False) -> Dict:
        diag = run_diagnostics(force=force_diag)
        stats = self.sniffer.stats if self.sniffer else {"voice_frames": 0, "truncated_frames": 0, "key_reports": 0}
        return {
            "app_version": APP_VERSION,
            "running": self._running,
            "voice_active": self._voice_active,
            "test_mode": self._test_mode,
            "has_test_wav": self._has_test_wav,
            "level": round(self._level, 3),
            "error": self._error,
            "truncated_warning": self._truncated_warning,
            "active_sink": self.sink.active_device_info,
            "last_key": {
                "code": self._last_key_code,
                "id": self._last_key_id,
                "name": self._last_key_name,
                "at": self._last_key_at,
            },
            "learning_button_id": self._learning_button_id,
            "toast": {"message": self._toast_message, "at": self._toast_at},
            "stats": stats,
            "diagnostics": diag,
            "config": self.config,
            "active_hotkey": {"hotkey": self.hotkeys.hotkey, "mode": self.hotkeys.mode},
            "recent_events": list(self._event_log)[-20:],
            "ime_presets": list(IME_PRESETS.values()),
            "remote_buttons": REMOTE_BUTTONS,
            "action_catalog": ACTION_CATALOG,
        }
