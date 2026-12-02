#!/usr/bin/env python3
"""A car skin from a textured 3D model (OpenTM2 Remastered): the car's near body replaced by a .glb mesh.

    python tools/art/car_from_glb.py --glb roadkill.glb --car work/cars/RK --out mods/skins/roadkill-hd \
        [--faces 1500] [--pages 8] [--yaw 0] [--flip-up]

Reads the car's own DMD / TMS (tools/art/dmd_dump.py writes them from the disc) and a .glb (one mesh, a base color
texture, UVs: TRELLIS.2's output). Writes car.dmd, car.tms and mod.ini, a skin of that car (docs/MODDING.md 5):

- the mesh is turned so its longest axis is the car's length (Y forward), its shortest the height (Z up; --flip-up
  if it comes out upside down, --yaw 180 if backwards), and scaled into the original near body's box;
- its texture is baked again into pages of 128 x 128 8-bit images (each triangle inside one page: the PS1's
  texture words reach one image), added after the car's own images in the TMS with new keys;
- the DMD gets, at its end, a group holding the new mesh (lit, per-vertex normals: GT3 records, its primitives
  right after its header as the port requires, vplus/precise.c) and the original near mesh hidden under it (its
  object id still registered at load); the near LOD record points at that group; the original tires are hidden
  (the new body has its own wheels).

Format: the decomp's docs/FILE_FORMATS.md 2 and 3 (references/TM2-Decomp).
"""
import argparse
import os
import struct
import sys
from pathlib import Path

import numpy as np
import trimesh
import xatlas
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dmd_dump import Model  # noqa: E402

BASE = 0x80019C40
PAGE = 128


