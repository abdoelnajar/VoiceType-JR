"""One-time download of the ready-made Arabic dialect CTranslate2 int8 model for Phase 1b comparison."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, setup_env  # noqa: E402

setup_env(offline=False)

from faster_whisper import download_model  # noqa: E402

out = os.path.join(ROOT, "models", "arabic-ft-v3-ct2-int8")
path = download_model("dev-ahmedhany/whisper-large-v3-arabic-ft-v3-ct2-int8", output_dir=out)
print("MODEL PATH:", path)
for name in sorted(os.listdir(path)):
    full = os.path.join(path, name)
    if os.path.isfile(full):
        print(f"  {name:32s} {os.path.getsize(full) / 1024 / 1024:10.1f} MB")
