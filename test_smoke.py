"""Quick verification test for HBG decoder, IME presets, and config store."""

from src.hbg_decoder import StreamingHbgDecoder, frame60_to_sbc
from src.ime_profiles import IME_PRESETS, parse_hotkey
from src.setup_helper import run_diagnostics


def main():
    # 1. Verify decoder on a real captured 60-byte Dangbei frame (silence frame from HCI capture)
    sample60 = bytes.fromhex(
        "e908b2ead72cb89505aa45019fbed3b38b55661c"
        "9d7d9ba746a0e4b2e4463cb29f37ca24987198ec"
        "58520b3d9aef8ed9d4dab572c240e5b5668d59b3"
    )
    sbc = frame60_to_sbc(sample60)
    assert len(sbc) == 64 and sbc[:3] == b"\x9c\x31\x1c", f"Bad SBC header: {sbc[:4].hex()}"

    dec = StreamingHbgDecoder(gain_db=6.0)
    pcm, rms = dec.decode_frame60(sample60)
    assert len(pcm) == 128, f"Expected 128 samples, got {len(pcm)}"
    print(f"[PASS] Decoder: 60B -> 64B SBC -> {len(pcm)} PCM samples (rms={rms:.4f})")

    # 2. Verify all built-in IME presets
    assert len(IME_PRESETS) >= 7
    for pid, p in IME_PRESETS.items():
        if p["hotkey"]:
            vks = parse_hotkey(p["hotkey"])
            assert len(vks) >= 1, f"Failed parsing hotkey for {pid}: {p['hotkey']}"
    print(f"[PASS] IME Presets ({len(IME_PRESETS)}): {', '.join(IME_PRESETS.keys())}")

    # 3. Verify diagnostics
    diag = run_diagnostics()
    print(f"[PASS] Diagnostics: {diag}")


if __name__ == "__main__":
    main()
