"""
Main bridge orchestrator connecting:
  BthEtwSniffer -> StreamingHbgDecoder -> VirtualMicSink + HotkeyController + TestRecorder
"""

import threading
import time
import wave
from pathlib import Path
from typing import Dict, Optional

import numpy as np

from src.audio_sink import VirtualMicSink
from src.config import PROJECT_ROOT, load_config, save_config
from src.etw_hci import BthEtwSniffer
from src.hbg_decoder import StreamingHbgDecoder
from src.ime_profiles import IME_PRESETS, HotkeyController, tap_hotkey
from src.setup_helper import run_diagnostics

TEST_WAV_PATH = PROJECT_ROOT / "last_test.wav"


class DangbeiMicBridge:
    def __init__(self):
        self.config = load_config()
        self.decoder = StreamingHbgDecoder(gain_db=float(self.config.get("gain_db", 8.0)))
        self.sink = VirtualMicSink(device_name=self.config.get("output_device", ""))
        self.hotkeys = HotkeyController()
        self._apply_ime_config()

        self.sniffer: Optional[BthEtwSniffer] = None
        self._lock = threading.Lock()
        self._running = False
        self._voice_active = False
        self._last_voice_t = 0.0
        self._level = 0.0
        self._error = ""
        self._truncated_warning = False

        # Test recording state
        self._test_mode = False
        self._test_pcm = bytearray()
        self._has_test_wav = TEST_WAV_PATH.exists()

        self._watchdog_stop = threading.Event()
        self._watchdog_thread: Optional[threading.Thread] = None

    def _apply_ime_config(self):
        preset_id = self.config.get("ime_preset", "wetype")
        if preset_id == "custom":
            hk = self.config.get("custom_hotkey", "ralt")
            mode = self.config.get("custom_mode", "hold")
        else:
            p = IME_PRESETS.get(preset_id, IME_PRESETS["wetype"])
            hk = p["hotkey"]
            mode = p["mode"]
        self.hotkeys.configure(hk, mode)

    def update_config(self, patch: Dict) -> Dict:
        with self._lock:
            self.config.update(patch)
            save_config(self.config)
            self.decoder.set_gain_db(float(self.config.get("gain_db", 8.0)))
            self._apply_ime_config()
            if "output_device" in patch:
                self.sink.device_name = self.config.get("output_device", "")
                if self._running:
                    self.sink.start()
            return dict(self.config)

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
                on_truncated=self._on_truncated,
            )
            try:
                self.sniffer.start()
            except Exception as e:
                self.sink.stop()
                self._error = str(e)
                return {"ok": False, "error": str(e)}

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

    def _on_key_report(self, report8: bytes):
        # report8[2] is the HID keyboard usage code (0x3E = F5 voice key)
        if len(report8) < 3:
            return
        code = report8[2]
        if code == 0x00 and self._voice_active:
            # Key released: short grace period handled by watchdog
            return
        if self.config.get("ai_key_mapping_enabled") and code not in (0x00, 0x3E):
            key_hex = f"0x{code:02x}"
            mapped = self.config.get("key_bindings", {}).get(key_hex)
            if mapped:
                threading.Thread(target=tap_hotkey, args=(mapped,), daemon=True).start()

    def _on_voice_frame(self, frame60: bytes):
        now = time.time()
        self._last_voice_t = now
        if not self._voice_active:
            self._voice_active = True
            self.decoder.reset()
            if not self._test_mode:
                self.hotkeys.on_voice_start()

        pcm, rms = self.decoder.decode_frame60(frame60)
        self._level = min(1.0, rms * 4.5)
        if self._test_mode:
            self._test_pcm.extend(pcm.tobytes())
        else:
            self.sink.push_pcm_16k(pcm)

    def _end_voice_session(self):
        self._voice_active = False
        self._level = 0.0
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
            self.hotkeys.on_voice_stop()

    def _watchdog_loop(self):
        while not self._watchdog_stop.is_set():
            if self._voice_active:
                timeout_s = float(self.config.get("voice_stop_timeout_ms", 280)) / 1000.0
                if (time.time() - self._last_voice_t) > timeout_s:
                    self._end_voice_session()
            time.sleep(0.03)

    def get_status(self) -> Dict:
        diag = run_diagnostics()
        stats = self.sniffer.stats if self.sniffer else {"voice_frames": 0, "truncated_frames": 0, "key_reports": 0}
        return {
            "running": self._running,
            "voice_active": self._voice_active,
            "test_mode": self._test_mode,
            "has_test_wav": self._has_test_wav,
            "level": round(self._level, 3),
            "error": self._error,
            "truncated_warning": self._truncated_warning,
            "active_sink": self.sink.active_device_info,
            "stats": stats,
            "diagnostics": diag,
            "config": self.config,
            "ime_presets": list(IME_PRESETS.values()),
        }
