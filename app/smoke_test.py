import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import setup_env, add_cuda_dlls, load_config  # noqa: E402

setup_env(offline=True)
print("CUDA DLL dirs:", add_cuda_dlls())

import ctranslate2  # noqa: E402
import numpy as np  # noqa: E402

print("ctranslate2", ctranslate2.__version__, "cuda devices:", ctranslate2.get_cuda_device_count())

from faster_whisper import WhisperModel  # noqa: E402

cfg = load_config()
t = time.perf_counter()
model = WhisperModel(cfg["model_dir"], device="cuda", compute_type=cfg["compute_type"])
print(f"model load: {time.perf_counter() - t:.2f}s")
audio = (np.random.randn(16000 * 3) * 0.001).astype(np.float32)
segments, info = model.transcribe(audio, beam_size=1, vad_filter=False)
print("segments:", len(list(segments)))
print("SMOKE TEST PASSED")
