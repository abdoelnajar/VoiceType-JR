"""True 32-bit per-pixel alpha floating overlay for VoiceType on Windows 11.
Uses Win32 WS_EX_LAYERED + UpdateLayeredWindow (ULW_ALPHA) with 2x supersampled RGBA rendering:
  - ZERO opaque rectangular box, ZERO hard corners, ZERO WinForms/WebView2 glitches
  - Real anti-aliased rounded pill corners, real Gaussian shadows & luminous glows
  - Millimeter-exact implementations of all 5 pinned designs:
      1. titanium (Titanium Rounded - Default)
      2. retro    (1978 Analog Tape Deck)
      3. obsidian (Dynamic Island Obsidian)
      4. aurora   (Frosted Glass Aurora)
      5. amber    (Minimal Tactile Amber)
  - Tasteful Settings gear button + Stop + Cancel on every design, smooth drag, double-click reset
  - WS_EX_NOACTIVATE so clicking/dragging NEVER steals keyboard focus from the active editor.
"""
import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import queue
import sys
import threading
import time

import arabic_reshaper
from bidi.algorithm import get_display
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

APP_DIR = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(APP_DIR, "fonts")

# Make process PerMonitorV2 DPI aware so coordinates & sizing are razor sharp at 125%/150%
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = wt.HWND(-1)
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010

WM_DESTROY = 0x0002
WM_TIMER = 0x0113
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_MOUSELEAVE = 0x02A3
WM_MOUSEACTIVATE = 0x0021
WM_SETCURSOR = 0x0020
MA_NOACTIVATE = 3
CS_DBLCLKS = 0x0008

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
DIB_RGB_COLORS = 0
IDC_ARROW = 32512
IDC_HAND = 32649
TME_LEAVE = 0x00000002


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_byte), ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte), ("AlphaFormat", ctypes.c_byte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("dwFlags", wt.DWORD), ("hwndTrack", wt.HWND), ("dwHoverTime", wt.DWORD)]


user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wt.ATOM
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
]
user32.CreateWindowExW.restype = wt.HWND
user32.UpdateLayeredWindow.argtypes = [
    wt.HWND, wt.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
    wt.HDC, ctypes.POINTER(POINT), wt.COLORREF, ctypes.POINTER(BLENDFUNCTION), wt.DWORD,
]
user32.UpdateLayeredWindow.restype = wt.BOOL
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.SetCapture.argtypes = [wt.HWND]
user32.ReleaseCapture.argtypes = []
user32.LoadCursorW.argtypes = [wt.HINSTANCE, wt.LPCWSTR]
user32.LoadCursorW.restype = wt.HANDLE
user32.SetCursor.argtypes = [wt.HANDLE]
user32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DestroyWindow.argtypes = [wt.HWND]
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE

try:
    user32.GetDpiForSystem.restype = wt.UINT
    SYS_DPI = user32.GetDpiForSystem() or 96
except Exception:
    SYS_DPI = 96
DPI_SCALE = max(1.0, SYS_DPI / 96.0)


def _emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


# ---------------- Font & Arabic BiDi Helpers ----------------
_FONT_CACHE = {}


def get_font(family, weight, px):
    key = (family, weight, int(round(px)))
    f = _FONT_CACHE.get(key)
    if f is not None:
        return f
    fname = {
        ("sans", 400): "IBMPlexSans-400.ttf",
        ("sans", 500): "IBMPlexSans-500.ttf",
        ("sans", 600): "IBMPlexSans-600.ttf",
        ("arabic", 400): "IBMPlexSansArabic-400.ttf",
        ("arabic", 500): "IBMPlexSansArabic-500.ttf",
        ("arabic", 600): "IBMPlexSansArabic-600.ttf",
        ("mono", 600): "IBMPlexMono-600.ttf",
        ("mono", 700): "IBMPlexMono-700.ttf",
    }.get((family, weight), "IBMPlexSans-500.ttf")
    p = os.path.join(FONT_DIR, fname)
    if not os.path.exists(p):
        p = r"C:\Windows\Fonts\segoeui.ttf"
    f = ImageFont.truetype(p, max(8, int(round(px))))
    _FONT_CACHE[key] = f
    return f


def shape_bidi(text):
    if not text:
        return ""
    try:
        has_ar = any("\u0600" <= ch <= "\u06FF" or "\u0750" <= ch <= "\u077F" for ch in text)
        reshaped = arabic_reshaper.reshape(text) if has_ar else text
        return get_display(reshaped, base_dir="R" if has_ar else "L")
    except Exception:
        return text


def wrap_bidi_lines(text, font, max_w, max_lines=3):
    """Wrap logical text cleanly onto lines, then apply Arabic reshaping + BiDi per line."""
    words = text.strip().split()
    if not words:
        return []
    lines = []
    cur = []
    for w in words:
        cand = " ".join(cur + [w])
        vis = shape_bidi(cand)
        if cur and font.getlength(vis) > max_w:
            lines.append(" ".join(cur))
            cur = [w]
            if len(lines) >= max_lines:
                break
        else:
            cur.append(w)
    if cur and len(lines) < max_lines:
        lines.append(" ".join(cur))
    if len(lines) > max_lines:
        lines = lines[:max_lines]
    return [shape_bidi(ln) for ln in lines]


