"""Interactive: records one WAV per line of tests/sentences.txt. Run by the USER in a terminal."""
import os
import sys
import wave

import numpy as np
import sounddevice as sd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, load_config  # noqa: E402

SR = 16000
tests = os.path.join(ROOT, "tests")
audio_dir = os.path.join(tests, "audio")
os.makedirs(audio_dir, exist_ok=True)
with open(os.path.join(tests, "sentences.txt"), encoding="utf-8-sig") as f:
    refs = [line.strip() for line in f if line.strip()]
redo = "--redo" in sys.argv
device = load_config().get("mic_device")

print(f"{len(refs)} sentences. Keep tests\\sentences.txt open in Notepad.")
for i, _ in enumerate(refs, 1):
    path = os.path.join(audio_dir, f"{i:02d}.wav")
    if os.path.exists(path) and not redo:
        print(f"[{i:02d}] exists, skipping (use --redo to re-record all)")
        continue
    input(f"\n[{i:02d}/{len(refs)}] Press Enter, then say sentence #{i} ...")
    chunks = []
    stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", device=device,
                            callback=lambda indata, frames, t, s: chunks.append(indata[:, 0].copy()))
    stream.start()
    input("   Recording... press Enter when done.")
    stream.stop()
    stream.close()
    audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(f"   saved {path} ({len(audio) / SR:.1f}s)")
print("\nDONE.")
