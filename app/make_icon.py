"""Generates a multi-size Windows .ico file matching the Brushed Titanium & Forest identity."""
import os
from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "voicetype.ico")


def render_icon(size=256):
    s = 2
    sz = size * s
    img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = int(sz * 0.04)
    # Matte espresso rounded squircle with subtle brushed titanium border
    d.rounded_rectangle((pad, pad, sz - pad, sz - pad), radius=int(sz * 0.24),
                        fill=(24, 23, 20, 255), outline=(120, 114, 102, 255), width=max(2, int(sz * 0.032)))
    # Crisp warm-ivory condenser mic glyph
    cx = sz // 2
    mic_w = int(sz * 0.22)
    mic_top = int(sz * 0.20)
    mic_bot = int(sz * 0.56)
    d.rounded_rectangle((cx - mic_w // 2, mic_top, cx + mic_w // 2, mic_bot),
                        radius=mic_w // 2, fill=(243, 239, 230, 255))
    arc_pad = int(sz * 0.085)
    stroke = max(2, int(sz * 0.048))
    d.arc((cx - mic_w // 2 - arc_pad, int(sz * 0.34), cx + mic_w // 2 + arc_pad, int(sz * 0.65)),
          start=0, end=180, fill=(243, 239, 230, 255), width=stroke)
    stem_top = int(sz * 0.64)
    stem_bot = int(sz * 0.77)
    d.line((cx, stem_top, cx, stem_bot), fill=(243, 239, 230, 255), width=stroke)
    base_hw = int(sz * 0.13)
    d.line((cx - base_hw, stem_bot, cx + base_hw, stem_bot), fill=(243, 239, 230, 255), width=stroke)
    # Flat Leica-red tally dot (signature accent)
    dr = int(sz * 0.068)
    dx = int(sz * 0.74)
    dy = int(sz * 0.25)
    d.ellipse((dx - dr, dy - dr, dx + dr, dy + dr), fill=(184, 50, 39, 255))
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    base = render_icon(256)
    base.save(OUT, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("ICON SAVED:", OUT, os.path.getsize(OUT), "bytes")
