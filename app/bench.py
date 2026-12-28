"""Usage: bench.py <compute_type> [model_dir] [tag]   e.g. int8_float16 | float16 | int8"""
import itertools
import json
import os
import re
import subprocess
import sys
import threading
import time
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, setup_env, add_cuda_dlls, load_config  # noqa: E402

setup_env(offline=True)
add_cuda_dlls()

import jiwer  # noqa: E402
import numpy as np  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402

compute_type = sys.argv[1]
cfg = load_config()
model_dir = sys.argv[2] if len(sys.argv) > 2 else cfg["model_dir"]
tag = sys.argv[3] if len(sys.argv) > 3 else compute_type
tests = os.path.join(ROOT, "tests")
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def normalize(t):
    t = t.translate(ARABIC_DIGITS)
    t = re.sub(r"[\u064B-\u0652\u0640]", "", t)          # tashkeel + tatweel
    t = re.sub("[إأآ]", "ا", t).replace("ة", "ه").replace("ى", "ي")
    t = t.lower()
    t = re.sub(r"[^\w\s]", " ", t)
    t = re.sub(r"\bال\s*([a-z0-9])", r"ال \1", t)          # "الfeature" == "ال feature"
    return " ".join(t.split())


def read_wav(path):
    with wave.open(path, "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1, path
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def vram_used():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    return int(out.strip().splitlines()[0])


class VramPeak(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.peak, self.running = 0, True

    def run(self):
        while self.running:
            self.peak = max(self.peak, vram_used())
            time.sleep(0.2)


with open(os.path.join(tests, "sentences.txt"), encoding="utf-8-sig") as f:
    refs = [line.strip() for line in f if line.strip()]
audios = [read_wav(os.path.join(tests, "audio", f"{i:02d}.wav")) for i in range(1, len(refs) + 1)]
total_audio = sum(len(a) for a in audios) / 16000

baseline = vram_used()
mon = VramPeak()
mon.start()
t = time.perf_counter()
model = WhisperModel(model_dir, device="cuda", compute_type=compute_type)
load_s = time.perf_counter() - t

rows, details = [], {}
for lang, prompt in itertools.product(["ar", None], [cfg["initial_prompt"] or None, None]):
    hyps, t = [], time.perf_counter()
    for a in audios:
        segs, _ = model.transcribe(a, language=lang, beam_size=cfg["beam_size"], initial_prompt=prompt,
                                   vad_filter=True, condition_on_previous_text=False)
        hyps.append(" ".join(s.text.strip() for s in segs).strip())
    elapsed = time.perf_counter() - t
    nr, nh = [normalize(r) for r in refs], [normalize(h) for h in hyps]
    key = f"lang={lang or 'auto'} prompt={'yes' if prompt else 'no'}"
    rows.append({"config": key, "wer": jiwer.wer(nr, nh), "cer": jiwer.cer(nr, nh), "rtf": elapsed / total_audio})
    details[key] = [{"ref": r, "hyp": h} for r, h in zip(refs, hyps)]
    print(rows[-1])
mon.running = False
mon.join()

md = [f"# {tag} (compute_type = {compute_type})", "",
      f"- model: `{model_dir}`",
      f"- model load: {load_s:.2f}s | baseline VRAM: {baseline} MiB | peak VRAM: {mon.peak} MiB | audio: {total_audio:.1f}s", "",
      "| config | CER | WER | RTF |", "|---|---|---|---|"]
md += [f"| {r['config']} | {r['cer']:.3f} | {r['wer']:.3f} | {r['rtf']:.3f} |" for r in sorted(rows, key=lambda r: (r["cer"], r["wer"]))]
with open(os.path.join(tests, f"results_{tag}.md"), "w", encoding="utf-8") as f:
    f.write("\n".join(md) + "\n")
with open(os.path.join(tests, f"results_{tag}_detail.json"), "w", encoding="utf-8") as f:
    json.dump(details, f, ensure_ascii=False, indent=1)
print("\n".join(md))
