#!/usr/bin/env python3
"""A quick software render of a textured .glb from a few angles (no GPU): painter's order, per-face texture color and
a simple light, to look at a generated model.

    python tools/art/glb_preview.py model.glb out.png [--size 512]
"""
import argparse

import numpy as np
import trimesh
from PIL import Image, ImageDraw


def render(mesh, colors, yaw, pitch, size):
    v = mesh.vertices - mesh.bounds.mean(0)
    v = v / np.abs(v).max()
    cy, sy, cp, sp = np.cos(yaw), np.sin(yaw), np.cos(pitch), np.sin(pitch)
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    p = v @ ry.T @ rx.T
    n = mesh.face_normals @ ry.T @ rx.T
    light = np.clip(n @ np.array([0.3, 0.6, 0.75]) / 1.0, 0, 1) * 0.65 + 0.35
    img = Image.new("RGB", (size, size), (235, 235, 238))
    d = ImageDraw.Draw(img)
    depth = p[mesh.faces][:, :, 2].mean(1)
    for f in np.argsort(-depth):
        if n[f, 2] > 0.05:
            continue  # facing away (the camera looks down -z... toward +z here)
        tri = p[mesh.faces[f]]
        pts = [(size / 2 + x * size * 0.45, size / 2 - y * size * 0.45) for x, y, _ in tri]
        c = tuple(int(min(255, ch * light[f])) for ch in colors[f])
        d.polygon(pts, fill=c)
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("glb")
    ap.add_argument("out")
    ap.add_argument("--size", type=int, default=512)
    a = ap.parse_args()
    scene = trimesh.load(a.glb, force="scene")
    mesh = trimesh.util.concatenate([g for g in scene.dump() if isinstance(g, trimesh.Trimesh)])
    try:
        tex = np.asarray(mesh.visual.material.baseColorTexture.convert("RGB"))
        uv = mesh.visual.uv[mesh.faces].mean(1)
        h, w = tex.shape[:2]
        colors = tex[np.clip(((1 - uv[:, 1]) * (h - 1)).astype(int), 0, h - 1), np.clip((uv[:, 0] * (w - 1)).astype(int), 0, w - 1)]
    except Exception:
        colors = np.full((len(mesh.faces), 3), 180)
    views = [render(mesh, colors, y, p, a.size) for y, p in ((0.6, 0.35), (2.5, 0.3), (-1.57, 0.0), (0.0, 1.4))]
    out = Image.new("RGB", (a.size * 2, a.size * 2))
    for i, im in enumerate(views):
        out.paste(im, ((i % 2) * a.size, (i // 2) * a.size))
    out.save(a.out)
    print(f"{len(mesh.faces)} faces, extents {np.round(mesh.extents, 3)} -> {a.out}")


if __name__ == "__main__":
    main()
