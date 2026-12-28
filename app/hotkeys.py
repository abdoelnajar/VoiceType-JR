"""Hotkey parsing, Win32 validation, and Windows startup helpers (shared by app + settings)."""
import ctypes
import ctypes.wintypes as wt
import os

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

VK_MAP = {
    "SPACE": 0x20,
    "ENTER": 0x0D,
    "TAB": 0x09,
    "ESC": 0x1B,
    "BACKTICK": 0xC0,
    "`": 0xC0,
    "~": 0xC0,
    "MINUS": 0xBD,
    "-": 0xBD,
    "EQUALS": 0xBB,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    "\\": 0xDC,
    "SCROLLLOCK": 0x91,
    "PAUSE": 0x13,
    "INSERT": 0x2D,
    "CAPSLOCK": 0x14,
}
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    VK_MAP[_c] = ord(_c)
for _n in range(1, 13):
    VK_MAP[f"F{_n}"] = 0x6F + _n

DISPLAY_KEY = {
    0xC0: "`",
    0xBD: "-",
    0xBB: "=",
    0xDB: "[",
    0xDD: "]",
    0xBA: ";",
    0xDE: "'",
    0xBC: ",",
    0xBE: ".",
    0xBF: "/",
    0xDC: "\\",
    0x20: "Space",
    0x91: "ScrollLock",
    0x13: "Pause",
    0x2D: "Insert",
    0x14: "CapsLock",
}

KEYSYM_TO_NAME = {
    "space": "Space",
    "grave": "`",
    "asciitilde": "`",
    "minus": "-",
    "equal": "=",
    "bracketleft": "[",
    "bracketright": "]",
    "semicolon": ";",
    "apostrophe": "'",
    "comma": ",",
    "period": ".",
    "slash": "/",
    "backslash": "\\",
    "scroll_lock": "ScrollLock",
    "pause": "Pause",
    "insert": "Insert",
    "caps_lock": "CapsLock",
}

MOD_ONLY_KEYSYMS = {
    "control_l", "control_r", "alt_l", "alt_r", "shift_l", "shift_r",
    "super_l", "super_r", "win_l", "win_r", "meta_l", "meta_r",
}


def parse_hotkey(spec):
    """Parse 'Alt+`', 'Ctrl+Shift+Space', 'F8' -> (mods_with_norepeat, vk, canonical_label)."""
    if not spec or not isinstance(spec, str):
        raise ValueError("Empty hotkey")
    parts = [p.strip() for p in spec.split("+") if p.strip()]
    if not parts:
        raise ValueError("Empty hotkey")
    mods = 0
    mod_labels = []
    vk = None
    key_label = None
    for p in parts:
        up = p.upper()
        if up in ("CTRL", "CONTROL"):
            if not (mods & MOD_CONTROL):
                mods |= MOD_CONTROL
                mod_labels.append("Ctrl")
        elif up == "ALT":
            if not (mods & MOD_ALT):
                mods |= MOD_ALT
                mod_labels.append("Alt")
        elif up == "SHIFT":
            if not (mods & MOD_SHIFT):
                mods |= MOD_SHIFT
                mod_labels.append("Shift")
        elif up in ("WIN", "SUPER", "META"):
            if not (mods & MOD_WIN):
                mods |= MOD_WIN
                mod_labels.append("Win")
        else:
            if up not in VK_MAP:
                raise ValueError(f"Unsupported key: {p}")
            vk = VK_MAP[up]
            key_label = DISPLAY_KEY.get(vk, up if len(up) == 1 or up.startswith("F") else p)
    if vk is None:
        raise ValueError("Hotkey needs a main key (e.g. Q, `, Space, F8)")
    return mods | MOD_NOREPEAT, vk, "+".join(mod_labels + [key_label])


def event_to_hotkey_spec(tk_event):
    """Convert a Tkinter <KeyPress> event into a canonical hotkey string or None if modifier-only."""
    ks = (tk_event.keysym or "").lower()
    if not ks or ks in MOD_ONLY_KEYSYMS:
        return None
    if ks == "escape":
        return "__CANCEL__"
    if ks in ("return", "kp_enter"):
        return None

    mods = []
    state = tk_event.state
    if state & 0x0004:
        mods.append("Ctrl")
    if state & 0x0008 or state & 0x20000:
        mods.append("Alt")
    if state & 0x0001:
        mods.append("Shift")

    # Map key using keycode first for physical reliability (works even when Arabic layout is active!)
    kc = getattr(tk_event, "keycode", 0)
    key_name = None
    if 0x41 <= kc <= 0x5A:
        key_name = chr(kc)
    elif 0x30 <= kc <= 0x39:
        key_name = chr(kc)
    elif 0x70 <= kc <= 0x7B:
        key_name = f"F{kc - 0x6F}"
    elif kc in DISPLAY_KEY:
        key_name = DISPLAY_KEY[kc]
    elif ks in KEYSYM_TO_NAME:
        key_name = KEYSYM_TO_NAME[ks]
    elif ks.upper() in VK_MAP:
        key_name = ks.upper()

    if not key_name:
        return None
    # Require a modifier unless it's a safe standalone function/special key.
    standalone_ok = key_name.startswith("F") or key_name in ("ScrollLock", "Pause", "Insert")
    if not mods and not standalone_ok:
        return None
    return "+".join(mods + [key_name])


def test_hotkey_free(spec, current_spec=None):
    """Test if Windows lets us register spec right now. Returns (ok, canonical_or_error)."""
    try:
        mods, vk, canonical = parse_hotkey(spec)
    except ValueError as e:
        return False, str(e)
    if current_spec:
        try:
            if parse_hotkey(current_spec)[2].lower() == canonical.lower():
                return True, canonical
        except ValueError:
            pass
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
    user32.RegisterHotKey.restype = wt.BOOL
    user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
    test_id = 0xB0FE
    ok = bool(user32.RegisterHotKey(None, test_id, mods, vk))
    if ok:
        user32.UnregisterHotKey(None, test_id)
        return True, canonical
    return False, f"{canonical} is already used by another program"


def startup_shortcut_path():
    appdata = os.environ.get("APPDATA", "")
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup", "VoiceType.lnk")


def is_autostart_enabled():
    return os.path.isfile(startup_shortcut_path())


def set_autostart(enabled, target_pyw, script_path, work_dir, icon_path=None):
    """Create or remove the optional per-user Startup shortcut (passes --minimized so Hub stays hidden)."""
    lnk = startup_shortcut_path()
    if not enabled:
        if os.path.isfile(lnk):
            try:
                os.remove(lnk)
            except OSError:
                pass
        return
    import subprocess
    icon_line = f'$s.IconLocation = "{icon_path}";' if icon_path and os.path.isfile(icon_path) else ""
    ps = (
        f'$ws = New-Object -ComObject WScript.Shell; '
        f'$s = $ws.CreateShortcut("{lnk}"); '
        f'$s.TargetPath = "{target_pyw}"; '
        f'$s.Arguments = \'"{script_path}" --minimized\'; '
        f'$s.WorkingDirectory = "{work_dir}"; '
        f'$s.Description = "VoiceType - offline dictation (starts in tray)"; '
        f'{icon_line} '
        f'$s.Save()'
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000, check=False)