# ---------------- Vector & Material Drawing Primitives ----------------
def vgrad(w, h, top_rgba, bot_rgba):
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    for c in range(4):
        arr[:, :, c] = np.clip(top_rgba[c] * (1.0 - t) + bot_rgba[c] * t, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def hgrad(w, h, left_rgba, right_rgba):
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    t = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    for c in range(4):
        arr[:, :, c] = np.clip(left_rgba[c] * (1.0 - t) + right_rgba[c] * t, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def rounded_mask(w, h, r):
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255)
    return m


def add_drop_shadow(canvas, box, radius, color=(0, 0, 0, 125), offset=(0, 8), blur=18):
    w, h = canvas.size
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    x0, y0, x1, y1 = box
    ox, oy = offset
    ImageDraw.Draw(sh).rounded_rectangle((x0 + ox, y0 + oy, x1 + ox, y1 + oy), radius=radius, fill=color)
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    return Image.alpha_composite(canvas, sh)


def add_glow(canvas, box, radius, color, blur=20):
    w, h = canvas.size
    g = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(g).rounded_rectangle(box, radius=radius, fill=color)
    g = g.filter(ImageFilter.GaussianBlur(blur))
    return Image.alpha_composite(canvas, g)


def paste_rounded_grad(canvas, box, radius, top_c, bot_c, border_c=None, border_w=2, inner_top_hl=None):
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    bw, bh = x1 - x0, y1 - y0
    if bw <= 0 or bh <= 0:
        return
    grad = vgrad(bw, bh, top_c, bot_c)
    mask = rounded_mask(bw, bh, int(round(radius)))
    canvas.paste(grad, (x0, y0), mask)
    d = ImageDraw.Draw(canvas)
    if inner_top_hl:
        d.rounded_rectangle((x0 + border_w, y0 + border_w, x1 - border_w, y1 - border_w),
                            radius=max(1, int(round(radius - border_w))), outline=inner_top_hl, width=max(1, border_w // 2))
    if border_c and border_w > 0:
        d.rounded_rectangle((x0, y0, x1 - 1, y1 - 1), radius=int(round(radius)), outline=border_c, width=border_w)


def draw_gear(draw, cx, cy, r_outer, color, stroke_w=2.4):
    """Crisp minimalist 8-tooth hardware Settings gear icon."""
    r_inner = r_outer * 0.42
    r_mid = r_outer * 0.72
    # Teeth
    for i in range(8):
        ang = i * (math.pi / 4.0)
        x1 = cx + math.cos(ang) * (r_mid * 0.92)
        y1 = cy + math.sin(ang) * (r_mid * 0.92)
        x2 = cx + math.cos(ang) * r_outer
        y2 = cy + math.sin(ang) * r_outer
        draw.line((x1, y1, x2, y2), fill=color, width=max(2, int(round(stroke_w * 1.15))))
    # Outer ring
    draw.ellipse((cx - r_mid, cy - r_mid, cx + r_mid, cy + r_mid), outline=color, width=max(2, int(round(stroke_w))))
    # Center hole
    draw.ellipse((cx - r_inner * 0.85, cy - r_inner * 0.85, cx + r_inner * 0.85, cy + r_inner * 0.85),
                 outline=color, width=max(1, int(round(stroke_w * 0.85))))


def draw_x_icon(draw, cx, cy, half, color, width=2.5):
    w = max(2, int(round(width)))
    draw.line((cx - half, cy - half, cx + half, cy + half), fill=color, width=w)
    draw.line((cx + half, cy - half, cx - half, cy + half), fill=color, width=w)


def draw_check(draw, cx, cy, sz, color, width=3.2):
    w = max(2, int(round(width)))
    pts = [(cx - sz * 0.48, cy + sz * 0.04), (cx - sz * 0.12, cy + sz * 0.40), (cx + sz * 0.52, cy - sz * 0.36)]
    draw.line(pts, fill=color, width=w, joint="curve")


def draw_walnut_panel(w, h):
    """Realistic procedural oiled walnut woodgrain texture."""
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    x = np.linspace(0, 1, w, dtype=np.float32)[None, :]
    # Horizontal curved bevel shading across walnut cheek width
    cyl = np.sin(x * math.pi)
    base_r = 66 + 64 * cyl
    base_g = 40 + 44 * cyl
    base_b = 24 + 27 * cyl
    # Organic vertical woodgrain fibers
    grain = (
        0.5 * np.sin(x * 26.0 + np.sin(y * 7.0) * 1.8)
        + 0.3 * np.sin(x * 58.0 + y * 3.0)
        + 0.2 * np.sin(y * 42.0)
    )
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[:, :, 0] = np.clip(base_r + grain * 14, 28, 165).astype(np.uint8)
    arr[:, :, 1] = np.clip(base_g + grain * 9, 16, 112).astype(np.uint8)
    arr[:, :, 2] = np.clip(base_b + grain * 5, 10, 72).astype(np.uint8)
    arr[:, :, 3] = 255
    return Image.fromarray(arr, "RGBA")


def draw_brass_screw(draw, cx, cy, r):
    draw.ellipse((cx - r - 1, cy - r - 1, cx + r + 1, cy + r + 1), fill=(22, 14, 8, 220))
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(176, 145, 92, 255), outline=(105, 82, 46, 255), width=1)
    # Specular highlight top-left
    hr = r * 0.45
    draw.ellipse((cx - r * 0.65, cy - r * 0.65, cx - r * 0.65 + hr * 1.4, cy - r * 0.65 + hr * 1.4), fill=(235, 212, 160, 210))
    # Diagonal screwdriver slot
    dx = r * 0.62
    draw.line((cx - dx, cy + dx * 0.55, cx + dx, cy - dx * 0.55), fill=(52, 38, 18, 235), width=max(2, int(round(r * 0.24))))


# ---------------- 5 Theme Renderers (2x Supersampled) ----------------
class OverlayRenderer:
    def __init__(self):
        self._walnut_cache = {}
        self.hit_rects = {}  # logical-pixel (in physical screen coords) button hit rects

    def _get_walnut(self, w, h):
        k = (w, h)
        if k not in self._walnut_cache:
            self._walnut_cache[k] = draw_walnut_panel(w, h)
        return self._walnut_cache[k]

    def render(self, state):
        """Render at 2x DPI supersampling, then LANCZOS-downsample to exact physical pixels.
        Returns (PIL.Image RGBA at physical pixels, hit_rects dict in physical pixels)."""
        S = 2.0 * DPI_SCALE  # supersampled scale factor
        theme = state["theme"]
        mode = state["mode"]
        if mode == "notice":
            img, hits = self._render_notice(state, S)
        elif theme == "retro":
            img, hits = self._render_retro(state, S)
        elif theme == "obsidian":
            img, hits = self._render_obsidian(state, S)
        elif theme == "aurora":
            img, hits = self._render_aurora(state, S)
        elif theme == "amber":
            img, hits = self._render_amber(state, S)
        else:
            img, hits = self._render_titanium(state, S)

        # Downsample 2x -> 1x physical pixels with LANCZOS for buttery smooth anti-aliasing
        phys_w = max(2, int(round(img.width / 2.0)))
        phys_h = max(2, int(round(img.height / 2.0)))
        out = img.resize((phys_w, phys_h), Image.LANCZOS)
        phys_hits = {
            k: (int(v[0] / 2.0), int(v[1] / 2.0), int(v[2] / 2.0), int(v[3] / 2.0))
            for k, v in hits.items()
        }
        return out, phys_hits

    # ---------- 1. TITANIUM ROUNDED (Default) ----------
    def _render_titanium(self, st, S):
        pad = int(26 * S)
        preview = (st["preview"] or "").strip()
        expanded = bool(preview)
        bw = int((524 if expanded else 468) * S)
        hdr_h = int(58 * S)
        f_ar = get_font("arabic", 400, 15.5 * S)
        lines = wrap_bidi_lines(preview, f_ar, bw - int(48 * S), max_lines=3) if expanded else []
        line_h = int(27 * S)
        drawer_h = (int(28 * S) + len(lines) * line_h) if lines else 0
        bh = hdr_h + drawer_h
        rad = int((22 if expanded else 29) * S)

        cw, ch = bw + pad * 2, bh + pad * 2
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        box = (pad, pad, pad + bw, pad + bh)
        img = add_drop_shadow(img, box, rad, color=(0, 0, 0, 138), offset=(0, int(9 * S)), blur=int(18 * S))
        paste_rounded_grad(img, box, rad, (30, 28, 25, 252), (20, 19, 17, 252),
                           border_c=(78, 73, 64, 245), border_w=max(2, int(1.4 * S)),
                           inner_top_hl=(243, 239, 230, 26))
        d = ImageDraw.Draw(img)
        cy = pad + hdr_h // 2

        # Recording dot
        is_rec = st["mode"] == "recording"
        pulse = 0.62 + 0.38 * (0.5 + 0.5 * math.sin(st["phase"] * 1.1)) if is_rec else 1.0
        dot_c = (196, 54, 43, int(255 * pulse)) if is_rec else (196, 139, 59, 255)
        dr = int(4.8 * S)
        dx = pad + int(22 * S)
        d.ellipse((dx - dr, cy - dr, dx + dr, cy + dr), fill=dot_c)

        # Status & timer
        f_st = get_font("sans", 500, 14.5 * S)
        f_tm = get_font("sans", 400, 14 * S)
        tx = dx + int(15 * S)
        d.text((tx, cy), st["status"], font=f_st, fill=(243, 239, 230, 255), anchor="lm")
        if is_rec:
            tw = f_st.getlength(st["status"])
            d.text((tx + tw + int(10 * S), cy), st["timer"], font=f_tm, fill=(144, 138, 127, 255), anchor="lm")

        # 19 crisp vertical tapered waveform bars
        if is_rec:
            n = 19
            bar_w = max(2, int(2.0 * S))
            gap = int(5.4 * S)
            total_w = (n - 1) * gap
            bx0 = pad + int((256 if expanded else 228) * S) - total_w // 2
            half = (n - 1) / 2.0
            for i in range(n):
                dist = abs(i - half) / half
                env = 1.0 - dist * 0.66
                shimmer = 0.14 + 0.08 * math.sin(st["phase"] * 1.5 + i * 0.72)
                val = max(shimmer, min(1.0, st["level"] * env * (0.76 + 0.30 * math.sin(st["phase"] * 2.2 + i * 0.85))))
                h_bar = max(int(4.5 * S), int(val * 31 * S))
                bx = bx0 + i * gap
                col = (243, 239, 230, 250) if (dist < 0.52 and val > 0.24) else (106, 100, 90, 235)
                d.rounded_rectangle((bx - bar_w // 2, cy - h_bar // 2, bx + bar_w // 2, cy + h_bar // 2),
                                    radius=bar_w // 2, fill=col)

        # Right controls: Ivory Stop key + Settings gear + X
        hits = {}
        x_end = pad + bw - int(18 * S)
        # Cancel X
        cx_x = x_end - int(8 * S)
        if st["hover"] == "cancel":
            d.ellipse((cx_x - int(13 * S), cy - int(13 * S), cx_x + int(13 * S), cy + int(13 * S)), fill=(46, 43, 38, 220))
        draw_x_icon(d, cx_x, cy, int(5.2 * S), (243, 239, 230, 255) if st["hover"] == "cancel" else (154, 147, 134, 240), width=1.8 * S)
        hits["cancel"] = (cx_x - int(14 * S), cy - int(14 * S), cx_x + int(14 * S), cy + int(14 * S))

        # Settings gear
        gx = cx_x - int(29 * S)
        if st["hover"] == "settings":
            d.ellipse((gx - int(13 * S), cy - int(13 * S), gx + int(13 * S), cy + int(13 * S)), fill=(46, 43, 38, 220))
        draw_gear(d, gx, cy, int(7.2 * S), (243, 239, 230, 255) if st["hover"] == "settings" else (150, 143, 130, 230), stroke_w=1.5 * S)
        hits["settings"] = (gx - int(14 * S), cy - int(14 * S), gx + int(14 * S), cy + int(14 * S))

        # Stop button
        if is_rec:
            sw, sh_b = int(36 * S), int(34 * S)
            sx1 = gx - int(19 * S)
            sx0 = sx1 - sw
            sy0, sy1 = cy - sh_b // 2, cy + sh_b // 2
            btn_fill = (255, 253, 248, 255) if st["hover"] == "stop" else (243, 239, 230, 255)
            d.rounded_rectangle((sx0, sy0, sx1, sy1), radius=int(10 * S), fill=btn_fill)
            sq = int(5.5 * S)
            scx = (sx0 + sx1) // 2
            d.rounded_rectangle((scx - sq, cy - sq, scx + sq, cy + sq), radius=int(2.2 * S), fill=(24, 23, 20, 255))
            hits["stop"] = (sx0, sy0, sx1, sy1)

        # Expanded live transcript
        if lines:
            dy = pad + hdr_h
            d.line((pad + int(18 * S), dy, pad + bw - int(18 * S), dy), fill=(48, 45, 40, 255), width=max(1, int(1 * S)))
            ty = dy + int(14 * S)
            rx = pad + bw - int(22 * S)
            for ln in lines:
                d.text((rx, ty), ln, font=f_ar, fill=(243, 239, 230, 255), anchor="ra")
                ty += line_h

        return img, hits

    # ---------- 2. 1978 ANALOG TAPE DECK (Museum Retro) ----------
    def _render_retro(self, st, S):
        pad = int(26 * S)
        preview = (st["preview"] or "").strip()
        expanded = bool(preview)
        bw = int(508 * S)
        top_h = int(76 * S)
        wal_w = int(25 * S)
        rad = int(11 * S)
        f_ar = get_font("arabic", 400, 15.5 * S)
        lines = wrap_bidi_lines(preview, f_ar, bw - wal_w * 2 - int(58 * S), max_lines=3) if expanded else []
        line_h = int(27 * S)
        bot_h = (int(38 * S) + len(lines) * line_h) if lines else 0
        gap_decks = int(4 * S) if lines else 0
        total_h = top_h + gap_decks + bot_h

        cw, ch = bw + pad * 2, total_h + pad * 2
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

        def draw_deck_body(y_top, h_deck):
            nonlocal img
            box = (pad, y_top, pad + bw, y_top + h_deck)
            img = add_drop_shadow(img, box, rad, color=(0, 0, 0, 140), offset=(0, int(9 * S)), blur=int(18 * S))
            # Brushed gunmetal faceplate
            paste_rounded_grad(img, box, rad, (62, 60, 55, 255), (27, 26, 23, 255),
                               border_c=(84, 79, 70, 245), border_w=max(2, int(1.3 * S)),
                               inner_top_hl=(255, 255, 255, 32))
            # Walnut cheeks clipped cleanly onto rounded deck corners (preserving opaque gunmetal center!)
            deck_mask = rounded_mask(bw, h_deck, rad)
            wal_l = self._get_walnut(wal_w, h_deck)
            wal_r = self._get_walnut(wal_w, h_deck)
            wl_layer = Image.new("RGBA", (bw, h_deck), (0, 0, 0, 0))
            wl_layer.paste(wal_l, (0, 0))
            wl_layer.paste(wal_r, (bw - wal_w, 0))
            # Multiply walnut layer alpha by deck_mask so outer corners stay smoothly rounded, then alpha_composite!
            w_arr = np.array(wl_layer)
            m_arr = np.array(deck_mask, dtype=np.uint16)
            w_arr[:, :, 3] = ((w_arr[:, :, 3].astype(np.uint16) * m_arr + 127) // 255).astype(np.uint8)
            img.alpha_composite(Image.fromarray(w_arr, "RGBA"), dest=(pad, y_top))

            d2 = ImageDraw.Draw(img)
            # Crisp dark seam between walnut and gunmetal
            d2.line((pad + wal_w, y_top + int(2 * S), pad + wal_w, y_top + h_deck - int(2 * S)), fill=(20, 18, 15, 255), width=max(2, int(1.5 * S)))
            d2.line((pad + bw - wal_w, y_top + int(2 * S), pad + bw - wal_w, y_top + h_deck - int(2 * S)), fill=(20, 18, 15, 255), width=max(2, int(1.5 * S)))
            # Outer crisp rim
            d2.rounded_rectangle((pad, y_top, pad + bw - 1, y_top + h_deck - 1), radius=rad, outline=(74, 68, 59, 230), width=max(2, int(1.2 * S)))
            # 4 slotted brass screws
            sr = int(4.4 * S)
            for sx in (pad + wal_w // 2, pad + bw - wal_w // 2):
                draw_brass_screw(d2, sx, y_top + int(15 * S), sr)
                draw_brass_screw(d2, sx, y_top + h_deck - int(15 * S), sr)

        draw_deck_body(pad, top_h)
        d = ImageDraw.Draw(img)
        cy = pad + top_h // 2 + int(2 * S)

        # Engraved "VoiceType" micro-label centered at top chamfer
        f_eng = get_font("sans", 600, 8.2 * S)
        d.text((pad + bw // 2, pad + int(6 * S)), "VoiceType", font=f_eng, fill=(18, 17, 14, 155), anchor="mm")

        # Left ruby jewel indicator in recessed bezel
        is_rec = st["mode"] == "recording"
        pulse = 0.65 + 0.35 * (0.5 + 0.5 * math.sin(st["phase"] * 1.1)) if is_rec else 1.0
        jx = pad + wal_w + int(22 * S)
        jr_out = int(7.5 * S)
        jr_in = int(5.0 * S)
        d.ellipse((jx - jr_out, cy - jr_out, jx + jr_out, cy + jr_out), fill=(20, 19, 16, 255), outline=(68, 64, 56, 255), width=max(1, int(1 * S)))
        d.ellipse((jx - jr_in, cy - jr_in, jx + jr_in, cy + jr_in), fill=(175, 36, 28, int(255 * pulse)) if is_rec else (196, 139, 59, 255))
        d.ellipse((jx - jr_in * 0.55, cy - jr_in * 0.55, jx - jr_in * 0.1, cy - jr_in * 0.1), fill=(255, 195, 185, 140))

        # Mechanical cylindrical drum counter (0:14)
        digits = st["timer"].rjust(4, "0")
        dx0 = jx + int(17 * S)
        drum_w, sep_w, drum_h = int(15 * S), int(8 * S), int(24 * S)
        dgap = int(2 * S)
        total_dw = sum(sep_w if ch == ":" else drum_w for ch in digits) + dgap * (len(digits) - 1) + int(8 * S)
        well_box = (dx0, cy - drum_h // 2 - int(4 * S), dx0 + total_dw, cy + drum_h // 2 + int(4 * S))
        d.rounded_rectangle(well_box, radius=int(4 * S), fill=(18, 17, 15, 255), outline=(78, 73, 64, 255), width=max(1, int(1.3 * S)))
        f_drum = get_font("mono", 700, 13.5 * S)
        cx_d = dx0 + int(4 * S)
        for ch_d in digits:
            w_d = sep_w if ch_d == ":" else drum_w
            dy0 = cy - drum_h // 2
            # Cylindrical cream drum gradient
            drum_img = vgrad(w_d, drum_h, (190, 182, 164, 255), (242, 236, 222, 255))
            # Slightly darker bottom cylinder curve
            d_arr = np.array(drum_img)
            h_mid = drum_h // 2
            t_b = np.linspace(0, 1, drum_h - h_mid, dtype=np.float32)[:, None]
            d_arr[h_mid:, :, 0] = np.clip(244 * (1 - t_b) + 158 * t_b, 0, 255)
            d_arr[h_mid:, :, 1] = np.clip(238 * (1 - t_b) + 150 * t_b, 0, 255)
            d_arr[h_mid:, :, 2] = np.clip(224 * (1 - t_b) + 132 * t_b, 0, 255)
            img.paste(Image.fromarray(d_arr, "RGBA"), (cx_d, dy0), rounded_mask(w_d, drum_h, int(2 * S)))
            d.text((cx_d + w_d // 2, cy), ch_d, font=f_drum, fill=(28, 25, 20, 255), anchor="mm")
            cx_d += w_d + dgap

        # Center Analog Cream VU Meter (148 x 50)
        vu_w, vu_h = int(148 * S), int(50 * S)
        vx0 = pad + bw // 2 - vu_w // 2 - int(10 * S)
        vy0 = cy - vu_h // 2
        vx1, vy1 = vx0 + vu_w, vy0 + vu_h
        vu_rad = int(5 * S)
        # Bezel shadow & cream face
        paste_rounded_grad(img, (vx0, vy0, vx1, vy1), vu_rad, (238, 230, 208, 255), (230, 219, 192, 255),
                           border_c=(92, 85, 72, 255), border_w=max(2, int(1.5 * S)))
        # Inner top curved glass vignette shadow
        top_sh = vgrad(vu_w - 4, int(11 * S), (45, 36, 22, 72), (45, 36, 22, 0))
        img.alpha_composite(top_sh, dest=(vx0 + 2, vy0 + 2))

        # VU Arc, tick marks, crisp non-overlapping scale labels
        piv_x = (vx0 + vx1) // 2
        piv_y = vy1 + int(5 * S)
        arc_r = int(35 * S)
        for i in range(44):
            a0 = math.radians(-48 + i * (96 / 44.0) - 90)
            a1 = math.radians(-48 + (i + 1) * (96 / 44.0) - 90)
            is_red = i >= 32
            col = (188, 48, 38, 255) if is_red else (42, 38, 32, 240)
            w_arc = max(2, int((2.0 if is_red else 1.0) * S))
            d.line((piv_x + math.cos(a0) * arc_r, piv_y + math.sin(a0) * arc_r,
                    piv_x + math.cos(a1) * arc_r, piv_y + math.sin(a1) * arc_r), fill=col, width=w_arc)
        for i in range(17):
            ang = math.radians(-48 + i * (96 / 16.0) - 90)
            is_red = i >= 12
            is_maj = i in (0, 5, 8, 12, 16)
            r_out = arc_r
            r_in = arc_r - int((4.6 if is_maj else 2.5) * S)
            col = (188, 48, 38, 255) if is_red else (42, 38, 32, 235)
            d.line((piv_x + math.cos(ang) * r_out, piv_y + math.sin(ang) * r_out,
                    piv_x + math.cos(ang) * r_in, piv_y + math.sin(ang) * r_in),
                   fill=col, width=max(1, int((1.2 if is_maj else 0.8) * S)))

        f_vu = get_font("sans", 600, 7.6 * S)
        lbl_r = arc_r + int(7.8 * S)
        for deg, txt, col in [(-47, "-20", (42, 38, 32, 255)), (-21, "-10", (42, 38, 32, 255)),
                              (-1, "-5", (42, 38, 32, 255)), (22, "0", (42, 38, 32, 255)),
                              (46, "+3", (188, 48, 38, 255))]:
            ang = math.radians(deg - 90)
            d.text((piv_x + math.cos(ang) * lbl_r, piv_y + math.sin(ang) * lbl_r), txt, font=f_vu, fill=col, anchor="mm")
        d.text((piv_x, vy0 + int(28 * S)), "dB", font=get_font("sans", 600, 8.2 * S), fill=(68, 62, 52, 255), anchor="mm")

        # Live pivoting VU needle (starts from pivot cap center inside window so it never pokes below vy1)
        wobble = 0.04 * math.sin(st["phase"] * 2.1) if is_rec else 0.0
        eff = max(0.06, min(0.96, (st["level"] + wobble) if is_rec else 0.12))
        n_ang = math.radians((-44 + eff * 88) - 90)
        n_start = int(9 * S)
        n_len = arc_r + int(4 * S)
        d.line((piv_x + math.cos(n_ang) * n_start, piv_y + math.sin(n_ang) * n_start,
                piv_x + math.cos(n_ang) * n_len, piv_y + math.sin(n_ang) * n_len),
               fill=(192, 42, 32, 255), width=max(2, int(1.6 * S)))
        # Pivot cover semicircle
        pr_cap = int(12 * S)
        d.pieslice((piv_x - pr_cap, vy1 - pr_cap, piv_x + pr_cap, vy1 + pr_cap), 180, 360, fill=(38, 35, 31, 255))

        # Right hardware buttons: Terracotta Stop + dark circular Settings + dark circular X
        hits = {}
        x_r = pad + bw - wal_w - int(15 * S)
        # Cancel X circle
        r_sm = int(13.5 * S)
        cx_x = x_r - r_sm
        paste_rounded_grad(img, (cx_x - r_sm, cy - r_sm, cx_x + r_sm, cy + r_sm), r_sm,
                           (64, 60, 54, 255) if st["hover"] == "cancel" else (48, 46, 41, 255),
                           (30, 29, 26, 255), border_c=(20, 19, 16, 255), border_w=max(2, int(1.5 * S)),
                           inner_top_hl=(255, 255, 255, 26))
        draw_x_icon(d, cx_x, cy, int(4.6 * S), (242, 236, 224, 255), width=1.7 * S)
        hits["cancel"] = (cx_x - r_sm, cy - r_sm, cx_x + r_sm, cy + r_sm)

        # Settings gear circle
        gx = cx_x - int(32 * S)
        paste_rounded_grad(img, (gx - r_sm, cy - r_sm, gx + r_sm, cy + r_sm), r_sm,
                           (64, 60, 54, 255) if st["hover"] == "settings" else (48, 46, 41, 255),
                           (30, 29, 26, 255), border_c=(20, 19, 16, 255), border_w=max(2, int(1.5 * S)),
                           inner_top_hl=(255, 255, 255, 26))
        draw_gear(d, gx, cy, int(6.8 * S), (242, 236, 224, 255) if st["hover"] == "settings" else (210, 202, 188, 240), stroke_w=1.4 * S)
        hits["settings"] = (gx - r_sm, cy - r_sm, gx + r_sm, cy + r_sm)

        # Circular Terracotta Stop button
        if is_rec:
            r_st = int(17 * S)
            sx = gx - int(36 * S)
            d.ellipse((sx - r_st - int(2 * S), cy - r_st - int(2 * S), sx + r_st + int(2 * S), cy + r_st + int(2 * S)),
                      fill=(22, 20, 17, 255))
            top_btn = (238, 112, 74, 255) if st["hover"] == "stop" else (226, 98, 61, 255)
            bot_btn = (196, 70, 35, 255) if st["hover"] == "stop" else (178, 60, 28, 255)
            paste_rounded_grad(img, (sx - r_st, cy - r_st, sx + r_st, cy + r_st), r_st, top_btn, bot_btn,
                               border_c=(26, 22, 18, 255), border_w=max(2, int(1.4 * S)),
                               inner_top_hl=(255, 222, 195, 95))
            sq = int(5.4 * S)
            d.rounded_rectangle((sx - sq, cy - sq, sx + sq, cy + sq), radius=int(1.6 * S), fill=(248, 243, 234, 255))
            hits["stop"] = (sx - r_st, cy - r_st, sx + r_st, cy + r_st)

        # Lower matching walnut paper-tape transcript deck (EXACTLY like concept image!)
        if lines:
            y_bot = pad + top_h + gap_decks
            draw_deck_body(y_bot, bot_h)
            d = ImageDraw.Draw(img)
            px0 = pad + wal_w + int(16 * S)
            px1 = pad + bw - wal_w - int(16 * S)
            py0 = y_bot + int(12 * S)
            py1 = y_bot + bot_h - int(12 * S)
            paste_rounded_grad(img, (px0, py0, px1, py1), int(6 * S), (242, 235, 218, 255), (232, 222, 198, 255),
                               border_c=(92, 85, 70, 255), border_w=max(2, int(1.4 * S)))
            ty = py0 + int(9 * S)
            for ln in lines:
                d.text((px1 - int(16 * S), ty), ln, font=f_ar, fill=(28, 26, 22, 255), anchor="ra")
                ty += line_h

        return img, hits

    # ---------- 3. DYNAMIC ISLAND OBSIDIAN ----------
    def _render_obsidian(self, st, S):
        pad = int(28 * S)
        preview = (st["preview"] or "").strip()
        expanded = bool(preview)
        bw = int((520 if expanded else 468) * S)
        hdr_h = int(60 * S)
        f_ar = get_font("arabic", 400, 15.5 * S)
        lines = wrap_bidi_lines(preview, f_ar, bw - int(48 * S), max_lines=3) if expanded else []
        line_h = int(27 * S)
        drawer_h = (int(28 * S) + len(lines) * line_h) if lines else 0
        bh = hdr_h + drawer_h
        rad = int((22 if expanded else 30) * S)

        cw, ch = bw + pad * 2, bh + pad * 2
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        box = (pad, pad, pad + bw, pad + bh)
        # Subtle cyan bottom ambient glow + dark shadow
        img = add_glow(img, (pad + int(45 * S), pad + bh - int(10 * S), pad + bw - int(45 * S), pad + bh + int(2 * S)),
                       int(10 * S), (56, 189, 248, 52), blur=int(18 * S))
        img = add_drop_shadow(img, box, rad, color=(0, 0, 0, 155), offset=(0, int(10 * S)), blur=int(18 * S))
        paste_rounded_grad(img, box, rad, (26, 30, 38, 246), (14, 16, 22, 250),
                           border_c=(120, 134, 156, 105), border_w=max(2, int(1.3 * S)),
                           inner_top_hl=(255, 255, 255, 34))
        d = ImageDraw.Draw(img)
        cy = pad + hdr_h // 2

        # Glowing coral-red dot + stacked Listening / 0:08
        is_rec = st["mode"] == "recording"
        pulse = 0.65 + 0.35 * (0.5 + 0.5 * math.sin(st["phase"] * 1.1)) if is_rec else 1.0
        dx = pad + int(24 * S)
        dr = int(5.0 * S)
        dot_rgb = (239, 68, 68) if is_rec else (245, 158, 11)
        img = add_glow(img, (dx - dr * 2, cy - dr * 2, dx + dr * 2, cy + dr * 2), dr * 2, (*dot_rgb, int(115 * pulse)), blur=int(6 * S))
        d = ImageDraw.Draw(img)
        d.ellipse((dx - dr, cy - dr, dx + dr, cy + dr), fill=(*dot_rgb, int(255 * pulse)))

        lbl = "Listening" if (is_rec and st["status"] == "Recording") else st["status"]
        tx = dx + int(16 * S)
        d.text((tx, cy - int(7.5 * S)), lbl, font=get_font("sans", 600, 14 * S), fill=(248, 250, 252, 255), anchor="lm")
        if is_rec:
            d.text((tx, cy + int(9.5 * S)), st["timer"], font=get_font("sans", 400, 12 * S), fill=(142, 153, 168, 255), anchor="lm")

        # 11 bold glowing ice-cyan waveform bars (exact look of Obsidian Island!)
        if is_rec:
            n = 11
            bar_w = max(3, int(3.2 * S))
            gap = int(8.2 * S)
            total_w = (n - 1) * gap
            bx0 = pad + int((258 if expanded else 226) * S) - total_w // 2
            half = (n - 1) / 2.0
            glow_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_layer)
            bars_spec = []
            for i in range(n):
                dist = abs(i - half) / half
                env = 1.0 - dist * 0.62
                shimmer = 0.18 + 0.08 * math.sin(st["phase"] * 1.6 + i * 0.8)
                val = max(shimmer, min(1.0, st["level"] * env * (0.80 + 0.28 * math.sin(st["phase"] * 2.3 + i * 0.9))))
                hb = max(int(6 * S), int(val * 30 * S))
                bx = bx0 + i * gap
                bars_spec.append((bx, hb))
                gd.rounded_rectangle((bx - bar_w // 2, cy - hb // 2, bx + bar_w // 2, cy + hb // 2),
                                     radius=bar_w // 2, fill=(56, 189, 248, 165))
            glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(int(5 * S)))
            img = Image.alpha_composite(img, glow_layer)
            d = ImageDraw.Draw(img)
            for bx, hb in bars_spec:
                d.rounded_rectangle((bx - bar_w // 2, cy - hb // 2, bx + bar_w // 2, cy + hb // 2),
                                    radius=bar_w // 2, fill=(140, 224, 255, 255))

        # Right: Circular crimson Stop + circular dark Settings + circular dark X
        hits = {}
        r_sm = int(14 * S)
        cx_x = pad + bw - int(18 * S) - r_sm
        d.ellipse((cx_x - r_sm, cy - r_sm, cx_x + r_sm, cy + r_sm),
                  fill=(44, 50, 62, 235) if st["hover"] == "cancel" else (28, 32, 40, 225),
                  outline=(135, 148, 168, 110), width=max(1, int(1.1 * S)))
        draw_x_icon(d, cx_x, cy, int(4.8 * S), (240, 244, 248, 255), width=1.7 * S)
        hits["cancel"] = (cx_x - r_sm, cy - r_sm, cx_x + r_sm, cy + r_sm)

        gx = cx_x - int(34 * S)
        d.ellipse((gx - r_sm, cy - r_sm, gx + r_sm, cy + r_sm),
                  fill=(44, 50, 62, 235) if st["hover"] == "settings" else (28, 32, 40, 225),
                  outline=(135, 148, 168, 110), width=max(1, int(1.1 * S)))
        draw_gear(d, gx, cy, int(6.8 * S), (240, 244, 248, 255) if st["hover"] == "settings" else (180, 192, 208, 240), stroke_w=1.4 * S)
        hits["settings"] = (gx - r_sm, cy - r_sm, gx + r_sm, cy + r_sm)

        if is_rec:
            r_st = int(16.5 * S)
            sx = gx - int(36 * S)
            paste_rounded_grad(img, (sx - r_st, cy - r_st, sx + r_st, cy + r_st), r_st,
                               (246, 78, 86, 255) if st["hover"] == "stop" else (232, 62, 70, 255),
                               (192, 34, 42, 255))
            sq = int(5.4 * S)
            d.rounded_rectangle((sx - sq, cy - sq, sx + sq, cy + sq), radius=int(2.0 * S), fill=(255, 255, 255, 255))
            hits["stop"] = (sx - r_st, cy - r_st, sx + r_st, cy + r_st)

        if lines:
            dy = pad + hdr_h
            d.line((pad + int(16 * S), dy, pad + bw - int(16 * S), dy), fill=(52, 60, 74, 190), width=max(1, int(1 * S)))
            ty = dy + int(14 * S)
            rx = pad + bw - int(22 * S)
            for ln in lines:
                d.text((rx, ty), ln, font=f_ar, fill=(241, 245, 249, 255), anchor="ra")
                ty += line_h

        return img, hits

    # ---------- 4. FROSTED GLASS AURORA ----------
    def _render_aurora(self, st, S):
        pad = int(32 * S)
        preview = (st["preview"] or "").strip()
        expanded = bool(preview)
        bw = int((524 if expanded else 476) * S)
        hdr_h = int(62 * S)
        f_ar = get_font("arabic", 400, 15.5 * S)
        lines = wrap_bidi_lines(preview, f_ar, bw - int(48 * S), max_lines=3) if expanded else []
        line_h = int(27 * S)
        drawer_h = (int(34 * S) + len(lines) * line_h) if lines else 0
        bh = hdr_h + drawer_h
        rad = int((22 if expanded else 31) * S)

        cw, ch = bw + pad * 2, bh + pad * 2
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        box = (pad, pad, pad + bw, pad + bh)

        # Signature left-violet & right-cyan outer aurora aura in true 32-bit alpha!
        img = add_glow(img, (pad, pad + int(6 * S), pad + bw // 2, pad + hdr_h - int(4 * S)),
                       int(26 * S), (139, 92, 246, 85), blur=int(20 * S))
        img = add_glow(img, (pad + bw // 2, pad + int(6 * S), pad + bw, pad + hdr_h - int(4 * S)),
                       int(26 * S), (45, 212, 191, 82), blur=int(20 * S))
        img = add_drop_shadow(img, box, rad, color=(4, 8, 22, 130), offset=(0, int(10 * S)), blur=int(16 * S))

        # Frosted translucent indigo-slate base
        paste_rounded_grad(img, box, rad, (36, 44, 68, 226), (22, 28, 46, 234),
                           border_c=(175, 195, 255, 115), border_w=max(2, int(1.3 * S)),
                           inner_top_hl=(255, 255, 255, 48))

        # When expanded, render the nested inner frosted header pill just like the concept image!
        if expanded:
            paste_rounded_grad(img, (pad + int(2 * S), pad + int(2 * S), pad + bw - int(2 * S), pad + hdr_h),
                               int(28 * S), (42, 52, 78, 220), (26, 34, 54, 228),
                               border_c=(180, 200, 255, 95), border_w=max(1, int(1.1 * S)))

        d = ImageDraw.Draw(img)
        cy = pad + hdr_h // 2

        # Glowing cyan dot + stacked Listening / 0:12
        is_rec = st["mode"] == "recording"
        pulse = 0.65 + 0.35 * (0.5 + 0.5 * math.sin(st["phase"] * 1.1)) if is_rec else 1.0
        dx = pad + int(24 * S)
        dr = int(5.0 * S)
        dot_rgb = (56, 189, 248) if is_rec else (251, 191, 36)
        img = add_glow(img, (dx - dr * 2, cy - dr * 2, dx + dr * 2, cy + dr * 2), dr * 2, (*dot_rgb, int(140 * pulse)), blur=int(6 * S))
        d = ImageDraw.Draw(img)
        d.ellipse((dx - dr, cy - dr, dx + dr, cy + dr), fill=(*dot_rgb, int(255 * pulse)))

        lbl = "Listening" if (is_rec and st["status"] == "Recording") else st["status"]
        tx = dx + int(16 * S)
        d.text((tx, cy - int(7.5 * S)), lbl, font=get_font("sans", 600, 14 * S), fill=(248, 250, 252, 255), anchor="lm")
        if is_rec:
            d.text((tx, cy + int(9.5 * S)), st["timer"], font=get_font("sans", 400, 12 * S), fill=(158, 174, 196, 255), anchor="lm")

        # 23 dense violet -> sky -> mint glowing waveform bars
        if is_rec:
            n = 23
            bar_w = max(2, int(2.2 * S))
            gap = int(5.2 * S)
            total_w = (n - 1) * gap
            bx0 = pad + int((256 if expanded else 234) * S) - total_w // 2
            half = (n - 1) / 2.0
            glow_l = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_l)
            specs = []
            for i in range(n):
                t = i / (n - 1)
                dist = abs(i - half) / half
                env = 1.0 - dist * 0.65
                shimmer = 0.16 + 0.08 * math.sin(st["phase"] * 1.5 + i * 0.65)
                val = max(shimmer, min(1.0, st["level"] * env * (0.78 + 0.30 * math.sin(st["phase"] * 2.2 + i * 0.8))))
                hb = max(int(4 * S), int(val * 30 * S))
                bx = bx0 + i * gap
                if t < 0.5:
                    u = t * 2.0
                    c = (int(155 * (1 - u) + 56 * u), int(92 * (1 - u) + 189 * u), int(252 * (1 - u) + 248 * u))
                else:
                    u = (t - 0.5) * 2.0
                    c = (int(56 * (1 - u) + 45 * u), int(189 * (1 - u) + 212 * u), int(248 * (1 - u) + 191 * u))
                specs.append((bx, hb, c))
                gd.rounded_rectangle((bx - bar_w // 2, cy - hb // 2, bx + bar_w // 2, cy + hb // 2), radius=bar_w // 2, fill=(*c, 150))
            glow_l = glow_l.filter(ImageFilter.GaussianBlur(int(4 * S)))
            img = Image.alpha_composite(img, glow_l)
            d = ImageDraw.Draw(img)
            for bx, hb, c in specs:
                d.rounded_rectangle((bx - bar_w // 2, cy - hb // 2, bx + bar_w // 2, cy + hb // 2), radius=bar_w // 2, fill=(*c, 255))

        # Right: Frosted Glass Stop squircle + Settings gear + X
        hits = {}
        cx_x = pad + bw - int(24 * S)
        if st["hover"] == "cancel":
            d.ellipse((cx_x - int(13 * S), cy - int(13 * S), cx_x + int(13 * S), cy + int(13 * S)), fill=(255, 255, 255, 34))
        draw_x_icon(d, cx_x, cy, int(5.0 * S), (255, 255, 255, 245) if st["hover"] == "cancel" else (180, 194, 214, 235), width=1.8 * S)
        hits["cancel"] = (cx_x - int(14 * S), cy - int(14 * S), cx_x + int(14 * S), cy + int(14 * S))

        gx = cx_x - int(29 * S)
        if st["hover"] == "settings":
            d.ellipse((gx - int(13 * S), cy - int(13 * S), gx + int(13 * S), cy + int(13 * S)), fill=(255, 255, 255, 34))
        draw_gear(d, gx, cy, int(7.0 * S), (255, 255, 255, 245) if st["hover"] == "settings" else (180, 194, 214, 230), stroke_w=1.5 * S)
        hits["settings"] = (gx - int(14 * S), cy - int(14 * S), gx + int(14 * S), cy + int(14 * S))

        if is_rec:
            sw = int(35 * S)
            sx1 = gx - int(19 * S)
            sx0 = sx1 - sw
            sy0, sy1 = cy - sw // 2, cy + sw // 2
            a_top = 95 if st["hover"] == "stop" else 68
            a_bot = 52 if st["hover"] == "stop" else 34
            paste_rounded_grad(img, (sx0, sy0, sx1, sy1), int(10 * S),
                               (255, 255, 255, a_top), (210, 225, 255, a_bot),
                               border_c=(255, 255, 255, 130), border_w=max(1, int(1.2 * S)))
            sq = int(5.5 * S)
            scx = (sx0 + sx1) // 2
            d.rounded_rectangle((scx - sq, cy - sq, scx + sq, cy + sq), radius=int(2.2 * S), fill=(255, 255, 255, 255))
            hits["stop"] = (sx0, sy0, sx1, sy1)

        # Expanded live preview + vibrant aurora gradient underline!
        if lines:
            ty = pad + hdr_h + int(14 * S)
            rx = pad + bw - int(22 * S)
            for ln in lines:
                d.text((rx, ty), ln, font=f_ar, fill=(241, 245, 249, 255), anchor="ra")
                ty += line_h
            # Vibrant cyan -> violet gradient accent bar along bottom
            lx0, lx1 = pad + int(24 * S), pad + bw - int(24 * S)
            ly = pad + bh - int(11 * S)
            lh = max(3, int(2.6 * S))
            gbar = hgrad(lx1 - lx0, lh, (45, 212, 191, 255), (147, 51, 234, 255))
            img.paste(gbar, (lx0, ly), rounded_mask(lx1 - lx0, lh, lh // 2))

        return img, hits

    # ---------- 5. MINIMAL TACTILE AMBER ----------
    def _render_amber(self, st, S):
        pad = int(26 * S)
        preview = (st["preview"] or "").strip()
        expanded = bool(preview)
        bw = int((524 if expanded else 468) * S)
        hdr_h = int(60 * S)
        f_ar = get_font("arabic", 400, 15.5 * S)
        lines = wrap_bidi_lines(preview, f_ar, bw - int(52 * S), max_lines=3) if expanded else []
        line_h = int(27 * S)
        drawer_h = (int(30 * S) + len(lines) * line_h) if lines else 0
        bh = hdr_h + drawer_h
        rad = int((24 if expanded else 30) * S)

        cw, ch = bw + pad * 2, bh + pad * 2
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        box = (pad, pad, pad + bw, pad + bh)
        img = add_drop_shadow(img, box, rad, color=(0, 0, 0, 150), offset=(0, int(9 * S)), blur=int(18 * S))

        # Signature warm matte dark charcoal with double machined rim!
        paste_rounded_grad(img, box, rad, (38, 38, 36, 252), (24, 24, 23, 252),
                           border_c=(82, 80, 75, 235), border_w=max(2, int(1.4 * S)))
        d = ImageDraw.Draw(img)
        inset = int(3.5 * S)
        d.rounded_rectangle((pad + inset, pad + inset, pad + bw - inset, pad + bh - inset),
                            radius=max(6, rad - inset), outline=(56, 54, 50, 210), width=max(1, int(1.1 * S)))

        # When expanded, nested rounded pill header inside top of card (EXACTLY like concept image!)
        if expanded:
            paste_rounded_grad(img, (pad + inset, pad + inset, pad + bw - inset, pad + hdr_h),
                               int(26 * S), (42, 41, 39, 255), (30, 30, 28, 255),
                               border_c=(68, 66, 61, 225), border_w=max(1, int(1.1 * S)))
            d = ImageDraw.Draw(img)

        cy = pad + hdr_h // 2

        # Warm glowing amber dot + inline Listening 0:06
        is_rec = st["mode"] == "recording"
        pulse = 0.65 + 0.35 * (0.5 + 0.5 * math.sin(st["phase"] * 1.1)) if is_rec else 1.0
        dx = pad + int(24 * S)
        dr = int(5.2 * S)
        img = add_glow(img, (dx - dr * 2, cy - dr * 2, dx + dr * 2, cy + dr * 2), dr * 2, (245, 158, 11, int(110 * pulse)), blur=int(5 * S))
        d = ImageDraw.Draw(img)
        d.ellipse((dx - dr, cy - dr, dx + dr, cy + dr), fill=(245, 162, 18, int(255 * pulse)))

        lbl = "Listening" if (is_rec and st["status"] == "Recording") else st["status"]
        f_st = get_font("sans", 500, 14.5 * S)
        f_tm = get_font("mono", 600, 13.5 * S)
        tx = dx + int(16 * S)
        d.text((tx, cy), lbl, font=f_st, fill=(243, 241, 236, 255), anchor="lm")
        if is_rec:
            tw = f_st.getlength(lbl)
            d.text((tx + tw + int(10 * S), cy), st["timer"], font=f_tm, fill=(144, 140, 132, 255), anchor="lm")

        # 17 warm golden-amber waveform bars
        if is_rec:
            n = 17
            bar_w = max(2, int(2.4 * S))
            gap = int(5.6 * S)
            total_w = (n - 1) * gap
            bx0 = pad + int((260 if expanded else 234) * S) - total_w // 2
            half = (n - 1) / 2.0
            glow_l = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_l)
            specs = []
            for i in range(n):
                dist = abs(i - half) / half
                env = 1.0 - dist * 0.64
                shimmer = 0.16 + 0.08 * math.sin(st["phase"] * 1.5 + i * 0.72)
                val = max(shimmer, min(1.0, st["level"] * env * (0.78 + 0.30 * math.sin(st["phase"] * 2.2 + i * 0.85))))
                hb = max(int(4 * S), int(val * 28 * S))
                bx = bx0 + i * gap
                bright = dist < 0.62
                c = (252, 196, 68) if bright and val > 0.45 else ((245, 158, 11) if bright else (142, 98, 34))
                specs.append((bx, hb, c))
                if bright:
                    gd.rounded_rectangle((bx - bar_w // 2, cy - hb // 2, bx + bar_w // 2, cy + hb // 2), radius=bar_w // 2, fill=(245, 158, 11, 120))
            glow_l = glow_l.filter(ImageFilter.GaussianBlur(int(4 * S)))
            img = Image.alpha_composite(img, glow_l)
            d = ImageDraw.Draw(img)
            for bx, hb, c in specs:
                d.rounded_rectangle((bx - bar_w // 2, cy - hb // 2, bx + bar_w // 2, cy + hb // 2), radius=bar_w // 2, fill=(*c, 255))

        # Right: Recessed tactile circular Amber Stop + Settings gear + X
        hits = {}
        cx_x = pad + bw - int(24 * S)
        if st["hover"] == "cancel":
            d.ellipse((cx_x - int(13 * S), cy - int(13 * S), cx_x + int(13 * S), cy + int(13 * S)), fill=(58, 56, 52, 220))
        draw_x_icon(d, cx_x, cy, int(5.0 * S), (243, 241, 236, 255) if st["hover"] == "cancel" else (154, 150, 142, 240), width=1.8 * S)
        hits["cancel"] = (cx_x - int(14 * S), cy - int(14 * S), cx_x + int(14 * S), cy + int(14 * S))

        gx = cx_x - int(29 * S)
        if st["hover"] == "settings":
            d.ellipse((gx - int(13 * S), cy - int(13 * S), gx + int(13 * S), cy + int(13 * S)), fill=(58, 56, 52, 220))
        draw_gear(d, gx, cy, int(7.0 * S), (243, 241, 236, 255) if st["hover"] == "settings" else (154, 150, 142, 230), stroke_w=1.5 * S)
        hits["settings"] = (gx - int(14 * S), cy - int(14 * S), gx + int(14 * S), cy + int(14 * S))

        if is_rec:
            r_well = int(18.5 * S)
            r_btn = int(14.5 * S)
            sx = gx - int(35 * S)
            # Recessed dark outer tactile ring
            d.ellipse((sx - r_well, cy - r_well, sx + r_well, cy + r_well), fill=(18, 18, 17, 255), outline=(62, 58, 50, 220), width=max(1, int(1.1 * S)))
            paste_rounded_grad(img, (sx - r_btn, cy - r_btn, sx + r_btn, cy + r_btn), r_btn,
                               (255, 188, 62, 255) if st["hover"] == "stop" else (246, 170, 36, 255),
                               (212, 128, 14, 255), inner_top_hl=(255, 236, 175, 110))
            sq = int(5.0 * S)
            d.rounded_rectangle((sx - sq, cy - sq, sx + sq, cy + sq), radius=int(1.8 * S), fill=(26, 25, 23, 255))
            hits["stop"] = (sx - r_well, cy - r_well, sx + r_well, cy + r_well)

        if lines:
            ty = pad + hdr_h + int(14 * S)
            rx = pad + bw - int(24 * S)
            for ln in lines:
                d.text((rx, ty), ln, font=f_ar, fill=(243, 241, 236, 255), anchor="ra")
                ty += line_h

        return img, hits

    # ---------- DONE / NOTICE PILL (All 5 Themes) ----------
    def _render_notice(self, st, S):
        pad = int(24 * S)
        theme = st["theme"]
        txt = st["status"]
        if theme in ("obsidian", "amber") and txt == "Inserted":
            txt = "Done"
        f_lbl = get_font("sans", 500, 14.5 * S)
        tw = int(f_lbl.getlength(txt))
        bh = int((42 if theme == "retro" else 48) * S)
        bw = tw + int((64 if theme in ("obsidian", "amber") else 62) * S)
        rad = bh // 2
        cw, ch = bw + pad * 2, bh + pad * 2
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        box = (pad, pad, pad + bw, pad + bh)

        if theme == "aurora":
            img = add_glow(img, box, rad, (52, 211, 153, 72), blur=int(16 * S))
            img = add_drop_shadow(img, box, rad, color=(0, 0, 0, 120), offset=(0, int(7 * S)), blur=int(14 * S))
            paste_rounded_grad(img, box, rad, (26, 40, 48, 236), (18, 28, 36, 244),
                               border_c=(52, 211, 153, 155), border_w=max(2, int(1.3 * S)))
        elif theme == "retro":
            img = add_drop_shadow(img, box, rad, color=(0, 0, 0, 130), offset=(0, int(7 * S)), blur=int(14 * S))
            paste_rounded_grad(img, box, rad, (82, 86, 72, 255), (60, 64, 53, 255),
                               border_c=(112, 116, 100, 240), border_w=max(2, int(1.3 * S)),
                               inner_top_hl=(255, 255, 255, 38))
        elif theme == "obsidian":
            img = add_drop_shadow(img, box, rad, color=(0, 0, 0, 145), offset=(0, int(8 * S)), blur=int(16 * S))
            paste_rounded_grad(img, box, rad, (28, 32, 40, 246), (16, 18, 24, 250),
                               border_c=(120, 134, 156, 110), border_w=max(2, int(1.3 * S)))
        elif theme == "amber":
            img = add_drop_shadow(img, box, rad, color=(0, 0, 0, 145), offset=(0, int(8 * S)), blur=int(16 * S))
            paste_rounded_grad(img, box, rad, (40, 40, 38, 252), (24, 24, 23, 252),
                               border_c=(84, 82, 76, 235), border_w=max(2, int(1.3 * S)))
            d0 = ImageDraw.Draw(img)
            ins = int(3 * S)
            d0.rounded_rectangle((pad + ins, pad + ins, pad + bw - ins, pad + bh - ins),
                                 radius=rad - ins, outline=(56, 54, 50, 200), width=max(1, int(1 * S)))
        else:
            img = add_drop_shadow(img, box, rad, color=(0, 0, 0, 140), offset=(0, int(8 * S)), blur=int(16 * S))
            paste_rounded_grad(img, box, rad, (30, 28, 25, 252), (20, 19, 17, 252),
                               border_c=(78, 73, 64, 245), border_w=max(2, int(1.4 * S)))

        d = ImageDraw.Draw(img)
        cy = pad + bh // 2
        if st["check"]:
            if theme == "titanium":
                ix = pad + int(24 * S)
                ir = int(10.5 * S)
                d.ellipse((ix - ir, cy - ir, ix + ir, cy + ir), fill=(45, 107, 79, 255))
                draw_check(d, ix, cy, int(9.5 * S), (243, 239, 230, 255), width=2.0 * S)
                d.text((ix + int(18 * S), cy), txt, font=f_lbl, fill=(243, 239, 230, 255), anchor="lm")
            elif theme == "retro":
                ix = pad + int(20 * S)
                ir = int(5.0 * S)
                d.ellipse((ix - ir - int(1.5 * S), cy - ir - int(1.5 * S), ix + ir + int(1.5 * S), cy + ir + int(1.5 * S)), fill=(32, 42, 34, 255))
                d.ellipse((ix - ir, cy - ir, ix + ir, cy + ir), fill=(68, 168, 104, 255))
                d.text((ix + int(15 * S), cy), txt, font=f_lbl, fill=(238, 234, 224, 255), anchor="lm")
            elif theme == "aurora":
                ix = pad + int(22 * S)
                draw_check(d, ix, cy, int(11 * S), (52, 211, 153, 255), width=2.2 * S)
                d.text((ix + int(15 * S), cy), txt, font=f_lbl, fill=(236, 253, 245, 255), anchor="lm")
            else:
                ix = pad + int(20 * S)
                dr = int(4.5 * S)
                d.ellipse((ix - dr, cy - dr, ix + dr, cy + dr), fill=(74, 222, 128, 255))
                draw_check(d, ix + int(17 * S), cy, int(9.5 * S), (243, 241, 236, 255) if theme == "amber" else (74, 222, 128, 255), width=2.0 * S)
                d.text((ix + int(29 * S), cy), txt, font=f_lbl, fill=(245, 245, 245, 255), anchor="lm")
        else:
            ix = pad + int(22 * S)
            dr = int(4.5 * S)
            c_hex = st.get("color", "#C4362B").lstrip("#")
            rgb = tuple(int(c_hex[i:i + 2], 16) for i in (0, 2, 4)) if len(c_hex) == 6 else (196, 54, 43)
            d.ellipse((ix - dr, cy - dr, ix + dr, cy + dr), fill=(*rgb, 255))
            d.text((ix + int(14 * S), cy), txt, font=f_lbl, fill=(243, 239, 230, 255), anchor="lm")

        return img, {}


# ---------------- Win32 Layered Window Host ----------------
class NativeOverlayApp:
    def __init__(self):
        self.renderer = OverlayRenderer()
        self.cmd_q = queue.Queue()
        self.hwnd = None
        self.visible = False
        self.custom_pos = None
        self.win_x = 0
        self.win_y = 0
        self.win_w = 100
        self.win_h = 100
        self.hit_rects = {}
        self.dragging = False
        self.drag_off = (0, 0)
        self.tracking_leave = False
        self.cursor_arrow = user32.LoadCursorW(None, ctypes.cast(IDC_ARROW, wt.LPCWSTR))
        self.cursor_hand = user32.LoadCursorW(None, ctypes.cast(IDC_HAND, wt.LPCWSTR))

        self.state = {
            "theme": "titanium",
            "mode": "hidden",
            "status": "Recording",
            "timer": "0:00",
            "preview": "",
            "level": 0.12,
            "target_level": 0.12,
            "phase": 0.0,
            "hover": None,
            "check": True,
            "color": "#2C5E48",
        }
        self._dirty = False

    def _upload_image(self, pil_img):
        w, h = pil_img.size
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        if self.custom_pos is not None:
            x, y = self.custom_pos
        else:
            x = (sw - w) // 2
            y = 12
        x = max(-20, min(sw - w + 20, int(x)))
        y = max(-10, min(sh - h + 10, int(y)))
        self.win_x, self.win_y, self.win_w, self.win_h = x, y, w, h

        # Convert RGBA -> premultiplied BGRA bottom-up DIB
        arr = np.array(pil_img, dtype=np.uint16)
        a = arr[:, :, 3:4]
        bgra = np.empty((h, w, 4), dtype=np.uint8)
        bgra[:, :, 0] = ((arr[:, :, 2] * a[:, :, 0] + 127) // 255).astype(np.uint8)
        bgra[:, :, 1] = ((arr[:, :, 1] * a[:, :, 0] + 127) // 255).astype(np.uint8)
        bgra[:, :, 2] = ((arr[:, :, 0] * a[:, :, 0] + 127) // 255).astype(np.uint8)
        bgra[:, :, 3] = arr[:, :, 3].astype(np.uint8)
        raw = bgra.tobytes()

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0

        hdc_scr = user32.GetDC(None)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_scr)
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(hdc_mem, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
        old = gdi32.SelectObject(hdc_mem, hbmp)
        ctypes.memmove(bits.value, raw, len(raw))

        pt_dst = POINT(x, y)
        sz = SIZE(w, h)
        pt_src = POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(
            self.hwnd, hdc_scr, ctypes.byref(pt_dst), ctypes.byref(sz),
            hdc_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA,
        )
        gdi32.SelectObject(hdc_mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_scr)

    def _redraw(self):
        if not self.visible or self.state["mode"] == "hidden":
            return
        img, self.hit_rects = self.renderer.render(self.state)
        self._upload_image(img)
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def _hit_test(self, x, y):
        for name, (x0, y0, x1, y1) in self.hit_rects.items():
            if x0 <= x <= x1 and y0 <= y <= y1:
                return name
        return None

    def _drain_commands(self):
        changed = False
        while True:
            try:
                msg = self.cmd_q.get_nowait()
            except queue.Empty:
                break
            cmd = msg.get("cmd")
            if cmd == "exit":
                user32.DestroyWindow(self.hwnd)
                return False
            if msg.get("theme"):
                self.state["theme"] = msg["theme"]
            if cmd == "hide":
                self.visible = False
                self.state["mode"] = "hidden"
                self.state["preview"] = ""
                self.state["hover"] = None
                user32.ShowWindow(self.hwnd, SW_HIDE)
            elif cmd == "show":
                self.visible = True
                self.state["mode"] = msg.get("mode", "recording")
                self.state["status"] = msg.get("status", "Recording")
                self.state["timer"] = msg.get("timer", "0:00")
                self.state["preview"] = msg.get("preview", "")
                changed = True
            elif cmd == "notice":
                self.visible = True
                self.state["mode"] = "notice"
                self.state["status"] = msg.get("status", "Inserted")
                self.state["color"] = msg.get("color", "#2C5E48")
                self.state["check"] = bool(msg.get("check", True))
                changed = True
            elif cmd == "tick":
                self.state["target_level"] = max(0.0, min(1.0, float(msg.get("level", 0.0))))
                if msg.get("timer"):
                    self.state["timer"] = msg["timer"]
                if "preview" in msg and msg["preview"] is not None:
                    self.state["preview"] = msg["preview"]
                changed = True
        return changed

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE
        if msg == WM_SETCURSOR:
            user32.SetCursor(self.cursor_hand if self.state["hover"] else self.cursor_arrow)
            return 1
        if msg == WM_TIMER:
            res = self._drain_commands()
            if res is False:
                return 0
            if self.visible and self.state["mode"] == "recording":
                self.state["phase"] += 0.16
                cur, tgt = self.state["level"], self.state["target_level"]
                alpha = 0.42 if tgt > cur else 0.18
                self.state["level"] = cur + (tgt - cur) * alpha
                self._redraw()
            elif res or self._dirty:
                self._dirty = False
                self._redraw()
            return 0
        if msg == WM_MOUSEMOVE:
            lx = ctypes.c_short(lparam & 0xFFFF).value
            ly = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            if self.dragging:
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                self.custom_pos = (pt.x - self.drag_off[0], pt.y - self.drag_off[1])
                sw = user32.GetSystemMetrics(0)
                sh = user32.GetSystemMetrics(1)
                nx = max(-20, min(sw - self.win_w + 20, self.custom_pos[0]))
                ny = max(-10, min(sh - self.win_h + 10, self.custom_pos[1]))
                self.win_x, self.win_y = nx, ny
                user32.SetWindowPos(hwnd, HWND_TOPMOST, nx, ny, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)
                return 0
            if not self.tracking_leave:
                tme = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), TME_LEAVE, hwnd, 0)
                user32.TrackMouseEvent(ctypes.byref(tme))
                self.tracking_leave = True
            hit = self._hit_test(lx, ly)
            if hit != self.state["hover"]:
                self.state["hover"] = hit
                self._dirty = True
            return 0
        if msg == WM_MOUSELEAVE:
            self.tracking_leave = False
            if self.state["hover"] is not None:
                self.state["hover"] = None
                self._dirty = True
            return 0
        if msg == WM_LBUTTONDOWN:
            lx = ctypes.c_short(lparam & 0xFFFF).value
            ly = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            hit = self._hit_test(lx, ly)
            if hit == "stop":
                _emit({"event": "stop"})
            elif hit == "cancel":
                _emit({"event": "cancel"})
            elif hit == "settings":
                _emit({"event": "settings"})
            else:
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                self.dragging = True
                self.drag_off = (pt.x - self.win_x, pt.y - self.win_y)
                user32.SetCapture(hwnd)
            return 0
        if msg == WM_LBUTTONUP:
            if self.dragging:
                self.dragging = False
                user32.ReleaseCapture()
            return 0
        if msg == WM_LBUTTONDBLCLK:
            lx = ctypes.c_short(lparam & 0xFFFF).value
            ly = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            if not self._hit_test(lx, ly):
                self.custom_pos = None
                self._dirty = True
            return 0
        if msg == WM_DESTROY:
            user32.KillTimer(hwnd, 1)
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _stdin_loop(self):
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                self.cmd_q.put(json.loads(line))
            except Exception:
                continue
        self.cmd_q.put({"cmd": "exit"})

    def run(self):
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = "VoiceTypeLayeredOverlay"
        self._proc_ref = WNDPROC(self._wnd_proc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = CS_DBLCLKS
        wc.lpfnWndProc = self._proc_ref
        wc.hInstance = hinst
        wc.hCursor = self.cursor_arrow
        wc.lpszClassName = cls_name
        user32.RegisterClassExW(ctypes.byref(wc))

        ex = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        self.hwnd = user32.CreateWindowExW(
            ex, cls_name, "VoiceTypeOverlay", WS_POPUP,
            0, 0, 100, 100, None, None, hinst, None,
        )
        user32.SetTimer(self.hwnd, 1, 33, None)  # smooth 30 FPS animation + command pump
        threading.Thread(target=self._stdin_loop, daemon=True).start()
        _emit({"event": "ready"})

        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


if __name__ == "__main__":
    NativeOverlayApp().run()
