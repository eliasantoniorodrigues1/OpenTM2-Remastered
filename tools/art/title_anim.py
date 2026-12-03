#!/usr/bin/env python3
"""The animated title (OpenTM2-Remastered): a seamless loop made from the title picture, its flames alive.

    python tools/art/title_anim.py TITLE_4X.png TITLE_640.png OUT_DIR [--size 1280x960] [--seconds 4] [--fps 30]

TITLE_4X is the HD title picture; TITLE_640 the picture its flames and chrome are found on (the HD picture itself gives
the finest masks; the 640 one gives blocky edges once scaled up). Each frame: the picture with its painted flames dimmed, then procedural fire over them (tileable noise
scrolled up a whole tile per loop, so the last frame meets the first), embers rising from the flames on periodic paths,
and a light sweeping across the chrome letters once a loop. The logo's own pixels are never moved: only light is added.
Writes OUT_DIR/frame_NNNN.png.
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter


def tile_noise(h, w, beta, rng):
    """Noise that tiles in both directions (random phases, a 1/f^beta spectrum), in 0..1."""
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.rfftfreq(w)[None, :]
    f = np.sqrt(fx * fx + fy * fy)
    f[0, 0] = 1
    amp = f ** (-beta / 2)
    amp[0, 0] = 0
    spec = amp * np.exp(2j * np.pi * rng.random(amp.shape))
    n = np.fft.irfft2(spec, s=(h, w))
    n = (n - n.min()) / (n.max() - n.min())
    return n.astype(np.float32)


def blur(a, r):
    im = Image.fromarray(np.clip(a * 255, 0, 255).astype(np.uint8))
    return np.asarray(im.filter(ImageFilter.GaussianBlur(r)), dtype=np.float32) / 255


def fire_palette(i):
    """Intensity 0..1 to emitted light: dark red, orange, yellow, near white."""
    i = np.clip(i, 0, 1)[..., None]
    stops = np.array([[0, 0, 0], [0.55, 0.06, 0.0], [1.0, 0.38, 0.03], [1.0, 0.75, 0.2], [1.0, 0.97, 0.8]], np.float32)
    pos = np.array([0, 0.3, 0.55, 0.8, 1.0], np.float32)
    out = np.zeros(i.shape[:-1] + (3,), np.float32)
    for k in range(len(pos) - 1):
        t = np.clip((i[..., 0] - pos[k]) / (pos[k + 1] - pos[k]), 0, 1)[..., None]
        inside = ((i[..., 0] >= pos[k]) & (i[..., 0] <= pos[k + 1]))[..., None]
        out = np.where(inside, stops[k] * (1 - t) + stops[k + 1] * t, out)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("title_4x")
    ap.add_argument("title_640")
    ap.add_argument("out")
    ap.add_argument("--size", default="1280x960")
    ap.add_argument("--seconds", type=float, default=4.0)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--fire", type=float, default=0.6, help="the live fire's strength")
    ap.add_argument("--dim", type=float, default=0.3, help="how much the painted flames are dimmed under it")
    a = ap.parse_args()
    W, H = map(int, a.size.split("x"))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(a.seed)

    base = np.asarray(Image.open(a.title_4x).convert("RGB").resize((W, H), Image.LANCZOS), np.float32) / 255
    small = Image.open(a.title_640).convert("RGB").resize((W, H), Image.LANCZOS)
    hsv = np.asarray(small.convert("HSV"), np.float32) / 255
    rgb = np.asarray(small, np.float32) / 255
    hue, sat, val = hsv[..., 0] * 360, hsv[..., 1], hsv[..., 2]
    # the painted flames: orange to yellow, saturated, lit (the clown's red nose and blue eyes are not)
    flame = ((hue > 12) & (hue < 58) & (sat > 0.45) & (val > 0.25)).astype(np.float32)
    flame = np.asarray(Image.fromarray((flame * 255).astype(np.uint8)).resize((W, H), Image.BILINEAR), np.float32) / 255
    fuel = blur(flame, 6)
    # the chrome letters: bright and grey (the copyright line at the bottom kept out)
    chrome = ((sat < 0.22) & (val > 0.45)).astype(np.float32)
    chrome[int(0.83 * chrome.shape[0]):] = 0
    chrome = blur(np.asarray(Image.fromarray((chrome * 255).astype(np.uint8)).resize((W, H), Image.BILINEAR),
                             np.float32) / 255, 3)

    # flames reach up from their fuel: the fuel smeared upward, fading with the height
    reach = int(0.06 * H)
    lift = fuel.copy()
    for d in range(1, reach, 2):
        shifted = np.zeros_like(fuel)
        shifted[:-d] = fuel[d:]
        lift = np.maximum(lift, shifted * (1 - d / reach))
    lift = blur(lift, 4)

    n_frames = int(round(a.seconds * a.fps))
    tile_h = H  # scrolled up one whole tile per loop (a seamless loop)
    n1 = tile_noise(tile_h, W, 2.8, rng)
    n2 = tile_noise(tile_h, W, 2.2, rng)
    warp = tile_noise(tile_h, W, 2.6, rng)

    # embers: born on the flames, rising on a periodic path (each its own phase), flickering
    ys, xs = np.nonzero(fuel > 0.35)
    pick = rng.choice(len(xs), size=min(260, len(xs)), replace=False)
    ex, ey = xs[pick].astype(np.float32), ys[pick].astype(np.float32)
    phase = rng.random(len(pick)).astype(np.float32)
    rise = (0.12 + 0.18 * rng.random(len(pick))).astype(np.float32) * H
    sway = (6 + 10 * rng.random(len(pick))).astype(np.float32)
    size = (1.0 + 1.6 * rng.random(len(pick))).astype(np.float32)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    diag = (xx + yy * 0.6) / (W + H * 0.6)

    dim = 1 - a.dim * fuel[..., None]  # the painted flames dimmed: the live ones replace them
    for f in range(n_frames):
        t = f / n_frames
        s1 = int(round(t * tile_h)) % tile_h
        s2 = int(round(2 * t * tile_h)) % tile_h
        sw = int(round(t * tile_h)) % tile_h
        w = np.roll(warp, -sw, axis=0)
        dx = ((w - 0.5) * 18).astype(np.int32)
        cols = (np.arange(W)[None, :] + dx) % W
        a1 = np.roll(n1, -s1, axis=0)[np.arange(H)[:, None], cols]
        a2 = np.roll(n2, -s2, axis=0)[np.arange(H)[:, None], cols]
        turb = 0.65 * a1 + 0.35 * a2
        inten = lift * np.clip((turb - 0.32) * 2.4, 0, 1)
        inten = np.clip(inten * 1.25 + fuel * 0.25, 0, 1)
        light = fire_palette(inten) * inten[..., None] * 1.1 * a.fire

        glow = np.zeros((H, W), np.float32)
        p = (t + phase) % 1.0
        px = ex + np.sin((p + phase) * 2 * np.pi) * sway
        py = ey - p * rise
        alpha = np.sin(p * np.pi) * (0.6 + 0.4 * np.sin(2 * np.pi * (3 * t + phase * 5)) ** 2)
        for x0, y0, al, sz in zip(px, py, alpha, size):
            xi, yi = int(x0), int(y0)
            if not (3 <= xi < W - 3 and 3 <= yi < H - 3):
                continue
            r = 3
            patch = np.exp(-((xx[yi - r:yi + r + 1, xi - r:xi + r + 1] - x0) ** 2 +
                             (yy[yi - r:yi + r + 1, xi - r:xi + r + 1] - y0) ** 2) / (2 * sz * sz))
            glow[yi - r:yi + r + 1, xi - r:xi + r + 1] += patch * al
        embers = glow[..., None] * np.array([1.0, 0.55, 0.15], np.float32) * 1.4 * min(1.0, a.fire * 1.5)

        # a light across the chrome, once a loop (the first half), then rest
        g = np.exp(-(((diag - (t * 2.2 - 0.3)) / 0.035) ** 2)) if t < 0.6 else np.zeros_like(diag)
        sweep = (chrome * g * 0.25)[..., None]

        frame = base * dim + light + embers + sweep
        Image.fromarray((np.clip(frame, 0, 1) * 255 + 0.5).astype(np.uint8)).save(out / f"frame_{f:04d}.png")
    print(f"{n_frames} frames -> {out}")


if __name__ == "__main__":
    main()
