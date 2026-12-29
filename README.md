<div align="center">

# VoiceType JR

**Free, 100% Offline Audio-to-Text, Voice Typing & Dictation for Windows 11 — English, Modern Standard Arabic (MSA), Egyptian Arabic & Seamless Code-Switching**

*An offline, GPU-accelerated **Wispr Flow alternative for Windows 11** powered by a Dual-Model Hybrid Whisper engine (`arabic-ft-v3` + `large-v3-turbo`), automatic **0 MB idle VRAM unloading**, and 5 native 32-bit floating overlays.*

[![Download Installer](https://img.shields.io/github/v/release/abdoelnajar/VoiceType-JR?label=Download%20v1.3.0&color=2C5E48&style=for-the-badge)](https://github.com/abdoelnajar/VoiceType-JR/releases/latest)
[![License](https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-17181B?style=for-the-badge)](LICENSE)
[![Platform](https://img.shields.io/badge/Windows%2011-NVIDIA%20CUDA%204GB%2B-B83227?style=for-the-badge&logo=windows11)](https://github.com/abdoelnajar/VoiceType-JR/releases/latest)

<br/>

### [⬇ Download VoiceType JR v1.3.0 Standalone Installer (.exe)](https://github.com/abdoelnajar/VoiceType-JR/releases/download/v1.3.0/VoiceType-Setup-v1.3.0.exe) &nbsp;·&nbsp; [All Releases](https://github.com/abdoelnajar/VoiceType-JR/releases) &nbsp;·&nbsp; [Report a Bug](https://github.com/abdoelnajar/VoiceType-JR/issues/new?template=bug_report.md) &nbsp;·&nbsp; [Request a Feature](https://github.com/abdoelnajar/VoiceType-JR/issues/new?template=feature_request.md)

</div>

---

## What Is VoiceType JR?

**VoiceType JR** is a lightweight, strictly offline Windows 11 **audio-to-text**, **speech-to-text**, and **typing-with-audio (voice typing / talk-to-text)** desktop app that automatically detects and transcribes **pure English**, **Modern Standard Arabic (العربية الفصحى / MSA)**, **Egyptian Arabic (العامية المصرية)**, and **mixed Arabic + English code-switching** seamlessly — zero language switching required.

Press a global shortcut (default `Alt + Q`) inside any Windows app—VS Code, Chrome, WhatsApp, Notion, Word, Slack, or Discord—speak naturally, and press `Enter` (or click Stop) to paste accurate text straight at your cursor. Once you finish speaking, the GPU worker automatically exits after a configurable idle delay (default `30s`, or `0s` immediately), returning GPU memory usage to **0 MB VRAM** so gaming, coding, and local LLMs run at full speed.

<p align="center">
  <img src="docs/assets/hub-dark.png" alt="VoiceType JR Desktop Studio — Dark Mode (Windows 11 Fluent)" width="49%" />
  <img src="docs/assets/hub-light.png" alt="VoiceType JR Desktop Studio — Light Mode (Daylight Braun)" width="49%" />
</p>

---

## How VoiceType JR Compares to Alternatives

| Feature | **VoiceType JR** | Wispr Flow | FluidVoice | OpenWhispr / Handy | Windows `Win+H` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **100% Offline & Private** | ✅ Yes (zero cloud calls) | ❌ Cloud | ✅ Local | ✅ Local | ❌ Cloud |
| **Platform** | **Windows 11** | macOS / Win | macOS only | Cross-platform | Windows |
| **Egyptian Arabic + English Code-Switching** | ✅ **Dual-Model Hybrid** | ⚠️ Cloud | ⚠️ Raw Whisper | ⚠️ Single Whisper | ❌ Weak dialect |
| **Automatic 0 MB VRAM Unload** | ✅ **Yes (30s or 0s)** | N/A | N/A (Apple) | ❌ Often stays resident | N/A |
| **Fits in 4 GB Laptop GPU (RTX 3050 Ti)** | ✅ **~2.93 GB active** | N/A | N/A | ⚠️ Depends on model | N/A |
| **Focus-Safe Native 32-Bit Floating Skins** | ✅ **5 craft skins** | 1 minimal pill | 1 pill | Basic overlay | Basic bar |
| **Cost** | **Free** (Noncommercial) | Paid subscription | Free | Free | Free |

---

## 5 Tactile Floating Overlays (True 32-Bit Per-Pixel Alpha)

Rendered natively via Win32 `WS_EX_LAYERED` + `UpdateLayeredWindow` (`ULW_ALPHA`) at 2× supersampled RGBA — zero opaque border boxes, smooth anti-aliased rounded corners, real drop shadows & glows, Arabic RTL + English BiDi live transcript preview, and clickable **Stop / Settings / Cancel** buttons using `WS_EX_NOACTIVATE` so keyboard focus never leaves your active app:

<p align="center">
  <img src="docs/assets/overlays-showcase.png" alt="VoiceType JR — 5 True 32-Bit Floating Overlays" width="100%" />
</p>

1. **Titanium Rounded** *(Default)* — Matte espresso anodized pill, Leica crimson tally dot, tapered ivory waveform.
2. **1978 Analog Tape Deck** — Procedural oiled walnut wood cheeks with slotted brass screws, cylindrical cream `0:14` drum counter, live analog VU meter, and paper-tape transcript deck.
3. **Dynamic Island Obsidian** — Deep obsidian glass pill with luminous ice-cyan waveform and crimson circular stop key.
4. **Frosted Glass Aurora** — Translucent indigo-cyan glass capsule with violet-to-mint symmetric waveform and aurora accent bar.
5. **Minimal Tactile Amber** — Double-rim matte charcoal capsule with warm golden-amber metering and recessed tactile amber stop button.

---

## Technical Architecture Highlights

- **Dual-Model Hybrid Engine (`app/worker.py` + `merge_hybrid` in `app/common.py`):** Runs `arabic-ft-v3` (CTranslate2 INT8 — specialized for Egyptian Arabic) together with `whisper-large-v3-turbo` (CTranslate2 INT8-FP16 — specialized for English technical/business terms like *project*, *sustainability*, *API*, *GitHub*) inside **~2.93 GB / 4 GB VRAM** on an NVIDIA RTX 3050 Ti Laptop GPU, deterministically merging English terms into the Egyptian Arabic transcript without losing dialect accuracy.
- **True 0 MB VRAM When Idle:** Inference runs in an isolated subprocess (`worker.py`) that stays warm for `worker_idle_seconds` (default `30s`, configurable to `0s` for instant unload) and exits cleanly so Windows immediately reclaims 100% of GPU VRAM.
- **Ultra-Lightweight Background Footprint:** No PyTorch, no PySide6/Qt, and zero idle browser overhead. The Dual Light/Dark Settings Hub (`app/hub_webview.py` + `app/hub.html`) runs on-demand and frees 100% of WebView2 RAM when closed to the tray; the always-ready native 32-bit overlay (`app/overlay_native.py`) uses ~10 MB RAM.
- **Laptop Mic Auto-Normalization & Silero VAD:** Automatically normalizes quiet laptop array mics (e.g., Intel Smart Sound) before transcription to eliminate silent Whisper hallucinations while keeping clean punctuation and filler-word removal.
- **Smart Offline Installer & SHA-256 Verification:** The Inno Setup wizard (`installer/VoiceType.iss`) checks whether speech models already exist locally (skipping re-downloads) and verifies downloaded archives against [`SHA256SUMS.txt`](SHA256SUMS.txt).

---

## Quick Start (Windows 11 — Zero Prerequisites!)

**No Python, no CUDA Toolkit, and no terminal required.**

1. Download **`VoiceType-Setup-v1.3.0.exe`** (`3.35 MB`) from [Releases](https://github.com/abdoelnajar/VoiceType-JR/releases/latest).
2. Because this is an indie, unsigned executable, Windows SmartScreen may show *"Windows protected your PC"* — click **More info → Run anyway** (or inspect/run directly from source below).
3. Choose your install location (e.g., `F:\\VoiceType` to keep `C:` clean). Inside the installer window, VoiceType JR automatically downloads & SHA-256 verifies its portable Python/CUDA runtime (`706 MB`) + both Hybrid speech models (`2.63 GB`) — **`~3.32 GB` one-time total** (automatically skipping anything already installed).
4. Press **`Alt + Q`** (or customize any 2-key / 3-key / F-key shortcut in Settings), speak naturally in Egyptian Arabic + English, and press **`Enter`** (or click Stop) to insert text instantly.

### Run from Source (Developers)

```powershell
# 1. Create a Python 3.13 virtual environment
python -m venv venv
.\\venv\\Scripts\\pip.exe install -r requirements.lock.txt

# 2. Download models (or place CTranslate2 models in models/arabic-ft-v3-ct2-int8 and models/large-v3-turbo)
.\\venv\\Scripts\\python.exe app\\download_arabic_model.py
.\\venv\\Scripts\\python.exe app\\download_model.py

# 3. Copy template config & launch
Copy-Item config.template.json config.json
.\\venv\\Scripts\\pythonw.exe app\\voicetype.py
```

### What Gets Downloaded (Automatic Inside the Setup Wizard)

Everything downloads automatically inside the installer with a live progress bar and **SHA-256** verification — anything already present in your install folder is **skipped automatically**:

| Category | Component | Download Size | Notes |
| :--- | :--- | :---: | :--- |
| **Core (Required)** | VoiceType-Setup-v1.3.0.exe | **3.35 MB** | App, Dual Light/Dark Hub, 5 native 32-bit overlays |
| **Core (First Install)** | 
untime-win64-cu12.zip | **706 MB** | Portable Python 3.13 + CUDA 12 + aster-whisper *(no Python/CUDA install needed)* |
| **Core Subtotal** | | **~709 MB** | *Skipped on future updates once installed* |
| **Speech Models (If Missing)** | rabic-ft-v3-ct2-int8.zip | **1.24 GB** | Egyptian Arabic fine-tuned Whisper (CTranslate2 INT8) |
| **Speech Models (If Missing)** | large-v3-turbo.zip | **1.39 GB** | English & multilingual Turbo model (for Hybrid code-switching) |
| **Models Subtotal** | | **2.63 GB** | *Skipped automatically if already in models\* |
| **Total (Fresh PC)** | **Everything combined** | **~3.32 GB** | *~4.1 GB extracted on disk · future updates = 3.35 MB only* |

### System Requirements
- **OS:** Windows 11 (64-bit) — **zero pre-installed Python or CUDA Toolkit needed**
- **GPU:** NVIDIA GPU with CUDA & **≥ 4 GB VRAM** (verified on RTX 3050 Ti 4 GB Laptop)

---

## Frequently Asked Questions (FAQ)

**Is VoiceType JR a free offline alternative to Wispr Flow for Windows 11?**
Yes. VoiceType JR gives you the same global hotkey → floating indicator → instant paste into any app workflow on Windows 11, completely free for personal and non-commercial use, with zero internet connection or subscription required.

**Does it handle Egyptian Arabic mixed with English (code-switching)?**
Yes — that is its primary focus. Its Dual-Model Hybrid mode merges an Egyptian Arabic fine-tuned Whisper model (`arabic-ft-v3`) with `whisper-large-v3-turbo` so phrases like *"محتاجين نمانج الـ project ونركز على الـ sustainability"* transcribe accurately with proper English spelling instead of phonetic Arabic transliteration.

**Will it keep my GPU VRAM full when I'm not dictating?**
No. VoiceType JR automatically shuts down its GPU worker after 30 seconds of inactivity (configurable down to 0 seconds) and also includes a one-click **Free VRAM** button, returning GPU memory to **0 MB VRAM** when idle.

**Can it run on a 4 GB VRAM laptop GPU (RTX 3050 / RTX 3050 Ti)?**
Yes. Both models quantized with CTranslate2 INT8 fit simultaneously inside ~2.93 GB VRAM, leaving over 1 GB of headroom on a 4 GB GPU.

---

<div dir="rtl">

### نبذة بالعربي — الكتابة بالصوت وتحويل الصوت إلى نص أوفلاين (إنجليزي · فصحى · عامية مصرية · مكس)

**VoiceType JR** برنامج **تحويل الصوت إلى نص (Audio to Text)** و **الكتابة بالصوت (Typing with Audio / Voice Typing)** أوفلاين 100% ومجاني على **Windows 11** (بديل محلّي لـ **Wispr Flow**)، يدعم **الإنجليزي الصافي**، و **العربية الفصحى**، و **العامية المصرية**، و **المكس التلقائي بين العربي والإنجليزي** بدون ما تحتاج تبدّل اللغة يدويًا.

- **دقة عالية للعامية المصرية + الإنجليزي:** محرك هجين يدمج موديل عربي مصري (`arabic-ft-v3`) مع `whisper-large-v3-turbo` سوا جوه **2.9 GB VRAM** فقط (مجرّب على RTX 3050 Ti 4GB).
- **صفر VRAM في وضع السكون:** بيفضي كارت الشاشة تمامًا (`0 MB VRAM`) بعد 30 ثانية بدون استخدام.
- **5 تصميمات عائمة احترافية بـ Dark & Light Mode:** منها `Titanium Rounded` و `1978 Analog Tape Deck` بـ VU Meter حقيقي، بدون أي مربع رمادي وبشفافية 32-bit أصلية.
- **خصوصية 100%:** مفيش أي صوت بيتبعت لأي سيرفر، ومفتوح للـ Issues والـ Pull Requests للاستخدام غير التجاري.
- **حجم التحميل التلقائي من جوه الإنستولر (بدون تثبيت Python):** الأساسيات (VoiceType-Setup + الـ Portable GPU Runtime) حوالى **709 MB** + موديلين الـ Hybrid (2.63 GB لو مش موجودين عندك) = **~3.32 GB لمرة واحدة بس** (وأي تحديث بعد كده 3.35 MB فقط).

</div>

---

## Roadmap (Upcoming)

- [ ] **Local Dictation History Drawer** — Browse recent dictations inside the Hub with one-click Copy (100% local).
- [ ] **Push-to-Talk Mode** — Hold-to-dictate shortcut option alongside the existing toggle mode.
- [ ] **Smarter 50/50 Bilingual Merge** — Enhanced mid-sentence merging for balanced half-Egyptian-Arabic / half-English speech.
- [ ] **Voice Commands & Optional Local Polishing** — Spoken formatting commands (*new line / سطر جديد*) plus optional offline local LLM cleanup (e.g. Ollama) for emails and notes.

---

## Contributing

Issues, bug reports, new overlay skins, and Pull Requests are welcome! Please read **[CONTRIBUTING.md](CONTRIBUTING.md)** before submitting changes.

## License & Copyright

**Copyright © 2026 Abdul Rahman Elnajar ([@abdoelnajar](https://github.com/abdoelnajar)).**

VoiceType JR is source-available under the **[PolyForm Noncommercial License 1.0.0](LICENSE)**:
- ✅ Free for personal, educational, research, and non-commercial use.
- ✅ You may inspect, fork, modify, and submit Pull Requests back to this repository.
- ⚠️ **Attribution Required:** All copies, forks, and modified versions **must** preserve `Copyright (c) 2026 Abdul Rahman Elnajar (@abdoelnajar)` and the `PolyForm Noncommercial 1.0.0` license.
- 🚫 **No Commercial Use:** Commercial use, resale, or closed-source monetization requires prior written permission from `@abdoelnajar`.

See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for open-source model and library attributions (`faster-whisper`, `CTranslate2`, `arabic-ft-v3`, `whisper-large-v3-turbo`).
