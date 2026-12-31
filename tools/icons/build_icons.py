#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Muse 手环图标 / 应用图标 / 默认头像生成脚本（可复现，无浏览器依赖）

用法：python3 tools/icons/build_icons.py
依赖：python3 + numpy + Pillow（pip install numpy pillow）、git（缺少 Phosphor 源时自动稀疏浅克隆）
源：phosphor-icons/core（MIT）assets/bold/*.svg，默认 /root/muse-band/work/icons
    可用环境变量 PHOSPHOR_DIR 指向任意含 assets/bold 的克隆目录。

产物：
  band/src/common/icons/{color}/{name}-{size}.png   PNG8 + tRNS（单色 + 透明，索引色）
  band/src/common/icons/icons.json                  资源清单
  band/src/common/icon.png (192) / icon_small.png (96) / avatar_default.png (100)
  tools/icons/preview.html                          黑底/白底 32px 实际尺寸预览
"""
import json
import math
import os
import re
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[2]
COMMON = REPO / "band" / "src" / "common"
OUT_ICONS = COMMON / "icons"
PHOSPHOR_DIR = Path(os.environ.get("PHOSPHOR_DIR", "/root/muse-band/work/icons"))
FONT_PATH = os.environ.get("FONT_PATH", "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")
GLYPH = "ユ"

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
SIZES = [24, 32, 48]
# 与设计规范一致的 7 色；white/gray + 5 个主题色
COLORS = {
    "white": "#ffffff",
    "gray": "#98989f",
    "pink": "#ff6688",
    "blue": "#0a84ff",
    "green": "#30d158",
    "purple": "#bf5af2",
    "orange": "#ff9f0a",
}
REQUESTED = [
    "chat-circle", "chats", "newspaper", "target", "squares-four", "images",
    "gear", "power", "code", "image", "arrow-up", "caret-left", "caret-right",
    "x", "warning", "list", "book-open", "folder", "clock", "check",
    "arrow-clockwise", "paper-plane-tilt", "plus", "question", "bookmark",
    "text-aa", "bell", "wifi-slash", "link-break", "lightbulb",
    "sidebar-simple", "dots-three", "caret-down", "caret-up", "pause", "play",
    "stop", "eye", "file-text", "timer", "sparkle", "cpu", "battery", "disk",
    "note-pencil", "push-pin", "backspace", "arrow-down",
]
# Phosphor bold 中不存在的名字 → 最接近的 bold 图标
SUBSTITUTIONS = {
    "battery": {
        "source": "battery-high",
        "reason": "Phosphor 无 battery-bold；battery-high 为通用电量图形（带可见电量）",
    },
    "disk": {
        "source": "floppy-disk",
        "reason": "Phosphor 无 disk-bold；floppy-disk 为软盘/存储通用图形",
    },
}
ALPHA_LEVELS = 31   # alpha 量化为 0..31 共 32 级，兼顾平滑与 PNG8 体积
SUPERSAMPLE = 8     # 矢量栅格化超采样倍数（8×8 盒式降采样）
FLATTEN_TOL = 0.04  # 曲线/圆弧离散容差（Phosphor 256 单位坐标系）

# ---------------------------------------------------------------------------
# PNG 编码（纯 Python）
# ---------------------------------------------------------------------------
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def png_chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def encode_indexed_png(width, height, indices, rgb, trns):
    """索引色 PNG8（colorType 3）+ tRNS，用于单色透明图标。"""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)
    plte = bytes(rgb) * len(trns)
    raw = b"".join(b"\x00" + indices[y].tobytes() for y in range(height))
    idat = zlib.compress(raw, 9)
    return PNG_SIG + png_chunk(b"IHDR", ihdr) + png_chunk(b"PLTE", plte) + png_chunk(b"tRNS", bytes(trns)) + png_chunk(b"IDAT", idat) + png_chunk(b"IEND", b"")


# ---------------------------------------------------------------------------
# SVG path 解析（M/m L/l H/h V/v C/c S/s A/a Z/z；Phosphor bold 只用到这些）
# ---------------------------------------------------------------------------
TOKEN_RE = re.compile(r"[MmZzLlHhVvCcSsAa]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


def _flatten_cubic(p0, p1, p2, p3, out, tol, depth=0):
    # 平直度检测：控制点到弦的距离
    dx, dy = p3[0] - p0[0], p3[1] - p0[1]
    d2 = dx * dx + dy * dy
    if depth > 12:
        out.append(p3)
        return
    if d2 == 0:
        d1 = max(abs(p1[0] - p0[0]), abs(p1[1] - p0[1]))
        d2m = max(abs(p2[0] - p0[0]), abs(p2[1] - p0[1]))
    else:
        d1 = abs((p1[0] - p3[0]) * dy - (p1[1] - p3[1]) * dx) / d2
        d2m = abs((p2[0] - p3[0]) * dy - (p2[1] - p3[1]) * dx) / d2
    if max(d1, d2m) <= tol:
        out.append(p3)
        return
    p01 = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
    p12 = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
    p23 = ((p2[0] + p3[0]) / 2, (p2[1] + p3[1]) / 2)
    p012 = ((p01[0] + p12[0]) / 2, (p01[1] + p12[1]) / 2)
    p123 = ((p12[0] + p23[0]) / 2, (p12[1] + p23[1]) / 2)
    mid = ((p012[0] + p123[0]) / 2, (p012[1] + p123[1]) / 2)
    _flatten_cubic(p0, p01, p012, mid, out, tol, depth + 1)
    _flatten_cubic(mid, p123, p23, p3, out, tol, depth + 1)


def _flatten_arc(x1, y1, rx, ry, phi_deg, large_arc, sweep, x2, y2, out, tol):
    """SVG 椭圆弧 → 折线（W3C F.6.5/F.6.6 端点参数化）。"""
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0 or (x1 == x2 and y1 == y2):
        out.append((x2, y2))
        return
    phi = math.radians(phi_deg % 360.0)
    cphi, sphi = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2.0, (y1 - y2) / 2.0
    x1p = cphi * dx + sphi * dy
    y1p = -sphi * dx + cphi * dy
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        k = math.sqrt(lam)
        rx *= k
        ry *= k
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = math.sqrt(max(0.0, num / den)) if den != 0 else 0.0
    if large_arc == sweep:
        coef = -coef
    cxp = coef * rx * y1p / ry
    cyp = -coef * ry * x1p / rx
    cx = cphi * cxp - sphi * cyp + (x1 + x2) / 2.0
    cy = sphi * cxp + cphi * cyp + (y1 + y2) / 2.0

    def angle(ux, uy, vx, vy):
        dot = ux * vx + uy * vy
        det = ux * vy - uy * vx
        return math.atan2(det, dot)

    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    theta1 = angle(1.0, 0.0, ux, uy)
    dtheta = angle(ux, uy, vx, vy)
    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2 * math.pi
    # 按弦高误差估算步数
    r = max(rx, ry)
    step = math.sqrt(8.0 * tol / r) if r > 0 else math.pi / 8
    steps = max(2, int(math.ceil(abs(dtheta) / max(step, 1e-4))))
    for i in range(1, steps + 1):
        t = theta1 + dtheta * i / steps
        ct, st = math.cos(t), math.sin(t)
        out.append((cx + cphi * rx * ct - sphi * ry * st, cy + sphi * rx * ct + cphi * ry * st))


def parse_svg_path(d: str):
    """返回子路径列表，每个子路径为 [(x,y), ...]（已展平为折线）。"""
    tokens = TOKEN_RE.findall(d)
    i = 0
    n = len(tokens)
    cmd = None
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    last_ctrl = None   # 上一个三次贝塞尔第二控制点（S/s 反射用）
    last_cmd = None
    subpaths = []
    pts = []

    def num():
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    while i < n:
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
            if cmd in "Zz":
                if pts:
                    pts.append(start)
                    subpaths.append(pts)
                    pts = []
                cur = start
                last_ctrl = None
                last_cmd = cmd
                continue
        if cmd is None:
            raise ValueError("path 数据格式错误")
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = cur if rel else (0.0, 0.0)
        if c == "M":
            if pts:
                subpaths.append(pts)
            cur = (ox + num(), oy + num())
            start = cur
            pts = [cur]
            last_ctrl = None
            # 后续隐式坐标对视为 L
            cmd = "l" if rel else "L"
        elif c == "L":
            cur = (ox + num(), oy + num())
            pts.append(cur)
            last_ctrl = None
        elif c == "H":
            cur = ((cur[0] if rel else 0.0) + num(), cur[1])
            pts.append(cur)
            last_ctrl = None
        elif c == "V":
            cur = (cur[0], (cur[1] if rel else 0.0) + num())
            pts.append(cur)
            last_ctrl = None
        elif c == "C":
            p1 = (ox + num(), oy + num())
            p2 = (ox + num(), oy + num())
            p3 = (ox + num(), oy + num())
            _flatten_cubic(cur, p1, p2, p3, pts, FLATTEN_TOL)
            last_ctrl = p2
            cur = p3
        elif c == "S":
            if last_cmd in ("C", "c", "S", "s") and last_ctrl is not None:
                p1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1])
            else:
                p1 = cur
            p2 = (ox + num(), oy + num())
            p3 = (ox + num(), oy + num())
            _flatten_cubic(cur, p1, p2, p3, pts, FLATTEN_TOL)
            last_ctrl = p2
            cur = p3
        elif c == "A":
            rx, ry, rot = num(), num(), num()
            large, sweep = int(num()), int(num())
            p2 = (ox + num(), oy + num())
            _flatten_arc(cur[0], cur[1], rx, ry, rot, large, sweep, p2[0], p2[1], pts, FLATTEN_TOL)
            cur = p2
            last_ctrl = None
        else:
            raise ValueError(f"不支持的 path 命令: {cmd}")
        last_cmd = cmd
    if pts:
        subpaths.append(pts)
    return subpaths


# ---------------------------------------------------------------------------
# 非零环绕扫描线光栅化 + 盒式降采样
# ---------------------------------------------------------------------------
def rasterize_alpha(subpaths, size, supersample=SUPERSAMPLE):
    """把 256 视口的路径按目标尺寸栅格化，返回 size×size 的 uint8 alpha。"""
    S = size * supersample
    scale = S / 256.0
    ex0, ey0, ex1, ey1 = [], [], [], []
    for pts in subpaths:
        for a, b in zip(pts, pts[1:]):
            x0, y0 = a[0] * scale, a[1] * scale
            x1, y1 = b[0] * scale, b[1] * scale
            if y0 == y1:
                continue
            ex0.append(x0); ey0.append(y0); ex1.append(x1); ey1.append(y1)
    x0 = np.asarray(ex0, dtype=np.float64)
    y0 = np.asarray(ey0, dtype=np.float64)
    x1 = np.asarray(ex1, dtype=np.float64)
    y1 = np.asarray(ey1, dtype=np.float64)
    ymin = np.minimum(y0, y1)
    ymax = np.maximum(y0, y1)
    dirs = np.where(y1 > y0, 1, -1).astype(np.int32)
    inv_slope = (x1 - x0) / (y1 - y0)

    hi = np.zeros((S, S), dtype=np.uint8)
    rows = np.arange(S, dtype=np.float64) + 0.5
    for r in range(S):
        yc = rows[r]
        m = (ymin <= yc) & (yc < ymax)
        if not m.any():
            continue
        xs = x0[m] + (yc - y0[m]) * inv_slope[m]
        ds = dirs[m]
        order = np.argsort(xs, kind="stable")
        xs = xs[order]
        wind = np.cumsum(ds[order])
        # 处理同一 x 的交点：按组推进后，非零区间为 [xs[i], xs[i+1])
        row = hi[r]
        k = len(xs)
        j = 0
        while j < k - 1:
            if wind[j] != 0:
                j0 = int(math.ceil(xs[j] - 0.5))
                j1 = int(math.ceil(xs[j + 1] - 0.5))
                if j0 < 0:
                    j0 = 0
                if j1 > S:
                    j1 = S
                if j1 > j0:
                    row[j0:j1] = 1
                # 跳到下一个 winding 变化点
                j += 1
            else:
                j += 1
    # 盒式降采样：supersample×supersample 平均 → 0..255
    cov = hi.reshape(size, supersample, size, supersample).mean(axis=(1, 3), dtype=np.float64)
    return np.clip(np.rint(cov * 255.0), 0, 255).astype(np.uint8)


def alpha_to_indexed(alpha, rgb):
    """alpha 矩阵 → PNG8 索引色（RGB 吸附为目标色，杜绝白边/杂色）。"""
    lvl = np.rint(alpha.astype(np.float64) * ALPHA_LEVELS / 255.0).astype(np.int32)
    used = np.unique(lvl)
    used = used[used > 0]
    lut = np.zeros(ALPHA_LEVELS + 1, dtype=np.uint8)
    trns = [0]
    for idx, l in enumerate(used.tolist(), start=1):
        lut[l] = idx
        trns.append(int(round(l * 255.0 / ALPHA_LEVELS)))
    indices = lut[lvl]
    return indices, trns


# ---------------------------------------------------------------------------
# 徽标（应用图标 / 头像）：渐变底 + 白色「ユ」
# ---------------------------------------------------------------------------
def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def render_badge(size, shape, radius, font_size, stops, glyph=GLYPH, ss=4):
    """4× 超采样绘制，RGB 与 alpha 分开降采样后合成，边缘干净无杂色。"""
    S = size * ss
    # 135deg 线性渐变（CSS 语义，方形画布等价于左上→右下）
    ys, xs = np.mgrid[0:S, 0:S].astype(np.float64)
    t = (xs + ys) / (2.0 * (S - 1))
    rgb = np.zeros((S, S, 3), dtype=np.float64)
    stop_t = np.array([s[0] for s in stops])
    stop_c = np.array([hex_rgb(s[1]) for s in stops], dtype=np.float64)
    for ch in range(3):
        rgb[..., ch] = np.interp(t, stop_t, stop_c[:, ch])

    # 形状蒙版
    mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mask)
    if shape == "circle":
        md.ellipse([0, 0, S - 1, S - 1], fill=255)
    else:
        md.rounded_rectangle([0, 0, S - 1, S - 1], radius=radius * ss, fill=255)

    # 白色字形（按墨迹包围盒精确居中；WQY Micro Hei 为 Regular，用 stroke 加粗）
    font = ImageFont.truetype(FONT_PATH, font_size * ss)
    sw = max(1, int(round(font_size * ss * 0.032)))
    bbox = font.getbbox(glyph, stroke_width=sw)
    gw, gh = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tm = Image.new("L", (S, S), 0)
    td = ImageDraw.Draw(tm)
    pos = (S / 2.0 - (bbox[0] + bbox[2]) / 2.0, S / 2.0 - (bbox[1] + bbox[3]) / 2.0)
    td.text(pos, glyph, font=font, fill=255, stroke_width=sw, stroke_fill=255)
    tm_arr = np.asarray(tm, dtype=np.float64) / 255.0
    if tm_arr.max() < 0.5:
        raise RuntimeError("字体缺少字形「ユ」，请检查 FONT_PATH")
    rgb = rgb * (1.0 - tm_arr[..., None]) + 255.0 * tm_arr[..., None]
    rgb_img = Image.fromarray(np.clip(np.rint(rgb), 0, 255).astype(np.uint8), "RGB")
    rgb_small = rgb_img.resize((size, size), Image.LANCZOS)
    mask_small = mask.resize((size, size), Image.LANCZOS)
    out = rgb_small.convert("RGBA")
    out.putalpha(mask_small)
    return out, {"glyph_bbox": [round(v, 2) for v in (bbox[0] / ss, bbox[1] / ss, bbox[2] / ss, bbox[3] / ss)],
                 "glyph_ratio": round(max(gw, gh) / S, 3), "stroke_px": sw / ss}


# ---------------------------------------------------------------------------
# 预览页
# ---------------------------------------------------------------------------
def build_preview(manifest):
    names = list(manifest["icons"].keys())
    colors = list(manifest["colors"].items())
    size = 32

    def grid(bg, palette, note):
        groups = []
        for cname, hexv in palette:
            cells = []
            for n in names:
                rel = manifest["icons"][n][cname][str(size)]
                cells.append(
                    f'<figure class="cell"><img src="../../band/src/common/{rel}" width="{size}" height="{size}" alt="{n}">'
                    f"<figcaption>{n}</figcaption></figure>"
                )
            groups.append(
                f'<section class="group"><h3><span class="sw" style="background:{hexv}"></span>{cname} <code>{hexv}</code></h3>'
                f'<div class="grid">{"".join(cells)}</div></section>'
            )
        title = "黑底（手环实际观感）" if bg == "#000000" else "白底"
        note_html = '<p class="note">白底版本略去 white 图标（白底不可见）；图标均为透明底 PNG8。</p>' if note else ""
        return (
            f'<div class="panel" style="background:{bg}">'
            f"<h2>{title} · 32×32 实际像素</h2>{note_html}\n" + "\n".join(groups) + "</div>"
        )

    subs = "，".join(f"{k}→{v['source']}" for k, v in manifest["substitutions"].items())
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Muse 手环图标预览（32px 实际尺寸）</title>
<style>
  *{{box-sizing:border-box}}
  body{{margin:0;padding:16px;background:#2a2a2e;color:#eee;font:13px/1.4 -apple-system,"Segoe UI","WenQuanYi Micro Hei",sans-serif}}
  h1{{font-size:18px;margin:0 0 6px}}
  .meta{{color:#aaa;margin:0 0 16px}}
  .panels{{display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap}}
  .panel{{flex:1 1 620px;min-width:320px;padding:14px 16px 18px;border-radius:10px}}
  .panel[style*="#000000"]{{color:#fff;border:1px solid #333}}
  .panel[style*="#ffffff"]{{color:#111;border:1px solid #ddd}}
  h2{{font-size:15px;margin:0 0 4px}}
  h3{{font-size:12px;margin:14px 0 6px;font-weight:600;display:flex;align-items:center;gap:6px}}
  .sw{{display:inline-block;width:10px;height:10px;border-radius:50%;border:1px solid rgba(128,128,128,.5)}}
  .grid{{display:flex;flex-wrap:wrap;gap:10px 8px}}
  .cell{{margin:0;width:64px;display:flex;flex-direction:column;align-items:center;gap:3px}}
  .cell img{{display:block;width:32px;height:32px}}
  .cell figcaption{{font-size:9px;line-height:1.15;text-align:center;opacity:.72;word-break:break-all}}
  .note{{font-size:11px;opacity:.65;margin:2px 0 0}}
  code{{font-size:10px;opacity:.7}}
</style></head><body>
<h1>Muse 手环图标预览 — 32×32 实际尺寸</h1>
<p class="meta">{len(names)} 个图标 × {len(colors)} 色 × {'/'.join(map(str, manifest['sizes']))}px；Phosphor Icons bold（MIT）；路径相对 band/src/common/icons/。替代：{subs}</p>
<div class="panels">
{grid('#000000', colors, False)}
{grid('#ffffff', [(c, h) for c, h in colors if c != 'white'], True)}
</div>
</body></html>
"""


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def ensure_phosphor():
    bold = PHOSPHOR_DIR / "assets" / "bold"
    if bold.is_dir():
        return bold
    print(f"[icons] Phosphor 源不存在，稀疏浅克隆到 {PHOSPHOR_DIR} ...", flush=True)
    PHOSPHOR_DIR.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse",
         "https://github.com/phosphor-icons/core.git", str(PHOSPHOR_DIR)], check=True)
    subprocess.run(["git", "-C", str(PHOSPHOR_DIR), "sparse-checkout", "set", "assets/bold", "LICENSE"], check=True)
    return bold


def main():
    bold_dir = ensure_phosphor()
    try:
        commit = subprocess.check_output(["git", "-C", str(PHOSPHOR_DIR), "rev-parse", "HEAD"], text=True).strip()
    except Exception:
        commit = "unknown"

    icons = []
    for name in REQUESTED:
        src = SUBSTITUTIONS[name]["source"] if name in SUBSTITUTIONS else name
        f = bold_dir / f"{src}-bold.svg"
        if not f.exists():
            raise SystemExit(f"缺少 Phosphor bold 图标: {src} ({f})")
        svg = f.read_text(encoding="utf-8")
        m = re.search(r'<path[^>]*\sd="([^"]+)"', svg)
        if not m:
            raise SystemExit(f"无法解析 SVG path: {f}")
        icons.append({"name": name, "src": src, "d": m.group(1)})
    print(f"[icons] {len(icons)} 个图标 × {len(COLORS)} 色 × {len(SIZES)} 尺寸", flush=True)

    # 清空旧 PNG，避免残留
    for color in COLORS:
        d = OUT_ICONS / color
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob("*.png"):
            old.unlink()

    manifest_icons = {}
    total_bytes = 0
    file_count = 0
    max_file = ("", 0)
    per_color = {c: 0 for c in COLORS}

    for ic in icons:
        subpaths = parse_svg_path(ic["d"])
        manifest_icons[ic["name"]] = {"source": ic["src"]}
        for size in SIZES:
            alpha = rasterize_alpha(subpaths, size)
            for cname, hexv in COLORS.items():
                rgb = hex_rgb(hexv)
                indices, trns = alpha_to_indexed(alpha, rgb)
                png = encode_indexed_png(size, size, indices, rgb, trns)
                rel = f"icons/{cname}/{ic['name']}-{size}.png"
                (COMMON / rel).write_bytes(png)
                manifest_icons[ic["name"]].setdefault(cname, {})[str(size)] = rel
                total_bytes += len(png)
                file_count += 1
                per_color[cname] += len(png)
                if len(png) > max_file[1]:
                    max_file = (f"{cname}/{ic['name']}-{size}", len(png))
        print(f"[icons] {ic['name']:<16} ok", flush=True)

    # ---------------- 应用图标 & 默认头像 ----------------
    brand_stops = [(0.0, "#ffb3c2"), (0.6, "#ff6688"), (1.0, "#7a2b3d")]
    icon_stops = [(0.0, "#ffb3c2"), (0.55, "#ff6688"), (1.0, "#8f2f4c")]
    badges = [
        {"out": "icon.png", "size": 192, "shape": "rounded", "radius": 44, "font": 116, "stops": icon_stops},
        {"out": "icon_small.png", "size": 96, "shape": "rounded", "radius": 22, "font": 58, "stops": icon_stops},
        {"out": "avatar_default.png", "size": 100, "shape": "circle", "radius": 50, "font": 46, "stops": brand_stops},
    ]
    badge_info = {}
    muse_src = Path(__file__).resolve().parent / "muse_app_icon_1024.png"
    for b in badges:
        out_path = COMMON / b["out"]
        if b["out"] in ("icon.png", "icon_small.png") and muse_src.exists():
            # 应用图标：Muse 官方手机客户端原图标（App Store 官方素材，1024×1024）
            src = Image.open(muse_src).convert("RGBA")
            img = src.resize((b["size"], b["size"]), Image.LANCZOS)
            info = {"source": "Muse official app icon (App Store, com.facebook.hatch)", "size": b["size"]}
        else:
            img, info = render_badge(b["size"], b["shape"], b["radius"], b["font"], b["stops"])
            info["size"] = b["size"]
        img.save(out_path, "PNG", optimize=True)
        info["bytes"] = out_path.stat().st_size
        badge_info[b["out"]] = info
        print(f"[badge] {b['out']} {b['size']}x{b['size']} {info['bytes'] / 1024:.1f} KB {info}", flush=True)

    # ---------------- icons.json ----------------
    manifest = {
        "meta": {
            "name": "muse-band-icons",
            "source": "phosphor-icons/core (bold)",
            "sourceUrl": "https://github.com/phosphor-icons/core",
            "license": "MIT (见 tools/icons/LICENSE-phosphor)",
            "phosphorCommit": commit,
            "base": "icons/",
            "pathBase": "band/src/common/ (快应用内 /common/)",
            "format": "PNG8 indexed + tRNS (transparent)",
            "sizes": SIZES,
            "note": "路径相对 band/src/common/；例如 /common/icons/white/chat-circle-32.png",
            "generatedBy": "tools/icons/build_icons.py",
        },
        "colors": COLORS,
        "sizes": SIZES,
        "substitutions": SUBSTITUTIONS,
        "icons": manifest_icons,
    }
    (OUT_ICONS / "icons.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (Path(__file__).resolve().parent / "preview.html").write_text(build_preview(manifest), encoding="utf-8")

    print("\n===== 汇总 =====")
    print(f"图标文件: {file_count} 个，总计 {total_bytes / 1024:.1f} KB ({total_bytes} bytes)")
    print(f"最大单文件: {max_file[0]} {max_file[1]} bytes")
    for c, b in per_color.items():
        print(f"  {c}: {b / 1024:.1f} KB")
    print("徽标合计:", f"{sum(v['bytes'] for v in badge_info.values()) / 1024:.1f} KB")


if __name__ == "__main__":
    main()
