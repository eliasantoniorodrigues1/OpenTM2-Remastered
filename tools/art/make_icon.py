#!/usr/bin/env python3
"""The remaster's icon (OpenTM2-Remastered): chrome "TM2" lettering lit by fire, "REMASTERED" under it, on a dark
rounded square. Drawn from scratch (fonts and gradients: no game art), so it is kept in the repository.

    python -I tools/art/make_icon.py [--font FONT.ttf/otf]

Writes assets/icon/remaster.ico (16-256: the small sizes "TM2" alone, larger) and docs/images/remaster-icon.png
(1024, for launchers). Needs Pillow and numpy.
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
FONTS = ["/usr/share/fonts/opentype/urw-base35/NimbusSansNarrow-Bold.otf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def font(path, size):
    for p in [path] + FONTS:
        if p and Path(p).exists():
            return ImageFont.truetype(p, size)
    raise SystemExit("no bold font found: pass --font")


def text_mask(n, txt, f, cy, tracking=0):
    """the text, centered at height cy, as a 0..1 mask"""
    m = Image.new("L", (n, n))
    d = ImageDraw.Draw(m)
    widths = [d.textlength(ch, font=f) for ch in txt]
    total = sum(widths) + tracking * (len(txt) - 1)
    x = (n - total) / 2
    top, bottom = f.getbbox(txt)[1], f.getbbox(txt)[3]
    y = cy - (top + bottom) / 2
    for ch, w in zip(txt, widths):
        d.text((x, y), ch, font=f, fill=255)
        x += w + tracking
    return np.asarray(m, np.float32) / 255


def blur(a, r):
    return np.asarray(Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(r)),
                      np.float32) / 255


def draw(n, font_path, small=False):
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32) / n
    # the plate: a dark rounded square, warm at the bottom (the fire under the letters)
    plate = Image.new("L", (n, n))
    ImageDraw.Draw(plate).rounded_rectangle([0, 0, n - 1, n - 1], radius=int(n * 0.18), fill=255)
    alpha = np.asarray(plate, np.float32) / 255
    base = np.stack([0.06 + 0.02 * yy, 0.055 + 0.01 * yy, 0.06 + 0.0 * yy], -1)
    heat = np.exp(-(((xx - 0.5) / 0.42) ** 2 + ((yy - 0.95) / 0.38) ** 2))
    base += heat[..., None] * np.array([0.85, 0.28, 0.03])
    # embers: soft dots drifting up from the bottom (fixed seed: the same icon every time)
    rng = np.random.default_rng(3)
    emb = np.zeros((n, n), np.float32)
    if not small:
        for _ in range(38):
            ex, ey = rng.uniform(0.08, 0.92), rng.uniform(0.05, 0.95)
            r = rng.uniform(0.004, 0.011)
            emb += np.exp(-(((xx - ex) ** 2 + (yy - ey) ** 2) / (2 * r * r))) * rng.uniform(0.3, 1) * (ey > 0.55)
    base += np.clip(emb, 0, 1)[..., None] * np.array([1.0, 0.6, 0.2])

    # TM2: chrome (bands of light and dark down the letters), a dark rim, a fire glow around
    big = font(font_path, int(n * (0.56 if small else 0.50)))
    cy = n * (0.47 if small else 0.40)
    tm = text_mask(n, "TM2", big, cy, tracking=n * 0.01)
    rim = np.clip(blur(tm, n * 0.012) * 3, 0, 1)
    glow = blur(tm, n * 0.05)
    base = base * (1 - np.clip(glow * 1.4, 0, 0.6)[..., None]) + glow[..., None] * np.array([1.0, 0.42, 0.05]) * 0.9
    base = base * (1 - rim[..., None]) + rim[..., None] * np.array([0.02, 0.02, 0.03])
    top, bot = cy - n * 0.17, cy + n * 0.17
    t = np.clip((yy * n - top) / (bot - top), 0, 1)
    chrome = (1.0 - 0.75 * t + 0.6 * np.exp(-((t - 0.53) / 0.04) ** 2) - 0.35 * np.exp(-((t - 0.47) / 0.035) ** 2)
              + 0.45 * t * t)
    metal = np.stack([chrome, chrome * 0.98, chrome * 1.04], -1)
    metal += np.clip(1 - t, 0, 1)[..., None] * np.array([0.0, 0.0, 0.05])  # a cool sky in the top half
    metal += np.clip(t - 0.55, 0, 1)[..., None] * np.array([0.6, 0.25, 0.0])  # the fire's light in the bottom
    base = base * (1 - tm[..., None]) + metal * tm[..., None]

    if not small:  # REMASTERED: white letters on a dark bar edged in orange
        sub = font(font_path, int(n * 0.105))
        sy = n * 0.76
        d = np.maximum(np.abs(yy * n - sy) / (n * 0.075), np.abs(xx - 0.5) / 0.42)
        edge = blur((d < 1).astype(np.float32), n * 0.004)
        inner = blur((d < 0.93).astype(np.float32), n * 0.004)
        base = base * (1 - edge[..., None]) + edge[..., None] * np.array([1.0, 0.5, 0.08])
        base = base * (1 - inner[..., None]) + inner[..., None] * np.array([0.07, 0.05, 0.05])
        rm = text_mask(n, "REMASTERED", sub, sy, tracking=n * 0.012)
        base = base * (1 - rm[..., None]) + np.array([1.0, 0.97, 0.92]) * rm[..., None]

    rgba = np.dstack([np.clip(base, 0, 1), alpha])
    return Image.fromarray((rgba * 255 + 0.5).astype(np.uint8), "RGBA")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--font")
    a = ap.parse_args()
    big = draw(1024, a.font)
    (ROOT / "docs/images").mkdir(exist_ok=True)
    big.save(ROOT / "docs/images/remaster-icon.png")
    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = []
    for s in sizes:  # each size drawn at 4x and reduced (the small ones without the subtitle)
        imgs.append(draw(s * 4, a.font, small=s < 48).resize((s, s), Image.LANCZOS))
    imgs[-1].save(ROOT / "assets/icon/remaster.ico", sizes=[(s, s) for s in sizes], append_images=imgs[:-1])
    print("assets/icon/remaster.ico, docs/images/remaster-icon.png")


if __name__ == "__main__":
    main()
