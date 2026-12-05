#!/usr/bin/env python3
"""A car's original PS1 body and tires as a textured mesh (OpenTM2 Remastered): the base of the faithful HD cars.

    python tools/art/car_original.py work/cars/ST OUT [--damaged]

Reads <car>.DMD / .TMS (tools/art/dmd_dump.py writes them from the disc) and writes OUT/<CODE>_orig.obj, .mtl and
<CODE>_orig.png: the intact look's near body (the meshes car_parts.find calls its body and parts) and its tires, in
the car's model frame and units (X across, Y forward, Z up, as car_hd_mesh.py), each mesh in its look's place.

- The texture is an atlas of the TMS's images (each primitive's tpage bits 0..4 index the TMS, its UVs are texels of
  that image: the decomp's docs/FILE_FORMATS.md 2.7), decoded with their own CLUT; 0x0000 texels are see-through.
- Untextured primitives (F / G) get a small tile of their colour in the atlas (G: the first vertex's colour).
- Quads are the GPU's "Z" order (v0 v1 v2 v3 = top-left, top-right, bottom-left, bottom-right): triangles 0 1 2, 1 3 2.
- OBJ objects: "body" (its meshes together) and "tire_<mesh>_<k>", each tire mesh at each of its places (a wheel
  group placed by several transforms: one object each), the texture modulated by nothing (the PS1's 0x80).
"""
import argparse
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "tools" / "disc"))
from dmd_dump import Model  # noqa: E402
from car_parts import find  # noqa: E402
import tim  # noqa: E402


def tms_images(data):
    n = struct.unpack_from("<I", data, 12)[0]
    at, out = 16 + 4 * n, []
    for _ in range(n):
        size = struct.unpack_from("<I", data, at)[0]
        t, _ = tim.parse(data, at + 4)
        out.append(Image.frombytes("RGBA", (t.width, t.height), t.rgba()))
        at += 4 + (size & ~3)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("car")
    ap.add_argument("out")
    ap.add_argument("--damaged", action="store_true")
    a = ap.parse_args()
    code = Path(a.car).name.upper()
    dmd = Path(a.car + ".DMD").read_bytes()
    m = Model(dmd)
    imgs = tms_images(Path(a.car + ".TMS").read_bytes())
    _, looks = find(m)
    lk = looks[1 if a.damaged else 0]
    near = [x for x in lk["body"][-1:] + lk["parts"] if lk["band"].get(x, 0) == 0] or lk["body"][-1:]
    tires = [x for x in lk["tires"] if lk["band"].get(x, 0) == 0 and x in lk["inst"]]

    # the atlas: the TMS images side by side (padded 2 texels), then the colour tiles
    pad, x, places = 2, 0, []
    for im in imgs:
        places.append((x + pad, pad))
        x += im.width + 2 * pad
    colors, prims_by_mesh = {}, []
    for o in near + tires:
        prims_by_mesh.append((o, m.prims(o)))
        for p, hdr, vi, ctl, code_ in m.prims(o):
            if hdr[0] & 0x7F == 0 and len(vi) in (3, 4):
                cw = m.u32(p + 0x10)
                colors.setdefault(cw & 0xFFFFFF, len(colors))
    tile = 8
    cols_x = x
    W = cols_x + (len(colors) + 3) // 4 * tile * 1 + 4 * tile
    H = max([im.height for im in imgs] + [4 * tile]) + 2 * pad
    atlas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for im, (px, py) in zip(imgs, places):
        atlas.paste(im, (px, py))
        # repeat the edge texels into the pad (no bleed of the next image when filtered)
        atlas.paste(im.crop((0, 0, 1, im.height)).resize((pad, im.height)), (px - pad, py))
        atlas.paste(im.crop((im.width - 1, 0, im.width, im.height)).resize((pad, im.height)), (px + im.width, py))
    tile_at = {}
    for c, k in colors.items():
        tx, ty = cols_x + (k // 4) * tile, pad + (k % 4) * tile
        rgb = (c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF)
        rgb = tuple(min(255, v * 2) for v in rgb)  # (lit material colours: 0x80 is full)
        atlas.paste(Image.new("RGBA", (tile, tile), rgb + (255,)), (tx, ty))
        tile_at[c] = (tx + tile / 2, ty + tile / 2)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    V, VT, groups = [], [], []
    placed = [(o, prims, lk["at"].get(o, (0, 0, 0)), "body") for o, prims in prims_by_mesh if o in near]
    placed += [(o, prims, t, f"tire_{o:x}_{k}") for o, prims in prims_by_mesh if o in tires
               for k, t in enumerate(dict.fromkeys(lk["inst"][o]))]
    for o, prims, off, name in placed:
        vo = m.off(m.u32(o + 4))
        nv = max(max(p[2]) for p in prims) + 1
        base = len(V)
        V += [tuple(struct.unpack_from("<hhh", dmd, vo + 8 * i)[j] + off[j] for j in range(3)) for i in range(nv)]
        faces = []
        for p, hdr, vi, ctl, code_ in prims:
            if len(vi) not in (3, 4):
                continue
            T, C = hdr[0] & 0x7F, hdr[1]
            if T:
                tw = [m.u32(p + 0x10 + 4 * C + 4 * i) for i in range(T)]
                page = (tw[1] >> 16) & 0x1F
                px, py = places[min(page, len(places) - 1)]
                uv = [(px + (w & 0xFF) + 0.5, py + ((w >> 8) & 0xFF) + 0.5) for w in tw]
            else:
                c = tile_at[m.u32(p + 0x10) & 0xFFFFFF]
                uv = [c] * len(vi)
            t0 = len(VT)
            VT += [(u / W, 1 - v / H) for u, v in uv]
            tri = [(0, 1, 2), (1, 3, 2)] if len(vi) == 4 else [(0, 1, 2)]
            for t in tri:
                # PS1 front faces wind clockwise on screen; OBJ's are counter-clockwise: reversed
                faces.append([(base + vi[k] + 1, t0 + k + 1) for k in t[::-1]])
        groups.append((name, faces))
    atlas.save(out / f"{code}_orig.png")
    (out / f"{code}_orig.mtl").write_text(f"newmtl orig\nKd 1 1 1\nmap_Kd {code}_orig.png\n")
    lines = [f"mtllib {code}_orig.mtl"] + [f"v {x} {y} {z}" for x, y, z in V] + [f"vt {u:.6f} {v:.6f}" for u, v in VT]
    merged = {}
    for name, faces in groups:  # (the body's meshes as one object)
        merged.setdefault(name, []).extend(faces)
    for name, faces in merged.items():
        lines += [f"o {name}", "usemtl orig"] + ["f " + " ".join(f"{a}/{b}" for a, b in f) for f in faces]
    (out / f"{code}_orig.obj").write_text("\n".join(lines) + "\n")
    v = np.array(V, float)
    print(f"{code}: {len(near)} body meshes, {len(tires)} tires, {len(V)} vertices, "
          f"{sum(len(f) for _, f in groups)} triangles, box {v.min(0)} .. {v.max(0)}, atlas {W}x{H}")


if __name__ == "__main__":
    main()
