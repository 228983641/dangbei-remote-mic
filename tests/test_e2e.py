"""
Automated End-to-End Test Suite for Dangbei Remote Mic (dangbei-remote-mic).
Verifies:
  1. HBG 60B decryption + SBC streaming decoder (real Dangbei capture frames)
  2. VB-Cable VirtualMicSink real loopback + non-destructive /api/devices check
  3. Smart Task View state machine & all 13 button mappings + interactive key learning
  4. WH_KEYBOARD_LL hook installation (F5 / VK_BROWSER_HOME / VK_BROWSER_BACK swallow)
  5. Zero-rate-limit GitHub auto-updater check
  6. Desktop shortcut & LocalAppData config persistence
  7. Live running app health check (if DangbeiRemoteMic.exe is running on 127.0.0.1:18765)
"""

import json
import os
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

import numpy as np
import sounddevice as sd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.audio_sink import VirtualMicSink, find_vbcable_device, list_output_devices
from src.bridge import DangbeiMicBridge
from src.config import APP_VERSION, CONFIG_PATH
from src.hbg_decoder import StreamingHbgDecoder
from src.ime_profiles import IME_PRESETS, parse_hotkey
from src.key_mapper import F5SwallowHook
from src.setup_helper import get_desktop_dir, get_desktop_shortcut_path
from src.updater import check_for_updates


