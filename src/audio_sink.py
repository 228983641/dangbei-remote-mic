"""
Real-time audio output sink pushing 16kHz mono PCM to VB-Cable (or any selected Windows output device).
Handles automatic resampling from 16kHz to the target device's native sample rate (e.g. 48kHz / 44.1kHz).
"""

import queue
import threading
from typing import Dict, List, Optional

import numpy as np
import sounddevice as sd


def list_output_devices(refresh: bool = False) -> List[Dict]:
    devices = []
    try:
        if refresh:
            try:
                sd._terminate()
                sd._initialize()
            except Exception:
                pass
        hostapis = sd.query_hostapis()
        for idx, d in enumerate(sd.query_devices()):
            if d["max_output_channels"] > 0:
                api_name = hostapis[d["hostapi"]]["name"]
                devices.append({
                    "index": idx,
                    "name": d["name"],
                    "hostapi": api_name,
                    "samplerate": int(d["default_samplerate"]),
                    "channels": int(d["max_output_channels"]),
                    "is_vbcable": ("cable input" in d["name"].lower() or "vb-audio" in d["name"].lower()),
                })
    except Exception:
        pass
    return devices


def find_vbcable_device() -> Optional[Dict]:
    devs = list_output_devices()
    # Strictly prefer "CABLE Input" (NOT "CABLE In 16ch") over WASAPI first
    for d in devs:
        nl = d["name"].lower()
        if "cable input" in nl and "wasapi" in d["hostapi"].lower():
            return d
    for d in devs:
        if "cable input" in d["name"].lower():
            return d
    for d in devs:
        if d["is_vbcable"] and "wasapi" in d["hostapi"].lower():
            return d
    for d in devs:
        if d["is_vbcable"]:
            return d
    return None


def _resample_linear(samples_16k: np.ndarray, target_rate: int) -> np.ndarray:
    if target_rate == 16000 or len(samples_16k) == 0:
        return samples_16k
    n_in = len(samples_16k)
    n_out = max(1, int(round(n_in * target_rate / 16000.0)))
    x_old = np.linspace(0.0, 1.0, n_in, endpoint=False)
    x_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
    return np.interp(x_new, x_old, samples_16k.astype(np.float32)).astype(np.int16)


class VirtualMicSink:
    """Thread-safe streaming audio sink for pushing decoded 16kHz PCM to VB-Cable."""

    def __init__(self, device_name: str = ""):
        self.device_name = device_name
        self._stream: Optional[sd.OutputStream] = None
        self._q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=200)
        self._target_rate = 48000
        self._channels = 1
        self._lock = threading.Lock()
        self._buf = np.zeros(0, dtype=np.int16)
        self.active_device_info: Optional[Dict] = None

    def _resolve_device(self) -> Optional[Dict]:
        devs = list_output_devices()
        if self.device_name:
            for d in devs:
                if d["name"] == self.device_name and "wasapi" in d["hostapi"].lower():
                    return d
            for d in devs:
                if self.device_name.lower() in d["name"].lower():
                    return d
        return find_vbcable_device()

    def start(self) -> bool:
        with self._lock:
            self.stop_locked()
            dev = self._resolve_device()
            if not dev:
                self.active_device_info = None
                return False
            self.active_device_info = dev
            self._target_rate = dev["samplerate"]
            self._channels = min(2, dev["channels"])
            self._buf = np.zeros(0, dtype=np.int16)

            def callback(outdata, frames, _time_info, _status):
                need = frames
                out = np.zeros(need, dtype=np.int16)
                filled = 0
                while filled < need:
                    if len(self._buf) == 0:
                        try:
                            self._buf = self._q.get_nowait()
                        except queue.Empty:
                            break
                    take = min(need - filled, len(self._buf))
                    out[filled:filled + take] = self._buf[:take]
                    self._buf = self._buf[take:]
                    filled += take
                if self._channels == 1:
                    outdata[:, 0] = out
                else:
                    outdata[:, 0] = out
                    outdata[:, 1] = out

            self._stream = sd.OutputStream(
                device=dev["index"],
                samplerate=self._target_rate,
                channels=self._channels,
                dtype="int16",
                blocksize=int(self._target_rate * 0.01),  # 10ms low-latency blocks
                callback=callback,
            )
            self._stream.start()
            return True

    def push_pcm_16k(self, pcm_16k: np.ndarray):
        if not self._stream or not self._stream.active:
            try:
                self.start()
            except Exception:
                return
        if not self._stream:
            return
        resampled = _resample_linear(pcm_16k, self._target_rate)
        try:
            self._q.put_nowait(resampled)
        except queue.Full:
            try:
                self._q.get_nowait()
                self._q.put_nowait(resampled)
            except Exception:
                pass

    def flush(self):
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break

    def stop_locked(self):
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self.flush()

    def stop(self):
        with self._lock:
            self.stop_locked()
