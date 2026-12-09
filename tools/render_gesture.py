"""
render_gesture.py -- 把手势渲染成一张「术式卡」图片。

几何直接用 python/test_gestures.py 里的人造手（21 个关键点），
所以画出来的姿势和分类器认定的姿势是同一个，不会出现"图上是一回事、
识别出来是另一回事"。

画法是"实心剪影 + 光晕"而不是线段：每根手指画成逐段收窄的四边形，
掌心用多边形补上，全部并进一张遮罩，再拿遮罩去做渐变和高斯发光。
这样出来是一只发光的手，不是树枝。

用法:
    python tools/render_gesture.py
    python tools/render_gesture.py --gesture FIST --out pics/fist.png
"""

from __future__ import annotations

import argparse
import math
import pathlib
import random
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

import test_gestures as TG  # noqa: E402

W, H = 1200, 1600

PRESETS = {
    "OPEN_PALM": ("术式顺转 · 苍", "张开手掌", "按住 = 苍向前推　·　松手 = 苍定点", (56, 182, 255)),
    "FIST": ("术式反转 · 赫", "握拳", "短按 = 发射　·　长按 = 光束炮", (255, 90, 60)),
}

# (起点, 终点, 起点宽, 终点宽)
FINGERS = [
    ("thumb", [(1, 2, 52, 36), (2, 3, 36, 27), (3, 4, 27, 18)]),
    ("index", [(5, 6, 29, 25), (6, 7, 25, 20), (7, 8, 20, 15)]),
    ("middle", [(9, 10, 31, 26), (10, 11, 26, 21), (11, 12, 21, 16)]),
    ("ring", [(13, 14, 29, 24), (14, 15, 24, 19), (15, 16, 19, 14)]),
    ("pinky", [(17, 18, 24, 20), (18, 19, 20, 16), (19, 20, 16, 12)]),
]

PALM_ORDER = [1, 5, 9, 13, 17]   # 拇指根 -> 四指根


def build_points(gesture: str, target_h: float = 740.0, center_y: float = 800.0):
    if gesture == "OPEN_PALM":
        lms = TG.make_hand({k: True for k in ("index", "middle", "ring", "pinky")}, True)
    elif gesture == "FIST":
        lms = TG.make_hand({}, False)
    else:
        raise SystemExit(f"还没为 {gesture} 配预设")

    raw = [(lm.x, lm.y) for lm in lms]
    xs = [p[0] for p in raw]
    ys = [p[1] for p in raw]
    scale = target_h / (max(ys) - min(ys))
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    pts = [(W / 2 + (x - cx) * scale, center_y + (y - cy) * scale) for x, y in raw]
    return pts, scale


def taper(draw, a, b, wa, wb, fill=255):
    """把一段指节画成两端宽度不同的四边形（带圆角由端点圆补齐）。"""
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    poly = [
        (ax + nx * wa / 2, ay + ny * wa / 2),
        (bx + nx * wb / 2, by + ny * wb / 2),
        (bx - nx * wb / 2, by - ny * wb / 2),
        (ax - nx * wa / 2, ay - ny * wa / 2),
    ]
    draw.polygon(poly, fill=fill)
    draw.ellipse([ax - wa / 2, ay - wa / 2, ax + wa / 2, ay + wa / 2], fill=fill)
    draw.ellipse([bx - wb / 2, by - wb / 2, bx + wb / 2, by + wb / 2], fill=fill)


def build_mask(pts, scale: float) -> Image.Image:
    mask = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(mask)

    # 掌心：手腕有宽度，向上收到四指根
    wrist = pts[0]
    middle = pts[9]
    vx, vy = wrist[0] - middle[0], wrist[1] - middle[1]
    n = math.hypot(vx, vy) or 1.0
    half = 0.055 * scale
    wrist_l = (wrist[0] + (-vy / n) * half, wrist[1] + (vx / n) * half)
    wrist_r = (wrist[0] - (-vy / n) * half, wrist[1] - (vx / n) * half)
    palm = [wrist_l, pts[1], pts[5], pts[9], pts[13], pts[17], wrist_r]
    d.polygon(palm, fill=255)
    d.ellipse([wrist[0] - half, wrist[1] - half, wrist[0] + half, wrist[1] + half], fill=255)

    # 虎口：把拇指根和食指根之间补上，否则拇指看着像贴上去的一根刺
    d.polygon([pts[1], pts[2], pts[5], pts[6]], fill=255)

    for _, segments in FINGERS:
        for a, b, wa, wb in segments:
            k = scale / 740.0
            taper(d, pts[a], pts[b], wa * k, wb * k)

    return mask.filter(ImageFilter.GaussianBlur(2.5))


