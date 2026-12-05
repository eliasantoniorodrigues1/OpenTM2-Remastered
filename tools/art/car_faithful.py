#!/usr/bin/env python3
"""A faithful HD car (OpenTM2 Remastered): the original PS1 body rebuilt in Blender, written for the native car renderer
(src/vplus/hd_cars.c) as <out>/<CODE>.hdm plus <CODE>.jpg.

    python tools/art/car_faithful.py --car work/cars/ST --glb ST_hd.glb --out work/cars/hd

The steps (each tool's own notes say more):
1. tools/art/car_original.py work/cars/ST DIR: the original body and tires with their texture atlas (DIR/ST_orig.*).
2. The atlas in HD, its layout kept (each TMS image upscaled 4x-UltraSharp, the body's lightly repainted by Z-Image
   Turbo: the same picture, sharper).
3. blender -b -P tools/art/car_faithful_build.py -- DIR/ST_orig.obj HD_ATLAS.png ST_hd.glb: bevelled body, real tires.
4. This: the .glb (car_faithful_build.py keeps the model frame: X across, Y forward, Z up, model units; no fitting
   needed, unlike car_hd_mesh.py's generated meshes) into the .hdm, its objects named body and wheel_<n>, each
   wheel's kind (1 steers, 2 turns only) and centre its "kind" and "pivot" extras. The signatures are car_hd_mesh.py's (the same meshes are replaced).

HDM4 (src/vplus/hd_cars.c): car select's models too. --menus DIR: DIR/CARSEL.DMD and AICARSEL.DMD (the disc's
SHELLDB1 files; tools/art/car_faithful.py --extract-menus DISC DIR writes them): each one's model of this car is found
(menu_models) and drawn as the HD body moved the same, its tires taken out.
"""
import argparse
import json
import struct
import sys
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dmd_dump import Model  # noqa: E402
from car_hd_mesh import replaced, sig  # noqa: E402
from car_parts import offset_of  # noqa: E402


def used_verts(m, o):
    """the vertices a mesh's primitives use (model units, its frame)"""
    vo = m.off(m.u32(o + 4))
    idx = sorted({i for p in m.prims(o) for i in p[2] if i >= 0})
    return np.array([struct.unpack_from("<hhh", m.d, vo + 8 * i) for i in idx], np.float32)


CAROUSEL = ["HH", "OT", "WH", "MG", "PV", "TH", "SP", "RK", "IR", "AX", "FL", "HS", "ST", "MN"]  # (car select's order)


