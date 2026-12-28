"""
VoiceType v1.1.0 - offline Egyptian Arabic + English dictation for Windows.
Architecture:
  - voicetype.py      : tiny always-on background engine (hotkey, mic, tray, paste)
  - overlay_webview.py: pixel-exact 5-theme HTML/CSS/SVG floating overlay (Edge WebView2, 0 VRAM)
  - hub_webview.py    : Stitch-exact VoiceType Hub window (runs ONLY while open!)
  - worker.py         : Dual-Model Hybrid Whisper engine (arabic-ft-v3 + large-v3-turbo)
                        stays warm for worker_idle_seconds (default 30s), then exits -> VRAM = 0.
"""
import ctypes
import ctypes.wintypes as wt
import io
import json
import logging
import logging.handlers
import math
import os
import queue
import struct
import subprocess
import sys
import threading
import time
import wave
import winsound

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)
from common import (  # noqa: E402
    ROOT, CONFIG_PATH, TMP_DIR, LOG_DIR,
    setup_env, load_config, remove_filler_words, apply_replacements,
)
from hotkeys import parse_hotkey  # noqa: E402
from themes import get_theme, DEFAULT_THEME  # noqa: E402

setup_env(offline=True)
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

import numpy as np  # noqa: E402
import pyperclip  # noqa: E402
import pystray  # noqa: E402
import sounddevice as sd  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

# ---------------- Win32 ----------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]
user32.MessageBoxW.argtypes = [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.UINT]
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE
kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
kernel32.CreateEventW.restype = wt.HANDLE
kernel32.SetEvent.argtypes = [wt.HANDLE]
kernel32.SetEvent.restype = wt.BOOL
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.WaitForSingleObject.restype = wt.DWORD
kernel32.GetCurrentThreadId.restype = wt.DWORD

MOD_NOREPEAT = 0x4000
VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN, VK_V = 0x10, 0x11, 0x12, 0x5B, 0x5C, 0x56
VK_RETURN, VK_ESCAPE = 0x0D, 0x1B
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
WM_SET_HOTKEY, WM_SET_REC_KEYS = 0x8001, 0x8002
KEYEVENTF_KEYUP = 0x0002
HOTKEY_ID, ENTER_ID, ESC_ID = 0xB001, 0xB002, 0xB003
SAMPLE_RATE = 16000
CREATE_NO_WINDOW = 0x08000000
SHOW_EVENT_NAME = "Local\\VoiceType_ShowHub"

MODE_LABELS = [
    ("Hybrid (AR + Turbo — Best)", "hybrid"),
    ("arabic-ft-v3-int8 (Egyptian)", "arabic"),
    ("large-v3-turbo (EN/AR Fast)", "turbo"),
]

log = logging.getLogger("voicetype")


def setup_logging():
    h = logging.handlers.RotatingFileHandler(
        os.path.join(LOG_DIR, "voicetype.log"),
        maxBytes=1_000_000, backupCount=2, encoding="utf-8",
    )
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)


def message_box(text):
    user32.MessageBoxW(None, text, "VoiceType", 0x40)


def ensure_single_instance(start_minimized=False):
    mutex = kernel32.CreateMutexW(None, False, "Local\\VoiceType_SingleInstance")
    already = (ctypes.get_last_error() == 183)
    show_ev = kernel32.CreateEventW(None, False, False, SHOW_EVENT_NAME)
    if already:
        if not start_minimized and show_ev:
            kernel32.SetEvent(show_ev)
        sys.exit(0)
    return mutex, show_ev


