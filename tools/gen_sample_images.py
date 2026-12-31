#!/usr/bin/env python3
"""生成演示用低清示例海报（96×96 设计像素，2x 输出 192×192）。
用法：python3 tools/gen_sample_images.py
依赖：Pillow、/usr/share/fonts/truetype/wqy/wqy-microhei.ttc
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "band" / "src" / "common"
FONT = "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"
SIZE = 192

POSTERS = [
    ("sample_poster.png", "YUNO", "MUSE BAND", "#ffb3c2", "#ff6688", "#7a2b3d"),
    ("sample_poster2.png", "192×490", "BAND 9", "#9fd8ff", "#0a84ff", "#123a6b"),
]

def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))

def hexrgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

for fname, title, sub, c1, c2, c3 in POSTERS:
    a, b, c = hexrgb(c1), hexrgb(c2), hexrgb(c3)
    img = Image.new("RGB", (SIZE, SIZE))
    px = img.load()
    for y in range(SIZE):
        for x in range(SIZE):
            t = (x + y) / (2 * (SIZE - 1))
            px[x, y] = lerp(a, b, t / 0.6) if t < 0.6 else lerp(b, c, (t - 0.6) / 0.4)
    d = ImageDraw.Draw(img)
    f1 = ImageFont.truetype(FONT, 38 if len(title) <= 5 else 30)
    f2 = ImageFont.truetype(FONT, 14)
    def center(text, font, y, fill):
        box = d.textbbox((0, 0), text, font=font)
        w = box[2] - box[0]
        d.text(((SIZE - w) / 2, y), text, font=font, fill=fill)
    center(title, f1, 58, (255, 255, 255))
    center(sub, f2, 108, (255, 255, 255, 230))
    img.save(OUT / fname, "PNG", optimize=True)
    print("wrote", OUT / fname)
