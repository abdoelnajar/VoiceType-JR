"""One-time model download (the ONLY step that uses the internet)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, setup_env  # noqa: E402

setup_env(offline=False)

from faster_whisper import download_model  # noqa: E402

out = os.path.join(ROOT, "models", "large-v3-turbo")
path = download_model("mobiuslabsgmbh/faster-whisper-large-v3-turbo", output_dir=out)
print("MODEL PATH:", path)
for name in sorted(os.listdir(path)):
    full = os.path.join(path, name)
    if os.path.isfile(full):
        print(f"  {name:32s} {os.path.getsize(full) / 1024 / 1024:10.1f} MB")