def radial(size, center, radius, color, power=2.0) -> np.ndarray:
    h, w = size
    yy, xx = np.mgrid[0:h, 0:w]
    dist = np.sqrt((xx - center[0]) ** 2 + (yy - center[1]) ** 2) / radius
    a = np.clip(1.0 - dist, 0.0, 1.0) ** power
    layer = np.zeros((h, w, 3), np.float32)
    for i in range(3):
        layer[:, :, i] = a * color[i]
    return layer


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gesture", default="OPEN_PALM")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    title, subtitle, note, color = PRESETS.get(args.gesture, PRESETS["OPEN_PALM"])
    out_path = pathlib.Path(args.out) if args.out else ROOT / "pics" / f"gesture_{args.gesture.lower()}.png"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    pts, scale = build_points(args.gesture)
    random.seed(11)

    # ---------- 背景 ----------
    yy = np.linspace(0, 1, H).reshape(H, 1)
    base = np.zeros((H, W, 3), np.float32)
    base[:, :, 0] = 3 + 5 * yy
    base[:, :, 1] = 6 + 11 * yy
    base[:, :, 2] = 13 + 24 * yy

    palm_cx = sum(pts[i][0] for i in (1, 5, 9, 13, 17)) / 5
    palm_cy = sum(pts[i][1] for i in (1, 5, 9, 13, 17)) / 5
    orb = (palm_cx, palm_cy + 20)
    base += radial((H, W), orb, 640, (8, 34, 78), 2.2)
    base += radial((H, W), orb, 320, (20, 82, 175), 2.0)

    # ---------- 被吸住的碎屑 ----------
    for _ in range(220):
        ang = random.uniform(0, math.tau)
        rad = random.uniform(120, 600)
        px = orb[0] + math.cos(ang) * rad
        py = orb[1] + math.sin(ang) * rad * 0.9
        if not (0 <= px < W and 0 <= py < H):
            continue
        k = max(0.0, 1.0 - (rad - 120) / 520) ** 2
        w = random.uniform(2, 8)
        base += radial((H, W), (px, py), w, (110 * k, 190 * k, 255 * k), 2.0)

    # ---------- 手 ----------
    mask = build_mask(pts, scale)

    # 手腕往下渐隐，让手是从光里浮出来的，而不是一根断掉的手腕
    wrist_y = pts[0][1]
    ys_px = np.arange(H).reshape(H, 1).astype(np.float32)
    fade = np.clip((wrist_y + 250 - ys_px) / 210.0, 0.0, 1.0)
    m = np.asarray(mask, np.float32) / 255.0 * fade

    # 外发光
    halo = np.asarray(mask.filter(ImageFilter.GaussianBlur(46)), np.float32) / 255.0
    for i in range(3):
        base[:, :, i] += halo * color[i] * 1.05

    # 本体：从底部深蓝到上部亮青的渐变，边缘更亮（模拟受光）
    top, bottom = 0.10, 0.95
    grad = np.zeros((H, W, 3), np.float32)
    ys = np.linspace(0, 1, H).reshape(H, 1)
    for i in range(3):
        grad[:, :, i] = (color[i] * (0.35 + 0.95 * (1 - ys))).clip(0, 255)
    core = radial((H, W), (palm_cx, palm_cy - 120), 260, (150, 235, 255), 1.8) * 0.9

    body = (grad * 0.85 + core) 
    for i in range(3):
        base[:, :, i] = base[:, :, i] * (1 - m) + (body[:, :, i] + 30) * m

    # 骨架高光，让手指有起伏
    hi = Image.new("L", (W, H), 0)
    hd = ImageDraw.Draw(hi)
    for _, segments in FINGERS:
        for a, b, wa, wb in segments:
            hd.line([pts[a], pts[b]], fill=255, width=max(2, int(min(wa, wb) * 0.30)))
    hi = hi.filter(ImageFilter.GaussianBlur(6))
    hm = np.asarray(hi, np.float32) / 255.0 * m
    for i in range(3):
        base[:, :, i] += hm * (255 if i == 2 else 200) * 0.55

    # 关节亮点
    dots = Image.new("L", (W, H), 0)
    dd = ImageDraw.Draw(dots)
    for idx in (4, 8, 12, 16, 20):
        x, y = pts[idx]
        r = 7
        dd.ellipse([x - r, y - r, x + r, y + r], fill=255)
    dm = np.asarray(dots.filter(ImageFilter.GaussianBlur(3)), np.float32) / 255.0
    for i in range(3):
        base[:, :, i] += dm * (250 if i > 0 else 220)

    base = np.clip(base, 0, 255).astype(np.uint8)
    img = Image.fromarray(base, "RGB")

    # ---------- 文字 ----------
    d = ImageDraw.Draw(img)
    f_title = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 74)
    f_sub = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 44)
    f_note = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 29)
    f_code = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 25)

    def centered(text, y, font, fill):
        tw = d.textlength(text, font=font)
        d.text(((W - tw) / 2, y), text, font=font, fill=fill)

    centered(title, 88, f_title, (228, 246, 255))
    d.line([(W / 2 - 190, 196), (W / 2 + 190, 196)], fill=(min(255, color[0] + 40),
                                                          min(255, color[1] + 30),
                                                          min(255, color[2] + 10)), width=2)
    centered(subtitle, 218, f_sub, (min(255, color[0] + 60), min(255, color[1] + 50), 255))
    centered(note, 1382, f_note, (146, 174, 198))
    centered(f"GESTURE  {args.gesture}", 1452, f_code, (66, 116, 156))

    img.save(out_path)
    print(f"已生成 {out_path}  ({out_path.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
