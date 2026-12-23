"""
Clean-room HBG 60-byte BLE HID voice frame decryptor & streaming SBC -> 16kHz PCM decoder.
Each 60-byte frame decrypts into a headerless SBC frame (16kHz, mono, 8 subbands, 16 blocks, bitpool=28),
which decodes into 128 samples (256 bytes, 8.0 ms) of 16-bit signed little-endian PCM.
"""

import io
import math
import struct
from typing import Tuple

import av
import numpy as np

# 20-byte permutation table for HBG 60-byte SBC frames (3 x 20B blocks)
_PERM_20 = (0, 12, 13, 3, 4, 9, 10, 11, 16, 17, 18, 19, 5, 6, 14, 15, 1, 2, 7, 8)
_KEY = 0x32


def _build_crc8_table():
    tbl = []
    for i in range(256):
        crc = i
        for _ in range(8):
            crc = (((crc << 1) ^ 0x1D) & 0xFF) if (crc & 0x80) else ((crc << 1) & 0xFF)
        tbl.append(crc)
    return tuple(tbl)


_CRC8_TABLE = _build_crc8_table()


def sbc_crc8(data: bytes) -> int:
    crc = 0x0F
    for b in data:
        crc = _CRC8_TABLE[crc ^ b]
    return crc


def decrypt_block20(buf: bytes, key: int = _KEY) -> bytes:
    tmp = bytearray(buf)
    for r3 in range(19, 0, -1):
        i_cur = _PERM_20[r3]
        i_prv = _PERM_20[r3 - 1]
        tmp[i_cur] = ((tmp[i_cur] + tmp[i_prv]) ^ (r3 ^ key)) & 0xFF
    tmp[0] = ((tmp[0] - 0x3E) ^ key) & 0xFF
    return bytes(tmp)


def frame60_to_sbc(frame60: bytes) -> bytes:
    """Decrypt a 60-byte HBG voice frame and prepend the 4-byte standard SBC header (64 bytes total)."""
    dec = (
        decrypt_block20(frame60[0:20])
        + decrypt_block20(frame60[20:40])
        + decrypt_block20(frame60[40:60])
    )
    crc = sbc_crc8(bytes([0x31, 0x1C]) + dec[:4])
    return bytes([0x9C, 0x31, 0x1C, crc]) + dec


class StreamingHbgDecoder:
    """Low-latency stateful SBC decoder for live 60-byte HBG voice frames."""

    def __init__(self, gain_db: float = 6.0):
        self.gain_db = gain_db
        self._gain_linear = 10.0 ** (gain_db / 20.0)
        self._codec = None
        self.reset()

    def set_gain_db(self, gain_db: float):
        self.gain_db = float(gain_db)
        self._gain_linear = 10.0 ** (self.gain_db / 20.0)

    def reset(self):
        self._codec = av.CodecContext.create("sbc", "r")
        self._codec.sample_rate = 16000
        self._codec.layout = "mono"
        self._codec.open()

    def decode_frame60(self, frame60: bytes) -> Tuple[np.ndarray, float]:
        """Decode one 60-byte HBG frame -> (int16 numpy array of 128 samples, rms_level 0..1)."""
        sbc_pkt = av.Packet(frame60_to_sbc(frame60))
        try:
            frames = self._codec.decode(sbc_pkt)
        except Exception:
            self.reset()
            return np.zeros(128, dtype=np.int16), 0.0
        if not frames:
            return np.zeros(128, dtype=np.int16), 0.0
        pcm_bytes = bytes(frames[0].planes[0])
        arr = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32)
        if self._gain_linear != 1.0:
            arr = np.clip(arr * self._gain_linear, -32768.0, 32767.0)
        rms = float(math.sqrt(float(np.mean(arr * arr))) / 32768.0) if len(arr) else 0.0
        return arr.astype(np.int16), rms