def menu_models(path, m, near, code):
    """(signature, place) of a menu DMD's model of this car, and the signatures of its tires there. The menus' cars are
    the carousel (the select node with the most children: CARSEL.DMD's 14 in CAROUSEL's order, AICARSEL.DMD's first
    12), one child each; their models are close to the game's but not the same (more or fewer primitives, a piece
    apart): the child's mesh nearest the game's near body in primitives and size is the body; its place by the two
    bodies' boxes (the centre across and along, the bottom: car select's Sweet Tooth sits 13 forward and 16 up); its
    tires (wheel pictures, flat across, and the meshes of 8 primitives and more at the bottom) and the body's other
    large pieces (30 and more: Mr. Grimm's rider, Minion's turret: the HD body has them) taken out too; its flat
    shadow and the rest (lights, an arm) kept."""
    if not path.exists() or code not in CAROUSEL:
        return [], []
    d = path.read_bytes()
    mm = Model(d)
    sels, seen = [], set()

    def find_sel(o):
        if o in seen or o >= len(d):
            return
        seen.add(o)
        if mm.d[o] == 9:
            sels.append(o)
        for ch in mm.children(o):
            find_sel(ch)
    for r in mm.roots:
        if r:
            find_sel(mm.off(r))
    if not sels:
        return [], []
    kids = mm.children(max(sels, key=lambda o: len(mm.children(o))))
    if CAROUSEL.index(code) >= len(kids):
        return [], []

    def meshes(o, t, acc):
        k = mm.d[o]
        if k in (4, 5):
            t = tuple(a + b for a, b in zip(t, offset_of(mm, o)))
        if k == 0:
            acc.append((o, t))
        for ch in mm.children(o):
            meshes(ch, t, acc)
        return acc
    gv = used_verts(m, near)
    gsize, gn = gv.max(0) - gv.min(0), m.u32(near + 0x10)
    ms = [(o, t, used_verts(mm, o) + np.array(t, np.float32)) for o, t in meshes(kids[CAROUSEL.index(code)], (0, 0, 0), [])]
    ms = [x for x in ms if len(x[2])]

    def score(x):
        v = x[2]
        return abs(mm.u32(x[0] + 0x10) - gn) / max(gn, 1) + np.abs((v.max(0) - v.min(0)) - gsize).sum() / gsize.sum()
    main = min(ms, key=score) if ms else None
    if main is None or score(main) > 0.35:
        print(f"{path.name}: no model of this car")
        return [], []
    v = main[2]
    place = np.array([(v[:, 0].min() + v[:, 0].max() - gv[:, 0].min() - gv[:, 0].max()) / 2,
                      (v[:, 1].min() + v[:, 1].max() - gv[:, 1].min() - gv[:, 1].max()) / 2, v[:, 2].min() - gv[:, 2].min()])
    off = tuple(float(x) for x in np.array(main[1], np.float32) - place)
    solid = [x for x in ms if np.ptp(x[2][:, 2]) > 0]  # (the shadow: flat)
    bottom = min(x[2][:, 2].min() for x in solid)
    tires = []
    for o, t, vv in solid:
        if o == main[0]:
            continue
        flat_x = all(len(p[2]) == 4 and np.ptp([struct.unpack_from("<h", d, mm.off(mm.u32(o + 4)) + 8 * i)[0] for i in p[2]]) <= 3
                     for p in mm.prims(o))
        n = mm.u32(o + 0x10)
        if flat_x or n >= 8 and vv[:, 2].min() <= bottom + 2 or n >= 30:  # (30 and more: a piece of the body)
            tires.append((sig(d, mm, o), (0.0, 0.0, 0.0)))
    print(f"{path.name}: the body at {main[0]:#x} ({mm.u32(main[0] + 0x10)} primitives, the game's {gn}), moved "
          f"{np.round(place, 1)}, {len(tires)} tires")
    return [(sig(d, mm, main[0]), off)], tires


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--car", required=True)
    ap.add_argument("--glb", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--quality", type=int, default=92)
    ap.add_argument("--menus", default="", help="the folder with CARSEL.DMD and AICARSEL.DMD (car select's models)")
    ap.add_argument("--extract-menus", nargs=2, metavar=("DISC", "DIR"), help="write the two menu DMDs from the disc, then exit")
    a = ap.parse_args()
    if a.extract_menus:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "references/TM2-Decomp/tools"))
        from dmd_lod_dump import Disc
        disc, out = Disc(a.extract_menus[0]), Path(a.extract_menus[1])
        out.mkdir(parents=True, exist_ok=True)
        for f in ("CARSEL.DMD", "AICARSEL.DMD"):
            (out / f).write_bytes(disc.get(f"/SHELLDB1/{f}"))
        print(f"{out}: CARSEL.DMD, AICARSEL.DMD")
        return
    code = Path(a.car).name.upper()
    dmd = Path(a.car + ".DMD").read_bytes()
    m = Model(dmd)
    bodies, hidden, at, _ = replaced(m)
    sigs = [sig(dmd, m, o) for o in bodies + hidden]
    offs = [at.get(o, (0, 0, 0)) for o in bodies + hidden]
    menu_b, menu_t = [], []
    if a.menus:
        for f in ("CARSEL.DMD", "AICARSEL.DMD"):
            b_, t_ = menu_models(Path(a.menus) / f, m, bodies[2], code)
            menu_b += [x for x in b_ if x[0] not in [y[0] for y in menu_b]]
            menu_t += [x for x in t_ if x[0] not in [y[0] for y in menu_t]]
    ndraw = len(bodies) + len(menu_b)
    sigs = sigs[:len(bodies)] + [s for s, _ in menu_b] + sigs[len(bodies):] + [s for s, _ in menu_t]
    offs = offs[:len(bodies)] + [p for _, p in menu_b] + offs[len(bodies):] + [p for _, p in menu_t]

    scene = trimesh.load(a.glb, force="scene")
    # the pivots: the glTF nodes' extras (trimesh keeps no extras: read the JSON chunk)
    raw = Path(a.glb).read_bytes()
    n = struct.unpack_from("<I", raw, 12)[0]
    gl = json.loads(raw[20:20 + n])
    pivots = {nd["name"]: nd.get("extras", {}).get("pivot") for nd in gl["nodes"]}
    kinds = {nd["name"]: nd.get("extras", {}).get("kind", 0) for nd in gl["nodes"]}
    parts = {}
    for name in scene.graph.nodes_geometry:
        tf, geom = scene.graph[name]
        g = scene.geometry[geom].copy()
        g.apply_transform(tf)
        parts[name] = g
    order = ["body"] + sorted((n for n in parts if n.startswith("wheel_")), key=lambda n: int(n.split("_")[1]))
    V, N, UV, groups, F, base, img = [], [], [], [], [], 0, None
    first = 0
    for name in order:
        if name not in parts:
            continue
        g = parts[name]
        V.append(np.asarray(g.vertices, np.float32))
        N.append(np.asarray(g.vertex_normals, np.float32))
        UV.append(np.asarray(g.visual.uv, np.float32))
        f = np.asarray(g.faces, np.uint32) + base
        F.append(f)
        base += len(g.vertices)
        kind = int(kinds.get(name) or 0)
        piv = tuple(pivots.get(name) or (0.0, 0.0, 0.0))
        groups.append((first, f.size, kind, piv))
        first += f.size
        img = img or g.visual.material.baseColorTexture
        print(f"{name}: {len(g.vertices)} vertices, {len(g.faces)} triangles, pivot {np.round(piv, 1)}")
    v, nrm, uv, faces = np.concatenate(V), np.concatenate(N), np.concatenate(UV), np.concatenate(F)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / f"{code}.hdm", "wb") as f:
        f.write(b"HDM4" + struct.pack("<4I", len(v), faces.size, len(sigs), ndraw) + struct.pack(f"<{len(sigs)}I", *sigs))
        f.write(np.asarray(offs, np.float32).tobytes())
        f.write(struct.pack("<I", len(groups)))
        for first, count, kind, piv in groups:
            f.write(struct.pack("<3I3f", first, count, kind, *piv))
        f.write(np.c_[v, nrm, uv[:, 0], 1.0 - uv[:, 1]].astype(np.float32).tobytes())
        f.write(faces.astype(np.uint32).ravel().tobytes())
    img.convert("RGB").save(out / f"{code}.jpg", quality=a.quality)
    print(f"{len(v)} vertices, {len(faces)} triangles, box {v.min(0).round(1)} .. {v.max(0).round(1)} -> "
          f"{out / (code + '.hdm')}, {code}.jpg {img.size}")


if __name__ == "__main__":
    main()