# ---------------- Sound feedback ----------------
def _make_tone_wav(notes, volume=0.28, sr=22050):
    buf = io.BytesIO()
    samples = []
    for freq, dur in notes:
        n = int(sr * dur)
        fade = max(1, min(int(sr * 0.012), n // 2))
        for i in range(n):
            if freq <= 0:
                samples.append(0)
                continue
            env = 1.0
            if i < fade:
                env = i / fade
            elif i >= n - fade:
                env = (n - 1 - i) / fade
            val = math.sin(2.0 * math.pi * freq * (i / sr)) * volume * env
            samples.append(int(max(-1.0, min(1.0, val)) * 32767))
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buf.getvalue()


SOUNDS = {
    "start": _make_tone_wav([(523, 0.055), (784, 0.075)], volume=0.28),
    "stop": _make_tone_wav([(659, 0.05), (440, 0.065)], volume=0.22),
    "done": _make_tone_wav([(784, 0.055), (1046, 0.075)], volume=0.20),
    "error": _make_tone_wav([(280, 0.09), (0, 0.045), (210, 0.12)], volume=0.28),
}


def play_sound(name, enabled=True):
    if not enabled:
        return
    data = SOUNDS.get(name)
    if data:
        try:
            winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_ASYNC)
        except Exception:
            pass


# ---------------- Hotkey Thread ----------------
class HotkeyThread(threading.Thread):
    def __init__(self, events, initial_spec="Alt+Q"):
        super().__init__(daemon=True)
        self.events = events
        self.thread_id = None
        self.ok = False
        self.spec = initial_spec
        self.ready = threading.Event()
        self._cmd_lock = threading.Lock()
        self._pending_spec = None
        self._cmd_done = threading.Event()
        self._cmd_ok = False
        self._cmd_msg = ""
        self._enter_reg = False
        self._esc_reg = False
        self._want_enter = False
        self._want_esc = False

    def _register_main(self, spec):
        mods, vk, canonical = parse_hotkey(spec)
        if user32.RegisterHotKey(None, HOTKEY_ID, mods, vk):
            self.spec = canonical
            return True, canonical
        return False, f"{canonical} is already used by another program"

    def _sync_rec_keys(self):
        if self._want_enter and not self._enter_reg:
            if user32.RegisterHotKey(None, ENTER_ID, MOD_NOREPEAT, VK_RETURN):
                self._enter_reg = True
        elif not self._want_enter and self._enter_reg:
            user32.UnregisterHotKey(None, ENTER_ID)
            self._enter_reg = False
        if self._want_esc and not self._esc_reg:
            if user32.RegisterHotKey(None, ESC_ID, MOD_NOREPEAT, VK_ESCAPE):
                self._esc_reg = True
        elif not self._want_esc and self._esc_reg:
            user32.UnregisterHotKey(None, ESC_ID)
            self._esc_reg = False

    def run(self):
        self.thread_id = kernel32.GetCurrentThreadId()
        try:
            self.ok, _ = self._register_main(self.spec)
        except ValueError:
            self.ok = False
        self.ready.set()
        if not self.ok:
            return
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                if msg.wParam == HOTKEY_ID:
                    self.events.put(("hotkey",))
                elif msg.wParam == ENTER_ID:
                    self.events.put(("enter_key",))
                elif msg.wParam == ESC_ID:
                    self.events.put(("esc_key",))
            elif msg.message == WM_SET_REC_KEYS:
                self._sync_rec_keys()
            elif msg.message == WM_SET_HOTKEY:
                new_spec = self._pending_spec
                try:
                    if parse_hotkey(new_spec)[2].lower() == self.spec.lower():
                        self._cmd_ok, self._cmd_msg = True, self.spec
                    else:
                        user32.UnregisterHotKey(None, HOTKEY_ID)
                        ok, res = self._register_main(new_spec)
                        if not ok:
                            self._register_main(self.spec)
                        self._cmd_ok, self._cmd_msg = ok, res
                except Exception as e:
                    self._cmd_ok, self._cmd_msg = False, str(e)
                self._cmd_done.set()
        self._want_enter = False
        self._want_esc = False
        self._sync_rec_keys()
        user32.UnregisterHotKey(None, HOTKEY_ID)

    def set_recording_keys(self, enter_enabled, esc_enabled):
        self._want_enter = bool(enter_enabled)
        self._want_esc = bool(esc_enabled)
        if self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_SET_REC_KEYS, 0, 0)

    def set_hotkey(self, new_spec):
        with self._cmd_lock:
            self._pending_spec = new_spec
            self._cmd_done.clear()
            if not self.thread_id:
                return False, "Hotkey thread not running"
            user32.PostThreadMessageW(self.thread_id, WM_SET_HOTKEY, 0, 0)
            if not self._cmd_done.wait(3.0):
                return False, "Timed out updating hotkey"
            return self._cmd_ok, self._cmd_msg

    def stop(self):
        if self.ok and self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)