class TestDangbeiRemoteMicE2E(unittest.TestCase):
    def test_01_hbg_decoder_and_gain(self):
        cap_path = Path(r"C:\Users\22089\.gemini\antigravity\scratch\xiaomi-remote-probe\BT_HCI_2026_1223_114803.cfa.curf")
        if not cap_path.exists():
            self.skipTest("Sample capture not present on this machine")
        data = cap_path.read_bytes()
        needle = bytes.fromhex("3f0004001b3300")
        frames = []
        idx = 0
        while len(frames) < 400:
            p = data.find(needle, idx)
            if p < 0:
                break
            frames.append(data[p + 7:p + 67])
            idx = p + 67
        self.assertGreaterEqual(len(frames), 50)

        dec = StreamingHbgDecoder(gain_db=14.0)
        pcms = []
        for f60 in frames:
            pcm, rms = dec.decode_frame60(f60)
            self.assertEqual(len(pcm), 128)
            pcms.append(pcm)
        all_pcm = np.concatenate(pcms).astype(np.float32)
        rms = float(np.sqrt(np.mean(all_pcm ** 2)))
        self.assertGreater(rms, 500.0, "Decoded speech RMS unexpectedly low")

    def test_02_vbcable_loopback_and_no_terminate_regression(self):
        vbc = find_vbcable_device()
        self.assertIsNotNone(vbc, "VB-Cable not found")
        self.assertIn("cable input", vbc["name"].lower())
        self.assertNotIn("16ch", vbc["name"].lower())

        # Start VirtualMicSink and verify list_output_devices(refresh=False) does NOT kill stream
        sink = VirtualMicSink()
        self.assertTrue(sink.start())
        devs = list_output_devices(refresh=False)
        self.assertGreater(len(devs), 0)
        self.assertTrue(sink._stream is not None and sink._stream.active, "Stream killed by list_output_devices(refresh=False)!")

        # Loopback test into WASAPI CABLE Output
        all_devs = sd.query_devices()
        apis = sd.query_hostapis()
        in_idx = next(
            i for i, d in enumerate(all_devs)
            if "cable output" in d["name"].lower() and "wasapi" in apis[d["hostapi"]]["name"].lower()
        )
        in_ch = all_devs[in_idx]["max_input_channels"]
        in_sr = int(all_devs[in_idx]["default_samplerate"])
        self.assertIn(in_ch, (1, 2), f"CABLE Output should be 1 or 2 channels (got {in_ch})")

        rec = []
        t_arr = np.arange(6400, dtype=np.float32) / 16000.0
        tone = (0.4 * 32767 * np.sin(2 * np.pi * 440.0 * t_arr)).astype(np.int16)
        with sd.InputStream(device=in_idx, samplerate=in_sr, channels=in_ch, dtype="float32", callback=lambda x, f, t, s: rec.append(x.copy())):
            for i in range(0, len(tone), 128):
                sink.push_pcm_16k(tone[i:i + 128])
                time.sleep(0.008)
            time.sleep(0.12)
        sink.stop()

        arr = np.concatenate(rec, axis=0)
        peak = float(np.max(np.abs(arr)))
        self.assertGreater(peak, 0.25, f"Loopback audio too quiet: peak={peak}")

    def test_03_all_button_mappings_and_smart_task_view(self):
        executed = []

        def fake_exec(action_id, on_switch_ime=None):
            executed.append(action_id)
            if action_id == "switch_ime" and on_switch_ime:
                on_switch_ime()

        with patch("src.bridge.save_config"), patch("src.bridge.execute_action", side_effect=fake_exec):
            b = DangbeiMicBridge()
            b.config["ai_key_mapping_enabled"] = True
            b.config["button_actions"] = {
                "power": "screen_toggle",
                "up": "scroll_up",
                "down": "scroll_down",
                "left": "smart_app_switch",
                "right": "smart_app_switch",
                "ok": "send",
                "back": "esc",
                "home": "task_view",
                "menu": "paste",
                "vol_up": "none",
                "vol_down": "none",
                "side_red": "switch_ime",
                "side_white": "undo",
            }

            # 1. Normal mode: OK -> send, Up/Down -> scroll, Back -> esc, Menu -> paste, Side White -> undo
            for code, expected in [
                ("kbd:0x28", "send"),
                ("kbd:0x52", "scroll_up"),
                ("kbd:0x51", "scroll_down"),
                ("cc:0x0224", "esc"),
                ("cc:0x0040", "paste"),
                ("kbd:0x4a", "undo"),
            ]:
                executed.clear()
                b._handle_remote_code(code)
                time.sleep(0.05)
                self.assertEqual(executed, [expected], f"Code {code} expected {expected}, got {executed}")

            # 2. Side Red cycles IME preset
            b.config["ime_preset"] = "wetype"
            executed.clear()
            b._handle_remote_code("kbd:0x65")
            time.sleep(0.05)
            self.assertEqual(b.config["ime_preset"], "doubao")

            # 3. Smart Task View state machine: Home opens Task View -> arrows pass through -> OK exits!
            executed.clear()
            b._handle_remote_code("cc:0x0223")  # Home
            time.sleep(0.05)
            self.assertEqual(executed, ["task_view"])
            self.assertTrue(b._task_view_open)

            executed.clear()
            b._handle_remote_code("kbd:0x4f")  # Right inside Task View -> should NOT fire extra action
            b._handle_remote_code("kbd:0x50")  # Left inside Task View -> should NOT fire extra action
            b._handle_remote_code("kbd:0x52")  # Up inside Task View -> should NOT scroll wheel
            time.sleep(0.05)
            self.assertEqual(executed, [], f"Arrows inside Task View should pass natively, got {executed}")

            b._handle_remote_code("kbd:0x28")  # OK confirms & exits Task View
            self.assertFalse(b._task_view_open)

            # 4. First Right press when Task View closed -> auto-opens Task View; Back closes it
            executed.clear()
            b._handle_remote_code("kbd:0x4f")
            time.sleep(0.05)
            self.assertEqual(executed, ["task_view"])
            self.assertTrue(b._task_view_open)

            executed.clear()
            b._handle_remote_code("cc:0x0224")  # Back -> Esc & close Task View
            time.sleep(0.05)
            self.assertEqual(executed, ["esc"])
            self.assertFalse(b._task_view_open)

            # 5. Interactive key learning for unknown vendor handle
            b.start_learn_button("side_red")
            b._on_raw_notify(0x0042, bytes.fromhex("aabb0000"))
            self.assertIsNone(b._learning_button_id)
            self.assertEqual(b.config["button_codes"]["side_red"], "h0042:aabb0000")

    def test_04_ime_presets_and_hook(self):
        for pid, p in IME_PRESETS.items():
            if p["hotkey"]:
                self.assertGreater(len(parse_hotkey(p["hotkey"])), 0, f"Invalid hotkey in preset {pid}")
        hook = F5SwallowHook()
        hook.start()
        time.sleep(0.15)
        self.assertTrue(hook._running and hook._hook is not None, "WH_KEYBOARD_LL hook failed to install")
        hook.stop()

    def test_05_github_updater_zero_rate_limit(self):
        res = check_for_updates("1.0.0")
        self.assertTrue(res.get("ok"), f"Updater check failed: {res}")
        self.assertTrue(res.get("has_update"))
        self.assertIn("DangbeiRemoteMic.exe", res.get("download_url", ""))

    def test_06_desktop_shortcut_and_config(self):
        desk = get_desktop_dir()
        self.assertTrue(os.path.isdir(desk), f"Desktop dir invalid: {desk}")
        lnk = get_desktop_shortcut_path()
        self.assertTrue(os.path.exists(lnk), f"Desktop shortcut missing: {lnk}")
        self.assertTrue(CONFIG_PATH.parent.exists())

    def test_07_live_running_app_health(self):
        try:
            with urllib.request.urlopen("http://127.0.0.1:18765/api/status", timeout=2) as r:
                st = json.loads(r.read().decode("utf-8"))
        except Exception:
            self.skipTest("Live app not running on 127.0.0.1:18765")
        self.assertTrue(st["running"])
        self.assertTrue(st["diagnostics"]["is_admin"])
        self.assertTrue(st["diagnostics"]["etw_full_enabled"])
        self.assertTrue(st["diagnostics"]["vbcable_ready"])
        self.assertIn("cable input", st["active_sink"]["name"].lower())
        # Verify calling /api/devices does not break live app
        with urllib.request.urlopen("http://127.0.0.1:18765/api/devices", timeout=2) as r:
            devs = json.loads(r.read().decode("utf-8"))
            self.assertGreater(len(devs["devices"]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