def bake(mesh_src, tex, uv_old, faces, new_uv, vmap, atlas_idx, pages):
    """Each page's pixels from the old texture: per triangle, every texel inside its new UVs takes the old UV's color."""
    tex = np.asarray(tex.convert("RGB"), dtype=np.float32)
    th, tw = tex.shape[:2]
    out = np.zeros((pages, PAGE, PAGE, 3), np.float32)
    filled = np.zeros((pages, PAGE, PAGE), bool)
    for f in range(len(faces)):
        tri_new = new_uv[faces[f]] * PAGE - 0.5           # page pixels
        tri_old = uv_old[vmap[faces[f]]]                   # old UVs (0..1)
        page = atlas_idx[f]
        x0, y0 = np.floor(tri_new.min(0)).astype(int) - 1
        x1, y1 = np.ceil(tri_new.max(0)).astype(int) + 1
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, PAGE - 1), min(y1, PAGE - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        p = np.stack([xs.ravel(), ys.ravel()], 1).astype(np.float32)
        a, b, c = tri_new
        m = np.array([[b[0] - a[0], c[0] - a[0]], [b[1] - a[1], c[1] - a[1]]])
        if abs(np.linalg.det(m)) < 1e-9:
            continue
        l12 = np.linalg.solve(m, (p - a).T).T
        l0 = 1 - l12.sum(1)
        bary = np.c_[l0, l12]
        inside = (bary >= -0.08).all(1)  # (a little past the edges: no seams between charts)
        bary = np.clip(bary[inside], 0, 1)
        bary /= bary.sum(1, keepdims=True)
        uv = bary @ tri_old
        sx = np.clip(uv[:, 0] * (tw - 1), 0, tw - 1)
        sy = np.clip((1 - uv[:, 1]) * (th - 1), 0, th - 1)
        col = tex[sy.astype(int), sx.astype(int)]
        px = p[inside].astype(int)
        out[page, px[:, 1], px[:, 0]] = col
        filled[page, px[:, 1], px[:, 0]] = True
    for k in range(pages):  # empty texels: the nearest filled color (no dark seams at the 8-bit UVs' rounding)
        for _ in range(6):
            img, f = out[k], filled[k]
            grow = np.zeros_like(img)
            cnt = np.zeros(f.shape, np.float32)
            for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                sh = np.roll(np.roll(f, dy, 0), dx, 1)
                grow += np.roll(np.roll(img, dy, 0), dx, 1) * sh[..., None]
                cnt += sh
            new = (~f) & (cnt > 0)
            img[new] = grow[new] / cnt[new][:, None]
            f |= new
    return out


def tim8(rgb):
    """An 8-bit TIM (256-color CLUT) of an RGB image, PS1 BGR555, no see-through color."""
    im = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = im.getpalette()[:768] + [0] * max(0, 768 - len(im.getpalette()[:768]))
    clut = []
    for i in range(256):
        r, g, b = (v >> 3 for v in pal[i * 3:i * 3 + 3])
        c = r | g << 5 | b << 10
        clut.append(c or 0x0421)  # (0x0000 is see-through: a near black instead)
    pix = bytes(np.asarray(im, dtype=np.uint8).ravel())
    w, h = im.size
    return (struct.pack("<II", 0x10, 0x09) + struct.pack("<IHHHH", 12 + 512, 0, 0, 256, 1) + struct.pack("<256H", *clut)
            + struct.pack("<IHHHH", 12 + len(pix), 0, 0, w // 2, h) + pix)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--glb", required=True)
    ap.add_argument("--car", required=True, help="the car's DMD / TMS without extension (work/cars/RK)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", default="Roadkill HD")
    ap.add_argument("--base", default="Roadkill")
    ap.add_argument("--faces", type=int, default=1500)
    ap.add_argument("--pages", type=int, default=8, help="most texture pages (128 x 128, 8-bit)")
    ap.add_argument("--yaw", type=float, default=0.0)
    ap.add_argument("--flip-up", action="store_true")
    ap.add_argument("--near-mesh", type=lambda s: int(s, 0), default=0x2610)
    ap.add_argument("--near-lod", type=lambda s: int(s, 0), default=0x3268)
    ap.add_argument("--all-lods", action="store_true", help="every distance band draws the new body (not only the near one)")
    ap.add_argument("--tires", type=lambda s: int(s, 0), default=0x36b8, help="the tires' group, hidden (0: kept)")
    a = ap.parse_args()

    dmd = bytearray(Path(a.car + ".DMD").read_bytes())
    tms = bytearray(Path(a.car + ".TMS").read_bytes())
    model = Model(bytes(dmd))

    # the original near body's box
    vo = model.off(model.u32(a.near_mesh + 4))
    nv = max(max(p[2]) for p in model.prims(a.near_mesh)) + 1
    ov = np.array([struct.unpack_from("<hhh", dmd, vo + 8 * i) for i in range(nv)], np.float32)
    lo, hi = ov.min(0), ov.max(0)

    # the new mesh: one geometry, its texture and UVs
    scene = trimesh.load(a.glb, force="scene")
    geom = trimesh.util.concatenate([g for g in scene.dump() if isinstance(g, trimesh.Trimesh)])
    mat = geom.visual.material
    tex = getattr(mat, "baseColorTexture", None) or getattr(mat, "image", None)
    if tex is None:
        sys.exit("the .glb has no base color texture")
    uv_old = np.asarray(geom.visual.uv, np.float32)
    if len(geom.faces) > a.faces * 1.05:
        sys.exit(f"{len(geom.faces)} faces: decimate it to about {a.faces} first (ComfyUI's DecimateMesh)")
    v = np.asarray(geom.vertices, np.float64)
    # axes: length = the longest extent (Y), height = the shortest (Z), width the other (X)
    ext = v.max(0) - v.min(0)
    order = np.argsort(ext)               # small .. large
    v = v[:, [order[1], order[2], order[0]]]
    if a.flip_up:
        v[:, 2] = -v[:, 2]
        v[:, 0] = -v[:, 0]
    if a.yaw:
        t = np.radians(a.yaw)
        v[:, :2] = v[:, :2] @ np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]])
    vmin, vmax = v.min(0), v.max(0)
    v = (v - vmin) / (vmax - vmin) * (hi - lo) + lo   # into the original box (each axis)
    faces = np.asarray(geom.faces)
    # (a mirror flips the winding: keep it counted so the backface test can stay on later)
    nrm = trimesh.Trimesh(v, faces, process=False).vertex_normals

    # pages: charts packed into 128 x 128 atlases
    atlas = xatlas.Atlas()
    atlas.add_mesh(v.astype(np.float32), faces.astype(np.uint32))
    co, po = xatlas.ChartOptions(), xatlas.PackOptions()
    po.resolution = PAGE
    po.padding = 2
    po.bilinear = True
    po.bruteForce = False
    po.texels_per_unit = 0.0
    total_area = trimesh.Trimesh(v, faces, process=False).area
    po.texels_per_unit = float(np.sqrt(a.pages * PAGE * PAGE * 0.55 / max(total_area, 1e-6)))
    atlas.generate(co, po)
    vmap, nf, nuv = atlas[0]
    pages = atlas.atlas_count
    print(f"{len(nf)} triangles, {len(vmap)} vertices after the charts' seams, {pages} pages of {PAGE}x{PAGE}")
    if pages > 20:
        sys.exit("too many pages: fewer --faces or a lower density")
    # each face's page: the atlas index of its first vertex (get_mesh_vertex_assignment: atlas, chart)
    face_page = np.asarray(atlas.get_mesh_vertex_assignment(0)[0])[nf[:, 0]].astype(int)
    v2, n2 = v[vmap], nrm[vmap]

    pix = bake(None, tex, uv_old, nf, nuv, vmap, face_page, pages)

    # TMS: the car's own images, then the pages
    count = struct.unpack_from("<I", tms, 12)[0]
    keys = list(struct.unpack_from(f"<{count}I", tms, 16))
    entries = bytes(tms[16 + 4 * count:])
    new_tims = [tim8(pix[k]) for k in range(pages)]
    new_keys = [0x52484400 + k for k in range(pages)]  # 'RHD' + page: keys no other file uses
    first_page = count
    tms_out = struct.pack("<IIII", 0x50535854, 0x43, struct.unpack_from("<I", tms, 8)[0], count + pages)
    tms_out += struct.pack(f"<{count + pages}I", *(keys + new_keys)) + entries
    for t in new_tims:
        tms_out += struct.pack("<I", len(t)) + t
    if count + pages > 32:
        sys.exit("more than 32 images in the TMS")

    # DMD: [group G: new mesh, hidden group H][mesh + its primitives][vertices][normals]
    end = (len(dmd) + 3) & ~3
    dmd += bytes(end - len(dmd))
    P = lambda off: BASE + off  # noqa: E731
    g_at = end
    h_at = g_at + 24 + 8
    mesh_at = h_at + 24 + 4
    prims = bytearray()
    q = np.clip(np.round(v2), -32768, 32767).astype(int)
    nq = np.clip(np.round(n2 * 4096), -4096, 4096).astype(int)
    for f, page in zip(nf, face_page):
        uvs = np.clip(np.round(nuv[f] * PAGE - 0.5), 0, PAGE - 1).astype(int)
        uv_px = [(int(u), int(PAGE - 1 - vv)) if False else (int(u), int(vv)) for u, vv in uvs]
        tpage = (first_page + int(page)) | 1 << 7       # image index, 8-bit
        ctl = 3 << 16 | 3 << 19 | 3 << 22 | 4 << 24 | 1 << 28 | 1 << 31
        rec = struct.pack("<BBBBhhhh", 3, 1, 10, 9, int(f[0]), int(f[1]), int(f[2]), 0)
        rec += struct.pack("<I", ctl)
        rec += struct.pack("<I", 0x347F7F7F)                                   # GT3, the material color
        rec += struct.pack("<I", uv_px[0][0] | uv_px[0][1] << 8)              # uv0 | CLUT (0: the remap writes it)
        rec += struct.pack("<I", uv_px[1][0] | uv_px[1][1] << 8 | tpage << 16)
        rec += struct.pack("<I", uv_px[2][0] | uv_px[2][1] << 8)
        rec += struct.pack("<hhhh", int(f[0]), int(f[1]), int(f[2]), 0)        # the normal indices
        prims += rec
    verts_at = mesh_at + 44 + len(prims)
    norms_at = verts_at + 8 * len(q)
    r = int(np.ceil(np.linalg.norm(q, axis=1).max()))
    g = struct.pack("<BBH3iiBBH", 1, 0, 0, 0, 0, 0, r, 2, 0, 0) + struct.pack("<2I", P(mesh_at), P(h_at))
    hgrp = struct.pack("<BBH3iiBBH", 1, 0, 0, 0, 0, 0, 0, 1, 2, 0) + struct.pack("<I", P(a.near_mesh))
    mesh = struct.pack("<BBHIIII", 0, 0, 0, P(verts_at), P(norms_at), P(mesh_at + 44), len(nf))
    mesh += struct.pack("<IHH4i", 0x00010000, 0x2000, 0, 0, 0, 0, r)
    assert len(g) == 32 and len(hgrp) == 28 and len(mesh) == 44
    dmd += g + hgrp + mesh + prims
    for x, y, z in q:
        dmd += struct.pack("<hhhh", int(x), int(y), int(z), 0)
    for x, y, z in nq:
        dmd += struct.pack("<hhhh", int(x), int(y), int(z), 0)
    # the near LOD record's child: the new group
    lod = a.near_lod
    nrec = model.s32(lod + 0x10)
    recs = [model.off(model.u32(lod + 0x14 + 4 * i)) for i in range(nrec)]
    near = [rr for rr in recs if model.u32(rr + 4) == 0]
    if len(near) != 1 or model.off(model.u32(near[0] + 8)) != a.near_mesh:
        sys.exit("the near LOD record does not hold the near mesh: check --near-lod / --near-mesh")
    for rr in (recs if a.all_lods else near):
        struct.pack_into("<I", dmd, rr + 8, P(g_at))
    if a.tires:
        dmd[a.tires + 0x15] |= 2  # hidden
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "car.dmd").write_bytes(bytes(dmd))
    (out / "car.tms").write_bytes(tms_out)
    ini = out / "mod.ini"
    if not ini.exists():
        ini.write_text("[mod]\nid = %s\nuid = %s\nname = %s\nkind = skin\nversion = 1.0\nauthor = OpenTM2 Remastered\n"
                       "game_version = 1\nrequires =\n\n[skin]\ncar = %s\n" % (out.name, os.urandom(16).hex(), a.name, a.base))
    for k in range(pages):
        Image.fromarray(np.clip(pix[k], 0, 255).astype(np.uint8)).save(out / f"page{k}.png")
    print(f"car.dmd {len(dmd)} bytes ({len(nf)} triangles, {len(q)} vertices, radius {r}), car.tms {len(tms_out)} bytes "
          f"({count} + {pages} images) -> {out}")


if __name__ == "__main__":
    main()
