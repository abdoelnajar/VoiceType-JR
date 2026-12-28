"""Isolated WebView2 host for VoiceType Hub (Light Braun + Dark Fluent Studio).
Runs ONLY while the Hub window is open; closing frees 100% of WebView2 RAM immediately
while dictation & the native 32-bit layered overlay stay alive in the tray."""
import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import webbrowser

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)
from common import ROOT, CONFIG_PATH, LOG_DIR, load_config  # noqa: E402
from hotkeys import test_hotkey_free, is_autostart_enabled, set_autostart  # noqa: E402

import sounddevice as sd  # noqa: E402
import webview  # noqa: E402

dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.LoadImageW.restype = wt.HANDLE
user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t

WM_SETICON = 0x0080
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010


def _apply_taskbar_icon(form, hwnd):
    ico_path = os.path.join(APP_DIR, "voicetype.ico")
    if not os.path.exists(ico_path):
        return
    try:
        import System
        from System.Drawing import Icon as NetIcon

        def _set_net_icon():
            form.Icon = NetIcon(ico_path)
            form.ShowInTaskbar = True

        form.Invoke(System.Action(_set_net_icon))
    except Exception:
        pass
    try:
        h_big = user32.LoadImageW(None, ico_path, IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
        h_sm = user32.LoadImageW(None, ico_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        if h_big:
            user32.SendMessageW(hwnd, WM_SETICON, 1, h_big)
        if h_sm:
            user32.SendMessageW(hwnd, WM_SETICON, 0, h_sm)
    except Exception:
        pass


def _emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


class HubAPI:
    def __init__(self, get_window):
        self._get_window = get_window

    def init_data(self):
        cfg = load_config()
        mics = []
        try:
            for idx, dev in enumerate(sd.query_devices()):
                if dev["max_input_channels"] > 0:
                    host = sd.query_hostapis(dev["hostapi"])["name"]
                    if "MME" in host or "DirectSound" in host:
                        mics.append({"index": idx, "name": dev["name"], "host": host})
        except Exception:
            pass
        return {"cfg": cfg, "autostart": is_autostart_enabled(), "mics": mics}

    def test_hotkey(self, spec):
        cfg = load_config()
        ok, msg = test_hotkey_free(spec, current_spec=cfg.get("hotkey"))
        if ok:
            return {"ok": True, "label": msg}
        return {"ok": False, "error": msg}

    def save(self, payload):
        cur = load_config()
        ok, hk_or_err = test_hotkey_free(payload.get("hotkey", ""), current_spec=cur.get("hotkey"))
        if not ok:
            return {"ok": False, "error": hk_or_err}
        mode = payload.get("model_mode", "hybrid")
        model_dir = "models\\large-v3-turbo" if mode == "turbo" else "models\\arabic-ft-v3-ct2-int8"
        compute_type = "int8_float16" if mode == "turbo" else "int8"

        new_cfg = dict(cur)
        new_cfg.update({
            "theme": payload.get("theme", "titanium"),
            "app_appearance": payload.get("app_appearance", "dark"),
            "hotkey": hk_or_err,
            "model_mode": mode,
            "model_dir": model_dir,
            "compute_type": compute_type,
            "mic_device": payload.get("mic_device"),
            "silence_stop_seconds": max(1.5, min(180.0, float(payload.get("silence_stop_seconds", 20)))),
            "no_speech_timeout_seconds": max(8, int(float(payload.get("silence_stop_seconds", 20)))),
            "worker_idle_seconds": max(0.0, min(600.0, float(payload.get("worker_idle_seconds", 30)))),
            "enter_stops_recording": bool(payload.get("enter_stops_recording", True)),
            "esc_cancels_recording": bool(payload.get("esc_cancels_recording", True)),
            "live_preview": bool(payload.get("live_preview", True)),
            "sound_feedback": bool(payload.get("sound_feedback", True)),
            "remove_fillers": bool(payload.get("remove_fillers", True)),
            "restore_clipboard": bool(payload.get("restore_clipboard", True)),
            "add_trailing_space": bool(payload.get("add_trailing_space", True)),
            "replacements": payload.get("replacements", {}),
        })
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(new_cfg, f, ensure_ascii=False, indent=2)

        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        set_autostart(
            bool(payload.get("autostart", False)),
            pyw,
            os.path.join(ROOT, "app", "voicetype.py"),
            os.path.join(ROOT, "app"),
            os.path.join(ROOT, "app", "voicetype.ico"),
        )
        _emit({"cmd": "reload_settings"})
        return {"ok": True}

    def set_appearance(self, mode):
        try:
            cfg = load_config()
            cfg["app_appearance"] = "light" if mode == "light" else "dark"
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        return {"ok": True}

    def preview_theme(self, theme_id, mode="expanded"):
        _emit({"cmd": "preview_theme", "theme": theme_id, "mode": mode})

    def start_now(self):
        _emit({"cmd": "start_now"})

    def free_vram(self):
        _emit({"cmd": "free_vram"})

    def open_github(self):
        cfg = load_config()
        webbrowser.open(cfg.get("github_url", "https://github.com/abdoelnajar/VoiceType-JR"))

    def open_folder(self):
        os.startfile(ROOT)

    def open_log(self):
        p = os.path.join(LOG_DIR, "voicetype.log")
        if os.path.exists(p):
            os.startfile(p)

    def minimize(self):
        w = self._get_window()
        if w:
            w.minimize()

    def hide(self):
        w = self._get_window()
        if w:
            w.destroy()


def main():
    # Give VoiceType its own Windows 11 AppUserModelID so Taskbar shows VoiceType's icon, not Python's
    try:
        shell32.SetCurrentProcessExplicitAppUserModelID("abdoelnajar.VoiceType.Desktop")
    except Exception:
        pass
    cfg = load_config()
    is_light = cfg.get("app_appearance", "dark") == "light"
    win_ref = [None]
    api = HubAPI(lambda: win_ref[0])
    html_path = os.path.join(APP_DIR, "hub.html")
    win = webview.create_window(
        "VoiceType",
        url=html_path,
        js_api=api,
        width=980,
        height=660,
        min_size=(900, 610),
        frameless=True,
        easy_drag=False,
        background_color="#F5F2EB" if is_light else "#17181B",
    )
    win_ref[0] = win

    def on_loaded():
        # Apply true Windows 11 rounded corners + native elevation shadow + real VoiceType taskbar icon!
        try:
            h = int(win.native.Handle.ToInt64())
            pref = ctypes.c_int(2)  # DWMWCP_ROUND
            dwmapi.DwmSetWindowAttribute(h, 33, ctypes.byref(pref), ctypes.sizeof(pref))
            _apply_taskbar_icon(win.native, h)
        except Exception:
            pass

    win.events.loaded += on_loaded
    webview.start(gui="edgechromium", debug=False)


if __name__ == "__main__":
    main()

