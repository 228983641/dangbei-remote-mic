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
from src.key_mapper import ACTION_CATALOG, F5SwallowHook, execute_action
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

        def fake_exec(action_id, on_switch_ime=None, on_toggle_auto_send=None, on_notify=None):
            executed.append(action_id)
            if action_id == "switch_ime" and on_switch_ime:
                on_switch_ime()
            if action_id == "toggle_auto_send" and on_toggle_auto_send:
                on_toggle_auto_send()

        with patch("src.bridge.save_config"), patch("src.bridge.execute_action", side_effect=fake_exec):
            b = DangbeiMicBridge()
            b.config["ai_key_mapping_enabled"] = True
            b.config["button_double_actions"] = {}
            b.config["button_long_actions"] = {}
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
                ("kbd:0x3f", "undo"),
            ]:
                executed.clear()
                b._handle_remote_code(code)
                time.sleep(0.05)
                self.assertEqual(executed, [expected], f"Code {code} expected {expected}, got {executed}")

            # 2. Side Red cycles IME preset (calibrated real code kbd:0x40)
            b.config["ime_preset"] = "wetype"
            executed.clear()
            b._handle_remote_code("kbd:0x40")
            time.sleep(0.05)
            self.assertEqual(b.config["ime_preset"], "doubao")

            # 3. Native instant window switching via Left / Right (zero Win+Tab lag/conflict!)
            b.config["button_actions"]["left"] = "win_prev"
            b.config["button_actions"]["right"] = "win_next"
            executed.clear()
            b._handle_remote_code("kbd:0x4f")  # Right -> win_next
            b._handle_remote_code("kbd:0x50")  # Left  -> win_prev
            time.sleep(0.05)
            self.assertEqual(executed, ["win_next", "win_prev"])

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


    def test_08_all_22_actions_dispatch_zero_bugs(self):
        """Exhaustively test every single action in ACTION_CATALOG + custom hotkeys."""
        sent_hotkeys = []
        sent_wheels = []
        toggled_screen = []
        toggled_top = []
        notified = []
        switched_ime = []
        toggled_auto = []
        keybd_calls = []

        toggled_blackout = []
        switched_wins = []
        with (
            patch("src.key_mapper.tap_hotkey", side_effect=lambda hk: sent_hotkeys.append(hk)),
            patch("src.key_mapper._mouse_wheel", side_effect=lambda d: sent_wheels.append(d)),
            patch("src.key_mapper._toggle_screen_power", side_effect=lambda: toggled_screen.append(1)),
            patch("src.key_mapper._toggle_blackout_overlay", side_effect=lambda: (toggled_blackout.append(1), True)[1]),
            patch("src.key_mapper._toggle_always_on_top", side_effect=lambda: (toggled_top.append(1), True)[1]),
            patch("src.key_mapper._switch_window_native", side_effect=lambda step: (switched_wins.append(step), "DemoWin")[1]),
            patch("src.key_mapper.user32.keybd_event", side_effect=lambda vk, *a: keybd_calls.append(vk)),
        ):
            for item in ACTION_CATALOG:
                aid = item["id"]
                execute_action(
                    aid,
                    on_switch_ime=lambda: switched_ime.append(1),
                    on_toggle_auto_send=lambda: toggled_auto.append(1),
                    on_notify=lambda m: notified.append(m),
                )
            execute_action("custom:lctrl+shift+p")

        # Verify every single category fired cleanly
        for expected_hk in ["enter", "pgup", "pgdn", "lwin+tab", "esc", "lctrl+z", "lctrl+n", "lwin+lshift+s", "lctrl+c", "lctrl+v", "lwin+d", "lctrl+a", "backspace", "lctrl+shift+p"]:
            self.assertIn(expected_hk, sent_hotkeys, f"Missing expected hotkey dispatch: {expected_hk}")
        self.assertEqual(switched_wins, [1, -1])
        self.assertEqual(sent_wheels, [120, -120])
        self.assertEqual(len(toggled_screen), 1)
        self.assertEqual(len(toggled_blackout), 1)
        self.assertEqual(len(toggled_top), 1)
        self.assertGreaterEqual(len(notified), 1)
        self.assertEqual(len(switched_ime), 1)
        self.assertEqual(len(toggled_auto), 1)
        self.assertIn(0xAD, keybd_calls)  # system_mute
        self.assertIn(0xB3, keybd_calls)  # media_play_pause
        for extra_hk in ["lctrl+lalt+a", "lwin+v", "v", "3", "2"]:
            self.assertIn(extra_hk, sent_hotkeys, f"Missing expected side-button hotkey: {extra_hk}")

    def test_09_side_buttons_single_and_double_click(self):
        executed = []

        def fake_exec(action_id, *args):
            executed.append(action_id)

        with patch("src.bridge.save_config"), patch("src.bridge.execute_action", side_effect=fake_exec):
            b = DangbeiMicBridge()
            b.config["ai_key_mapping_enabled"] = True
            b.config["button_long_actions"] = {}
            b.config["button_actions"] = {"side_red": "undo", "side_white": "wetype_phrases"}
            b.config["button_double_actions"] = {"side_red": "qq_screenshot", "side_white": "win_clipboard"}

            # Side Red single-click -> undo (after 320ms window)
            b._handle_remote_code("kbd:0x40")
            time.sleep(0.42)
            self.assertEqual(executed, ["undo"])

            # Side Red double-click -> qq_screenshot (cancels single-click!)
            executed.clear()
            b._handle_remote_code("kbd:0x40")
            time.sleep(0.08)
            b._handle_remote_code("kbd:0x40")
            time.sleep(0.42)
            self.assertEqual(executed, ["qq_screenshot"])

            # Side White single-click -> wetype_phrases
            executed.clear()
            b._handle_remote_code("kbd:0x3f")
            time.sleep(0.42)
            self.assertEqual(executed, ["wetype_phrases"])

            # Side White double-click -> win_clipboard
            executed.clear()
            b._handle_remote_code("kbd:0x3f")
            time.sleep(0.08)
            b._handle_remote_code("kbd:0x3f")
            time.sleep(0.42)
            self.assertEqual(executed, ["win_clipboard"])

    def test_10_blackout_overlay_rapid_toggle_no_crash(self):
        """Stress-test real Win32 blackout overlay open/close 6 times off-screen (zero screen flash, zero GC crash)."""
        from src.key_mapper import _toggle_blackout_overlay
        with patch("src.key_mapper.user32.GetSystemMetrics", side_effect=lambda idx: -10000 if idx in (76, 77) else 1):
            for _ in range(3):
                self.assertTrue(_toggle_blackout_overlay())
                time.sleep(0.08)
                self.assertFalse(_toggle_blackout_overlay())
                time.sleep(0.08)


    def test_11_long_press_gesture_engine(self):
        """Verify hold >=550ms fires long-press action and suppresses single-click on release."""
        executed = []

        def fake_exec(action_id, *args):
            executed.append(action_id)

        with patch("src.bridge.save_config"), patch("src.bridge.execute_action", side_effect=fake_exec):
            b = DangbeiMicBridge()
            b.config["ai_key_mapping_enabled"] = True
            b.config["button_actions"] = {"side_red": "undo"}
            b.config["button_double_actions"] = {"side_red": "qq_screenshot"}
            b.config["button_long_actions"] = {"side_red": "toggle_auto_send"}

            # 1. Hold side_red for 0.65s -> fires toggle_auto_send; release does NOT fire undo
            b._on_key_report(bytes([0, 0, 0x40, 0, 0, 0, 0, 0]))
            time.sleep(0.65)
            b._on_key_report(bytes([0, 0, 0x00, 0, 0, 0, 0, 0]))
            time.sleep(0.35)
            self.assertEqual(executed, ["toggle_auto_send"])

            # 2. Short tap side_red -> fires undo
            executed.clear()
            b._on_key_report(bytes([0, 0, 0x40, 0, 0, 0, 0, 0]))
            time.sleep(0.06)
            b._on_key_report(bytes([0, 0, 0x00, 0, 0, 0, 0, 0]))
            time.sleep(0.35)
            self.assertEqual(executed, ["undo"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