# ---------------- Recorder ----------------
class Recorder:
    def __init__(self, cfg, events):
        self.cfg, self.events = cfg, events
        self.stream = None
        self.lock = threading.Lock()
        self.current_level = 0.0
        self.max_peak = 0.0
        self.started_at = 0.0

    def start(self):
        self.chunks, self.noise = [], []
        self.threshold = None
        self.speech_seconds = self.silence_run = 0.0
        self.speech_started = self.stop_sent = False
        self.current_level = 0.0
        self.max_peak = 0.0
        self.started_at = time.monotonic()
        self.stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=1600,
                                     device=self.cfg.get("mic_device"), callback=self._callback)
        self.stream.start()

    def _callback(self, indata, frames, time_info, status):
        try:
            block = indata[:, 0].copy()
            with self.lock:
                self.chunks.append(block)
            dur = frames / SAMPLE_RATE
            rms = float(np.sqrt(np.mean(block * block)) + 1e-12)
            peak = float(np.max(np.abs(block)))
            if peak > self.max_peak:
                self.max_peak = peak
            ref = max((self.threshold * 4.5) if self.threshold else 0.016, 0.016)
            self.current_level = min(1.0, max(0.0, (rms / ref) ** 0.62))
            elapsed = time.monotonic() - self.started_at
            if self.threshold is None:
                self.noise.append(rms)
                if elapsed >= 0.3:
                    thr = float(np.median(self.noise)) * self.cfg["silence_multiplier"]
                    self.threshold = min(max(thr, self.cfg["silence_rms_min"]), self.cfg["silence_rms_max"])
                return
            if rms > self.threshold:
                self.speech_seconds += dur
                self.silence_run = 0.0
                if self.speech_seconds >= 0.2:
                    self.speech_started = True
            else:
                self.silence_run += dur
            if self.stop_sent:
                return
            reason = None
            if self.speech_started and self.silence_run >= self.cfg["silence_stop_seconds"]:
                reason = "silence"
            elif not self.speech_started and elapsed >= self.cfg["no_speech_timeout_seconds"]:
                reason = "no_speech"
            elif elapsed >= self.cfg["max_record_seconds"]:
                reason = "max_length"
            if reason:
                self.stop_sent = True
                self.events.put(("auto_stop", reason))
        except Exception:
            log.exception("audio callback error")

    def snapshot(self, max_seconds=15.0):
        with self.lock:
            if not self.chunks:
                return None
            audio = np.concatenate(self.chunks)
        max_samples = int(max_seconds * SAMPLE_RATE)
        if len(audio) > max_samples:
            audio = audio[-max_samples:]
        return audio.astype(np.float32)

    def stop(self):
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        with self.lock:
            audio = np.concatenate(self.chunks) if self.chunks else np.zeros(0, dtype=np.float32)
        return audio, self.speech_started, self.speech_seconds, self.max_peak


# ---------------- Paste ----------------
def wait_modifiers_released(timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN)):
            return
        time.sleep(0.02)


def paste_text(text, restore):
    old = None
    if restore:
        try:
            old = pyperclip.paste()
        except Exception:
            old = None
    pyperclip.copy(text)
    time.sleep(0.05)
    wait_modifiers_released()
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_V, 0, 0, 0)
    user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
    if restore and old is not None:
        time.sleep(0.4)
        try:
            pyperclip.copy(old)
        except Exception:
            pass


def make_icon_image():
    ico_path = os.path.join(APP_DIR, "voicetype.ico")
    if os.path.exists(ico_path):
        try:
            return Image.open(ico_path).convert("RGBA").resize((64, 64), Image.LANCZOS)
        except Exception:
            pass
    s = 4
    sz = 64 * s
    img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((6, 6, sz - 6, sz - 6), radius=60, fill=(24, 23, 20, 255), outline=(120, 114, 102, 255), width=8)
    d.ellipse((43 * s, 13 * s, 51 * s, 21 * s), fill=(184, 50, 39, 255))
    return img.resize((64, 64), Image.LANCZOS)


