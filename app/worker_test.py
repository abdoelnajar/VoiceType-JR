"""Spawns worker.py, tests warm reuse (CANCEL + transcribe), then sends EXIT and checks VRAM is released."""
import json
import os
import subprocess
import sys
import time
import wave

import numpy as np

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)
from common import ROOT, TMP_DIR, setup_env  # noqa: E402

setup_env()


def vram_used():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    return int(out.strip().splitlines()[0])


wav_path = os.path.join(ROOT, "tests", "audio", "01.wav")
if os.path.exists(wav_path):
    with wave.open(wav_path, "rb") as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
else:
    print("Note: tests/audio/01.wav not found yet, using 3s silent test audio.")
    audio = (np.random.randn(16000 * 3) * 0.001).astype(np.float32)

npy = os.path.join(TMP_DIR, "worker_test.npy")
np.save(npy, audio)

base = vram_used()
t = time.perf_counter()
p = subprocess.Popen([sys.executable, os.path.join(APP_DIR, "worker.py")], cwd=APP_DIR,
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")

# First wait for ready
while True:
    line = p.stdout.readline().strip()
    print("WORKER:", line)
    if json.loads(line).get("status") == "ready":
        break

# Test CANCEL keeps worker alive
p.stdin.write("CANCEL\n")
p.stdin.flush()
line = p.stdout.readline().strip()
print("WORKER:", line)
assert json.loads(line).get("status") == "cancelled"

# Test transcribe on warm worker
t_warm = time.perf_counter()
p.stdin.write(npy + "\n")
p.stdin.flush()
result = None
while True:
    line = p.stdout.readline().strip()
    print("WORKER:", line)
    obj = json.loads(line)
    if obj.get("status") in ("done", "error"):
        result = obj
        break
warm_s = time.perf_counter() - t_warm

# Check VRAM while warm, then EXIT
warm_vram = vram_used()
p.stdin.write("EXIT\n")
p.stdin.flush()
p.wait(timeout=30)
total = time.perf_counter() - t
time.sleep(1.5)
after = vram_used()
os.remove(npy)
print("TEXT:", (result or {}).get("text"))
print(f"warm transcribe {warm_s:.2f}s | total {total:.2f}s")
print(f"VRAM baseline {base} MiB -> warm {warm_vram} MiB -> after EXIT {after} MiB")
print("VRAM RELEASE:", "PASS" if after - base < 100 else "FAIL")
print("RESULT:", "PASS" if result and result.get("status") == "done" else "FAIL")