# ---------------- App ----------------
class App:
    def __init__(self, start_minimized=False, show_event=None):
        self.start_minimized = start_minimized
        self.show_event = show_event
        self.cfg = load_config()
        self.events = queue.Queue()
        self.closing = False
        self.state = "idle"
        self.worker = None
        self.worker_ready = False
        self.worker_mode = None
        self.idle_deadline = None
        self.recorder = None
        self.audio_path = None
        self.preview_path = None
        self.preview_busy = False
        self.last_preview_t = 0.0
        self.preview_text = ""
        self.t_phase = 0.0
        self.last_tick_t = 0.0
        self.last_text = ""
        self.hide_notice_at = None

        self.overlay_proc = None
        self.hub_proc = None

    def _py_exe(self):
        return os.path.join(os.path.dirname(sys.executable), "python.exe")

    # --- Native 32-bit Per-Pixel Alpha Overlay subprocess ---
    def start_overlay(self):
        errlog = open(os.path.join(LOG_DIR, "overlay_stderr.log"), "a", encoding="utf-8")
        try:
            self.overlay_proc = subprocess.Popen(
                [self._py_exe(), os.path.join(APP_DIR, "overlay_native.py")],
                cwd=APP_DIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errlog,
                text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=CREATE_NO_WINDOW,
            )
        finally:
            errlog.close()
        threading.Thread(target=self._read_overlay, args=(self.overlay_proc,), daemon=True).start()

    def _read_overlay(self, proc):
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            ev = obj.get("event")
            if ev == "stop":
                self.events.put(("finish_click",))
            elif ev == "cancel":
                self.events.put(("cancel_click",))
            elif ev == "settings":
                self.events.put(("open_hub",))
            elif ev == "ready":
                log.info("overlay ready (Native 32-bit Layered)")

    def ov_send(self, payload):
        proc = self.overlay_proc
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()
        except Exception:
            pass

    def ov_show(self, mode="recording", status="Recording", timer="0:00", preview="", theme=None):
        self.hide_notice_at = None
        self.ov_send({
            "cmd": "show",
            "theme": theme or self.cfg.get("theme", DEFAULT_THEME),
            "mode": mode,
            "status": status,
            "timer": timer,
            "preview": preview,
        })

    def ov_notice(self, status, color="#2C5E48", check=True, duration_s=1.0):
        self.ov_send({
            "cmd": "notice",
            "theme": self.cfg.get("theme", DEFAULT_THEME),
            "status": status,
            "color": color,
            "check": bool(check),
        })
        self.hide_notice_at = time.monotonic() + duration_s

    def ov_hide(self):
        self.hide_notice_at = None
        self.ov_send({"cmd": "hide"})

    # --- WebView2 Hub subprocess ---
    def open_hub(self):
        if self.hub_proc is not None and self.hub_proc.poll() is None:
            return
        errlog = open(os.path.join(LOG_DIR, "hub_stderr.log"), "a", encoding="utf-8")
        try:
            self.hub_proc = subprocess.Popen(
                [self._py_exe(), os.path.join(APP_DIR, "hub_webview.py")],
                cwd=APP_DIR, stdout=subprocess.PIPE, stderr=errlog,
                text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=CREATE_NO_WINDOW,
            )
        finally:
            errlog.close()
        threading.Thread(target=self._read_hub, args=(self.hub_proc,), daemon=True).start()
        log.info("hub opened (WebView2)")

    def _read_hub(self, proc):
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            self.events.put(("hub", obj))

    def _watch_show_event(self):
        while not self.closing and self.show_event:
            if kernel32.WaitForSingleObject(self.show_event, 250) == 0:
                self.events.put(("open_hub",))

    # --- Whisper worker subprocess ---
    def ensure_worker(self):
        if self.worker is not None and self.worker.poll() is None:
            self.idle_deadline = None
            return
        self.spawn_worker()

    def spawn_worker(self):
        errlog = open(os.path.join(LOG_DIR, "worker_stderr.log"), "a", encoding="utf-8")
        try:
            self.worker = subprocess.Popen(
                [self._py_exe(), os.path.join(APP_DIR, "worker.py")],
                cwd=APP_DIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errlog,
                text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=CREATE_NO_WINDOW,
            )
        finally:
            errlog.close()
        self.worker_ready = False
        self.worker_mode = None
        self.preview_busy = False
        self.idle_deadline = None
        threading.Thread(target=self._read_worker, args=(self.worker,), daemon=True).start()
        log.info("worker spawned")

    def _read_worker(self, proc):
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            self.events.put(("worker", proc, obj))
        self.events.put(("worker_eof", proc))

    def send_to_worker(self, line):
        if self.worker is None or self.worker.poll() is not None:
            return
        try:
            self.worker.stdin.write(line + "\n")
            self.worker.stdin.flush()
        except Exception:
            log.exception("failed to write to worker")

    def arm_idle_timer(self):
        idle_s = float(self.cfg.get("worker_idle_seconds", 30))
        if idle_s <= 0:
            self.end_worker(graceful=True)
        elif self.worker is not None:
            self.idle_deadline = time.monotonic() + idle_s

    @staticmethod
    def _rm(path):
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    def cleanup_audio(self):
        self._rm(self.audio_path)
        self.audio_path = None
        self._rm(self.preview_path)
        self.preview_path = None
        self.preview_busy = False

    def end_worker(self, kill=False, graceful=False):
        proc, self.worker, self.worker_ready = self.worker, None, False
        self.worker_mode = None
        self.idle_deadline = None
        if proc is not None:
            if graceful and proc.poll() is None:
                try:
                    proc.stdin.write("EXIT\n")
                    proc.stdin.flush()
                except Exception:
                    pass
            elif kill:
                try:
                    proc.kill()
                except Exception:
                    pass
            threading.Thread(target=self._reap, args=(proc,), daemon=True).start()
            log.info("worker released (VRAM back to 0)")
        self.cleanup_audio()

    @staticmethod
    def _reap(proc):
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    # --- Dictation flow ---
    def start_dictation(self):
        if self.state != "idle":
            return
        try:
            self.cfg = load_config()
        except Exception:
            log.exception("config reload failed")
        try:
            self.ensure_worker()
            self.recorder = Recorder(self.cfg, self.events)
            self.recorder.start()
        except Exception:
            log.exception("failed to start dictation")
            self.fail("Mic error")
            return
        self.state, self.t_phase = "recording", time.monotonic()
        self.last_tick_t = 0.0
        self.last_preview_t = 0.0
        self.preview_text = ""
        self.hotkey.set_recording_keys(
            self.cfg.get("enter_stops_recording", True),
            self.cfg.get("esc_cancels_recording", True),
        )
        play_sound("start", self.cfg.get("sound_feedback", True))
        self.ov_show(mode="recording", status="Recording", timer="0:00", preview="")
        log.info("dictation started (warm=%s, mode=%s, theme=%s)",
                 self.worker_ready, self.cfg.get("model_mode", "hybrid"), self.cfg.get("theme", DEFAULT_THEME))

    def maybe_send_preview(self, now):
        if not self.cfg.get("live_preview", True):
            return
        if not self.worker_ready or self.preview_busy or self.recorder is None:
            return
        if not self.recorder.speech_started:
            return
        interval = float(self.cfg.get("live_preview_interval_seconds", 0.7))
        if now - self.last_preview_t < interval:
            return
        snap = self.recorder.snapshot(max_seconds=15.0)
        if snap is None or len(snap) < int(0.5 * SAMPLE_RATE):
            return
        self.preview_path = os.path.join(TMP_DIR, f"prev_{int(now * 1000)}.npy")
        np.save(self.preview_path, snap)
        self.preview_busy = True
        self.last_preview_t = now
        self.send_to_worker("PREVIEW " + self.preview_path)

    def cancel_recording(self, reason="button"):
        if self.state != "recording" or self.recorder is None:
            return
        self.hotkey.set_recording_keys(False, False)
        self.recorder.stop()
        self.recorder = None
        self.send_to_worker("CANCEL")
        self.state = "idle"
        self.arm_idle_timer()
        play_sound("stop", self.cfg.get("sound_feedback", True))
        t = get_theme(self.cfg.get("theme", DEFAULT_THEME))
        self.ov_notice("Cancelled", color=t["muted"], check=False, duration_s=0.8)
        log.info("recording cancelled (%s)", reason)

    def finish_recording(self, reason):
        self.hotkey.set_recording_keys(False, False)
        audio, speech, speech_s, max_peak = self.recorder.stop()
        self.recorder = None
        t = get_theme(self.cfg.get("theme", DEFAULT_THEME))
        log.info("recording stopped (%s): %.1fs audio, %.1fs speech, peak=%.5f",
                 reason, len(audio) / SAMPLE_RATE, speech_s, max_peak)
        if max_peak < 0.0001:
            self.send_to_worker("CANCEL")
            self.state = "idle"
            self.arm_idle_timer()
            play_sound("error", self.cfg.get("sound_feedback", True))
            self.ov_notice("No mic signal", color=t["error"], check=False, duration_s=2.4)
            return
        if not speech or speech_s < self.cfg["min_speech_seconds"]:
            self.send_to_worker("CANCEL")
            self.state = "idle"
            self.arm_idle_timer()
            play_sound("stop", self.cfg.get("sound_feedback", True))
            self.ov_notice("No speech", color=t["muted"], check=False, duration_s=1.0)
            return
        self.audio_path = os.path.join(TMP_DIR, f"rec_{int(time.time() * 1000)}.npy")
        np.save(self.audio_path, audio.astype(np.float32))
        self.send_to_worker(self.audio_path)
        self.state, self.t_phase = "transcribing", time.monotonic()
        label = "Finalizing" if self.worker_ready else "Loading models"
        self.ov_show(mode="finalizing", status=label, preview=self.preview_text)

    def _clean_text(self, raw):
        text = raw or ""
        if self.cfg.get("remove_fillers", True):
            text = remove_filler_words(text, self.cfg.get("filler_words", []))
        return apply_replacements(text, self.cfg.get("replacements", {}))

    def deliver(self, obj):
        self.cleanup_audio()
        text = self._clean_text(obj.get("text", ""))
        t = get_theme(self.cfg.get("theme", DEFAULT_THEME))
        log.info("transcribed [%s] in %ss, lang=%s, gain=%sx (peak=%s), chars=%d",
                 obj.get("mode"), obj.get("transcribe_seconds"), obj.get("language"),
                 obj.get("gain"), obj.get("raw_peak"), len(text))
        self.state = "idle"
        self.arm_idle_timer()
        if not text:
            self.ov_notice("No speech", color=t["muted"], check=False, duration_s=1.0)
            return
        self.last_text = text
        if self.cfg.get("add_trailing_space", True):
            text += " "
        try:
            paste_text(text, self.cfg.get("restore_clipboard", True))
            play_sound("done", self.cfg.get("sound_feedback", True))
            self.ov_notice("Inserted", color=t["success"], check=True, duration_s=0.9)
        except Exception:
            log.exception("paste failed")
            play_sound("error", self.cfg.get("sound_feedback", True))
            self.ov_notice("Copy from tray", color=t["error"], check=False, duration_s=2.2)

    def copy_last(self):
        t = get_theme(self.cfg.get("theme", DEFAULT_THEME))
        if not self.last_text:
            self.ov_notice("Nothing yet", color=t["muted"], check=False, duration_s=1.0)
            return
        pyperclip.copy(self.last_text)
        self.ov_notice("Copied", color=t["success"], check=True, duration_s=0.9)

    def preview_theme(self, theme_id, mode="expanded"):
        if self.state != "idle":
            return
        if mode == "notice":
            t = get_theme(theme_id)
            self.ov_send({"cmd": "notice", "theme": theme_id, "status": "Inserted", "color": t["success"], "check": True})
        else:
            prev = "يا مساء الخير، النهارده محتاجين نمانج الـ project ونركز على الـ sustainability" if mode == "expanded" else ""
            self.ov_show(mode="recording", status="Recording", timer="0:14", theme=theme_id, preview=prev)
            self.ov_send({"cmd": "tick", "level": 0.68, "timer": "0:14", "theme": theme_id})
        self.hide_notice_at = time.monotonic() + 3.0

    def switch_mode(self, mode):
        try:
            cfg = load_config()
            cfg["model_mode"] = mode
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            self.cfg = cfg
        except Exception:
            log.exception("failed to switch mode")
            return
        if self.state == "idle" and self.worker is not None:
            self.end_worker(graceful=True)
        t = get_theme(self.cfg.get("theme", DEFAULT_THEME))
        self.ov_notice(f"Engine: {mode}", color=t["success"], check=True, duration_s=1.2)
        log.info("switched engine mode to %s", mode)

    def reload_settings(self):
        old_mode = self.cfg.get("model_mode", "hybrid")
        try:
            new_cfg = load_config()
        except Exception:
            log.exception("failed to reload config")
            return
        ok, res = self.hotkey.set_hotkey(new_cfg.get("hotkey", self.hotkey.spec))
        if ok:
            self.icon.title = f"VoiceType – {res}"
        self.cfg = new_cfg
        if new_cfg.get("model_mode", "hybrid") != old_mode and self.state == "idle" and self.worker is not None:
            self.end_worker(graceful=True)
        t = get_theme(self.cfg.get("theme", DEFAULT_THEME))
        self.ov_notice("Settings saved", color=t["success"], check=True, duration_s=1.0)
        log.info("settings reloaded: theme=%s, hotkey=%s, mode=%s",
                 new_cfg.get("theme"), self.hotkey.spec, new_cfg.get("model_mode"))

    def free_vram_now(self):
        if self.state != "idle":
            return
        t = get_theme(self.cfg.get("theme", DEFAULT_THEME))
        if self.worker is not None:
            self.end_worker(graceful=True)
            self.ov_notice("VRAM freed", color=t["success"], check=True, duration_s=1.0)
        else:
            self.ov_notice("Already free", color=t["muted"], check=False, duration_s=0.9)

    def fail(self, msg):
        self.hotkey.set_recording_keys(False, False)
        if self.recorder is not None:
            try:
                self.recorder.stop()
            except Exception:
                pass
            self.recorder = None
        self.end_worker(kill=True)
        self.state = "idle"
        play_sound("error", self.cfg.get("sound_feedback", True))
        t = get_theme(self.cfg.get("theme", DEFAULT_THEME))
        self.ov_notice(msg, color=t["error"], check=False, duration_s=2.4)

    def handle(self, ev):
        kind = ev[0]
        if kind == "exit":
            self.shutdown()
        elif kind == "copy_last":
            self.copy_last()
        elif kind == "free_vram":
            self.free_vram_now()
        elif kind == "open_hub":
            self.open_hub()
        elif kind == "start_now":
            self.start_dictation()
        elif kind == "switch_mode":
            self.switch_mode(ev[1])
        elif kind == "hub":
            cmd = ev[1].get("cmd")
            if cmd == "reload_settings":
                self.reload_settings()
            elif cmd == "preview_theme":
                self.preview_theme(ev[1].get("theme", DEFAULT_THEME), ev[1].get("mode", "expanded"))
            elif cmd == "start_now":
                self.start_dictation()
            elif cmd == "free_vram":
                self.free_vram_now()
        elif kind == "finish_click":
            if self.state == "recording":
                self.finish_recording("button")
        elif kind == "enter_key":
            if self.state == "recording":
                self.finish_recording("enter")
        elif kind == "cancel_click":
            self.cancel_recording("button")
        elif kind == "esc_key":
            if self.state == "recording":
                self.cancel_recording("esc")
        elif kind == "hotkey":
            if self.state == "idle":
                self.start_dictation()
            elif self.state == "recording":
                self.finish_recording("hotkey")
        elif kind == "auto_stop":
            if self.state == "recording":
                self.finish_recording(ev[1])
        elif kind in ("worker", "worker_eof"):
            if ev[1] is not self.worker:
                return
            if kind == "worker_eof":
                if self.state != "idle":
                    log.error("worker exited unexpectedly (see worker_stderr.log)")
                    self.fail("Engine stopped")
                else:
                    self.worker, self.worker_ready, self.idle_deadline = None, False, None
                return
            obj = ev[2]
            status = obj.get("status")
            if status == "ready":
                self.worker_ready = True
                self.worker_mode = obj.get("mode")
                log.info("model(s) loaded [mode=%s] in %ss", self.worker_mode, obj.get("load_seconds"))
                if self.state == "transcribing":
                    self.ov_show(mode="finalizing", status="Finalizing", preview=self.preview_text)
            elif status == "preview":
                self._rm(self.preview_path)
                self.preview_path = None
                self.preview_busy = False
                if self.state == "recording":
                    txt = self._clean_text(obj.get("text", ""))
                    if txt:
                        self.preview_text = txt
                        secs = int(max(0, time.monotonic() - self.t_phase))
                        self.ov_send({
                            "cmd": "tick",
                            "level": self.recorder.current_level if self.recorder else 0.0,
                            "timer": f"{secs // 60}:{secs % 60:02d}",
                            "preview": txt,
                        })
            elif status == "done":
                self.deliver(obj)
            elif status == "error":
                log.error("worker error: %s", obj)
                if obj.get("stage") == "load":
                    self.fail("Load error")
                else:
                    self.cleanup_audio()
                    self.state = "idle"
                    self.arm_idle_timer()
                    play_sound("error", self.cfg.get("sound_feedback", True))
                    t = get_theme(self.cfg.get("theme", DEFAULT_THEME))
                    self.ov_notice("Error — see log", color=t["error"], check=False, duration_s=2.4)

    def shutdown(self):
        self.closing = True
        self.last_text = ""
        log.info("shutting down")
        if self.recorder is not None:
            try:
                self.recorder.stop()
            except Exception:
                pass
        self.end_worker(kill=True)
        for p in (self.overlay_proc, self.hub_proc):
            if p is not None and p.poll() is None:
                try:
                    p.kill()
                except Exception:
                    pass
        self.hotkey.stop()
        try:
            self.icon.stop()
        except Exception:
            pass

    def run(self):
        self.start_overlay()

        hk_spec = self.cfg.get("hotkey", "Alt+Q")
        self.hotkey = HotkeyThread(self.events, initial_spec=hk_spec)
        self.hotkey.start()
        self.hotkey.ready.wait(5)
        if not self.hotkey.ok:
            log.error("Hotkey %s unavailable, falling back to Alt+Q", hk_spec)
            self.hotkey = HotkeyThread(self.events, initial_spec="Alt+Q")
            self.hotkey.start()
            self.hotkey.ready.wait(5)
            if not self.hotkey.ok:
                message_box(f"{hk_spec} is already used by another program.")
                self.shutdown()
                return

        def _make_mode_item(label, mkey):
            def _action():
                self.events.put(("switch_mode", mkey))

            def _checked(item):
                return (self.cfg.get("model_mode", "hybrid")) == mkey

            return pystray.MenuItem(label, _action, checked=_checked, radio=True)

        mode_items = [_make_mode_item(lbl, mk) for lbl, mk in MODE_LABELS]
        self.icon = pystray.Icon("VoiceType", make_icon_image(), f"VoiceType – {self.hotkey.spec}", menu=pystray.Menu(
            pystray.MenuItem("Open VoiceType", lambda: self.events.put(("open_hub",)), default=True),
            pystray.MenuItem("Engine Mode", pystray.Menu(*mode_items)),
            pystray.MenuItem("Copy last dictation", lambda: self.events.put(("copy_last",))),
            pystray.MenuItem("Free VRAM now", lambda: self.events.put(("free_vram",))),
            pystray.MenuItem("Open log", lambda: os.startfile(os.path.join(LOG_DIR, "voicetype.log"))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit", lambda: self.events.put(("exit",))),
        ))
        threading.Thread(target=self.icon.run, daemon=True).start()
        if self.show_event:
            threading.Thread(target=self._watch_show_event, daemon=True).start()

        log.info("VoiceType v1.2.0 started (mode=%s, theme=%s, hotkey=%s, minimized=%s)",
                 self.cfg.get("model_mode", "hybrid"), self.cfg.get("theme", DEFAULT_THEME),
                 self.hotkey.spec, self.start_minimized)
        if not self.start_minimized:
            self.open_hub()

        while not self.closing:
            try:
                while True:
                    self.handle(self.events.get_nowait())
                    if self.closing:
                        return
            except queue.Empty:
                pass
            now = time.monotonic()
            if self.state == "recording" and self.recorder is not None:
                self.maybe_send_preview(now)
                if now - self.last_tick_t >= 0.045:
                    self.last_tick_t = now
                    secs = int(max(0, now - self.t_phase))
                    self.ov_send({
                        "cmd": "tick",
                        "level": round(self.recorder.current_level, 3),
                        "timer": f"{secs // 60}:{secs % 60:02d}",
                    })
            if self.hide_notice_at is not None and now >= self.hide_notice_at and self.state == "idle":
                self.ov_hide()
            if self.state == "transcribing" and now - self.t_phase > self.cfg["worker_timeout_seconds"]:
                log.error("worker timeout")
                self.fail("Timeout")
            if self.state == "idle" and self.worker is not None and self.idle_deadline is not None and now >= self.idle_deadline:
                log.info("worker idle timeout reached (%ss), releasing VRAM", self.cfg.get("worker_idle_seconds", 30))
                self.end_worker(graceful=True)
            time.sleep(0.025)


def main():
    start_minimized = "--minimized" in sys.argv
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("abdoelnajar.VoiceType.Desktop")
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    setup_logging()
    _mutex, show_ev = ensure_single_instance(start_minimized=start_minimized)  # noqa: F841
    try:
        App(start_minimized=start_minimized, show_event=show_ev).run()
    except Exception:
        log.exception("fatal error")
        message_box("VoiceType crashed. See logs\\voicetype.log")


if __name__ == "__main__":
    main()
