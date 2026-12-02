#!/usr/bin/env python3
"""A car's HD body for the native car renderer (OpenTM2 Remastered, src/vplus/hd_cars.c): a textured .glb turned into
the game's model frame and written as <out>/<CAR>.hdm plus <CAR>.jpg.

    python tools/art/car_hd_mesh.py --glb rk.glb --car work/cars/RK --out work/cars/hd [--flip] [--lift 0]

- The .glb is glTF's frame (Y up, kept as the height); the longer horizontal axis is taken as the length. The game's car
  frame is X across, Y forward, Z up, in model units (tools/art/dmd_dump.py), scaled uniformly so the length matches
  the original near body's, centred across and along, its lowest point on the tires' (--lift raises it). --flip
  turns it 180 degrees (front and back swapped).
- Signatures: every mesh of the original body it replaces (the intact and damaged bodies' LOD meshes and the tires),
  by the FNV-1a hash of their first four vertices (32 bytes; vertices are never rewritten at load, unlike primitives).

.hdm, little-endian: "HDM3", u32 vertex count, u32 index count, u32 signature count, u32 signatures[] (the intact
bodies, the damaged bodies, then the tires and other pieces: as REPLACED), f32 offset[3] per signature (the mesh's
place in its look: the mesh is drawn in the look's frame), u32 group count, per group u32 first index, u32 index count,
u32 kind (0 the body, 1 a front wheel, 2 a rear wheel), f32 pivot[3] (the wheel's centre), then per vertex f32
position[3] (model units), f32 normal[3], f32 uv[2] (0..1, v down), then u32 indices[] (triangles, by group).

Wheels: the triangles inside each tire's cylinder (its axle across, --wheels y_rear,y_front,radius found from the
mesh: tools/art/car_hd_mesh.py prints the contact patches) are cut out of the body into a group of their own, so the
game can turn them (src/vplus/hd_cars.c). --saturation / --contrast lift the generated texture's washed-out colors.
"""
import argparse
import struct
import sys
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dmd_dump import Model  # noqa: E402
from car_parts import find  # noqa: E402


def replaced(m):
    """the intact body's LOD meshes, the damaged body's (each list padded to 3: the runtime's layout), then the tires and
    the other pieces the HD body covers; each one's place in its look; and the intact look's meshes (for its size)"""
    rid, looks = find(m)
    bodies, at = [], {}
    for lk in looks[:2]:
        body = list(lk["body"]) or list(looks[0]["body"])
        bodies += (body + [body[-1]] * 3)[:3]
        at.update(lk["at"])
    if len(bodies) < 6:
        bodies += bodies[:3]
    hidden = []
    for lk in looks[:2]:
        hidden += [x for x in lk["tires"] + lk["parts"] if x not in hidden and x not in bodies]
    intact = looks[0]  # (sized by the near meshes: a far LOD's vertices are coarser and larger)
    near = [x for x in intact["body"][-1:] + intact["parts"] + intact["tires"] if intact["band"].get(x, 0) == 0]
    core = [x for x in near if x not in intact["parts"]]  # (centred and sized across by these: a turret can sit off to a side)
    return bodies, hidden, at, ([x for x in near if x not in intact["tires"]], [x for x in near if x in intact["tires"]], core)


def sig(dmd, m, o):
    """a mesh's signature: its first four vertices (never rewritten at load) and its primitive count"""
    vo = m.off(m.u32(o + 4))
    return fnv(dmd[vo:vo + 32] + struct.pack("<I", m.u32(o + 0x10)))


def fnv(b):
    h = 0x811C9DC5
    for x in b:
        h = ((h ^ x) * 0x01000193) & 0xFFFFFFFF
    return h


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--glb", required=True)
    ap.add_argument("--car", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--flip", action="store_true")
    ap.add_argument("--lift", type=float, default=0.0)
    ap.add_argument("--quality", type=int, default=92)
    ap.add_argument("--wheels", default="", help="rear axle y, front axle y, radius (model units): found from the mesh if left out; "
                    "'none': no turning wheels (Mr. Grimm's bike, Axel, Minion)")
    ap.add_argument("--axles", type=int, default=2, help="axles found from the mesh (Minion: 4, Axel: 1); the front one "
                    "steers (none on one axle), behind it the two sides turn as one part (the runtime's part count)")
    ap.add_argument("--across", choices=("auto", "x", "z"), default="auto", help="the .glb's axis across the car: the "
                    "shorter horizontal one if left out (Axel is wider than he is long: x)")
    ap.add_argument("--wheel-margin", type=float, default=0.3, help="how far past the radius a wheel's triangles reach "
                    "(knobby tread: more)")
    ap.add_argument("--wheel-inner", type=float, default=0.6, help="a wheel's inner face, as a fraction of the half width "
                    "(inside 0.6 only the ring outside half the radius: a tire's inner sidewall, not the axle's frame)")
    ap.add_argument("--no-squash", action="store_true", help="keep the height (Axel: his posts stand over the wheels, "
                    "and a squash would make the wheels oval)")
    ap.add_argument("--saturation", type=float, default=1.35)
    ap.add_argument("--contrast", type=float, default=1.12)
    a = ap.parse_args()
    code = Path(a.car).name.upper()
    dmd = Path(a.car + ".DMD").read_bytes()
    m = Model(dmd)
    bodies, hidden, at, (shell, tire_meshes, core) = replaced(m)
    sigs = [sig(dmd, m, o) for o in bodies + hidden]
    offs = [at.get(o, (0, 0, 0)) for o in bodies + hidden]

    def verts(o):  # (in the look's frame)
        vo = m.off(m.u32(o + 4))
        nv = max(max(p[2]) for p in m.prims(o)) + 1
        return np.array([struct.unpack_from("<hhh", dmd, vo + 8 * i) for i in range(nv)], np.float32) + np.array(at.get(o, (0, 0, 0)), np.float32)
    body = np.concatenate([verts(o) for o in shell])
    tires = np.concatenate([verts(o) for o in tire_meshes]) if tire_meshes else body
    whole = np.concatenate([body, tires])
    core = np.concatenate([verts(o) for o in core]) if core else whole
    print("signatures", " ".join(f"{s:08X}" for s in sigs))

    scene = trimesh.load(a.glb, force="scene")
    g = trimesh.util.concatenate([x for x in scene.dump() if isinstance(x, trimesh.Trimesh)])
    v = np.asarray(g.vertices, np.float64)
    n = np.asarray(g.vertex_normals, np.float64)
    uv = np.asarray(g.visual.uv, np.float64)
    ext = v.max(0) - v.min(0)
    # game: x = width axis, y = length axis, z = height axis (glTF Y up stays up; a van is taller than it is wide)
    wide, long_ = (0, 2) if (a.across == "x" or a.across == "auto" and ext[0] < ext[2]) else (2, 0)
    perm = [wide, long_, 1]
    v, n = v[:, perm], n[:, perm]
    if np.linalg.det(np.eye(3)[perm]) < 0:  # (an odd permutation mirrors: x flipped back)
        v[:, 0], n[:, 0] = -v[:, 0], -n[:, 0]
    if a.flip:
        v[:, :2], n[:, :2] = -v[:, :2], -n[:, :2]
    lo_b, hi_b = whole.min(0), whole.max(0)
    s = (hi_b[1] - lo_b[1]) / (v[:, 1].max() - v[:, 1].min())
    v = v * s
    c = (v.max(0) + v.min(0)) / 2
    lo_c, hi_c = core.min(0), core.max(0)
    v[:, 0] += (lo_c[0] + hi_c[0]) / 2 - c[0]
    v[:, 1] += (lo_b[1] + hi_b[1]) / 2 - c[1]
    v[:, 2] += tires[:, 2].min() - v[:, 2].min() + a.lift
    # the width: at most 12% over the original's (a generated car can come out stocky: a squash across)
    kx = 1.12 * (hi_c[0] - lo_c[0]) / (v[:, 0].max() - v[:, 0].min())
    if kx < 1:
        v[:, 0] = (lo_c[0] + hi_c[0]) / 2 + (v[:, 0] - (lo_c[0] + hi_c[0]) / 2) * kx
        n[:, 0] /= kx
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    # the height: the original's roof plus 2 units (the generated cars come out tall: a squash, not a smaller car)
    top = hi_b[2] + 2 + a.lift
    k = (top - v[:, 2].min()) / (v[:, 2].max() - v[:, 2].min())
    if k < 1 and not a.no_squash:
        v[:, 2] = v[:, 2].min() + (v[:, 2] - v[:, 2].min()) * k
        n[:, 2] /= k
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    print(f"scale {s:.2f}: box {np.round(v.min(0), 1)} .. {np.round(v.max(0), 1)} (original body {lo_b} .. {hi_b}, "
          f"tires z {tires[:, 2].min()}..{tires[:, 2].max()})")
    faces = np.asarray(g.faces, np.uint32)
    # the wheels: each tire's cylinder (axle along x), on each side
    if a.wheels == "none":
        axles, r = [], 0.0
    elif a.wheels:
        yr, yf, r = (float(x) for x in a.wheels.split(","))
        axles = [yr, yf]
    else:  # the contact patches: the lowest points, in as many groups along the length as axles (the largest gaps)
        low = np.sort(v[v[:, 2] < v[:, 2].min() + 1.0, 1])
        cuts = np.sort(np.argsort(np.diff(low))[len(low) - a.axles:]) + 1
        axles = [(p[0] + p[-1]) / 2 for p in np.split(low, cuts)]  # (rear to front)
        best = (0, 8.0)
        half = np.abs(v[:, 0]).max()
        for r_try in np.arange(3.0, (v[:, 2].max() - v[:, 2].min()) * (0.45 if a.axles > 1 else 0.55), 0.25):
            zc_try = v[:, 2].min() + r_try
            cnt = 0
            for yc in axles:
                rad = np.c_[np.zeros(len(v)), v[:, 1] - yc, v[:, 2] - zc_try]
                dist = np.linalg.norm(rad, axis=1)
                rad /= dist[:, None] + 1e-6
                cnt += int(((np.abs(v[:, 0]) > 0.6 * half) & (np.abs(dist - r_try) < 0.8) & ((n * rad).sum(1) > 0.7)).sum())
            best = max(best, (cnt, float(r_try)))
        r = best[1]
        print(f"wheels found: axles y {' '.join(f'{y:.1f}' for y in axles)}, radius {r:.2f} ({best[0]} tread points)")
    zc = v[:, 2].min() + r
    half = np.abs(v[:, 0]).max()
    cen = v[faces].mean(1)
    groups, used = [], np.zeros(len(faces), bool)
    for i, yc in enumerate(axles[::-1] if r else ()):  # (front first: it steers, each side apart)
        kind = 1 if i == 0 and len(axles) > 1 else 2  # (Axel's one axle: no steering)
        for sides in ((-1,), (1,)) if kind == 1 or len(axles) == 2 else ((-1, 1),):
            rd = np.hypot(v[faces][:, :, 1] - yc, v[faces][:, :, 2] - zc)
            vd = rd.max(1)  # (every corner inside: no fender liner)
            ax = np.abs(cen[:, 0])
            inside = np.isin(np.sign(cen[:, 0]), sides) & (vd < r + a.wheel_margin)
            inside &= (ax > 0.6 * half) | (ax > a.wheel_inner * half) & (rd.min(1) > 0.5 * r)
            inside &= ~used
            used |= inside
            wv = v[faces[inside]].reshape(-1, 3)  # the pivot: the cut wheel's own box centre (a tire is round)
            piv = tuple(float(x) for x in (wv.min(0) + wv.max(0)) / 2) if len(wv) else (sides[0] * 20.0, yc, zc)
            if len(sides) == 2:  # (one axle: the fitted axle, Axel's lugs are uneven)
                piv = (0.0, float(yc), float(zc)) if len(axles) == 1 else (0.0,) + piv[1:]
            groups.append((kind, piv, np.nonzero(inside)[0]))
            print(f"wheel {'front' if kind == 1 else 'rear'} {'both' if len(sides) == 2 else 'left' if sides[0] < 0 else 'right'}: "
                  f"{inside.sum()} triangles, centre {np.round(groups[-1][1], 1)}")
    groups.insert(0, (0, (0.0, 0.0, 0.0), np.nonzero(~used)[0]))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / f"{code}.hdm", "wb") as f:
        f.write(b"HDM3" + struct.pack("<3I", len(v), faces.size, len(sigs)) + struct.pack(f"<{len(sigs)}I", *sigs))
        f.write(np.asarray(offs, np.float32).tobytes())
        f.write(struct.pack("<I", len(groups)))
        first = 0
        for kind, piv, fi in groups:
            f.write(struct.pack("<3I3f", first, 3 * len(fi), kind, *piv))
            first += 3 * len(fi)
        data = np.c_[v, n, uv[:, 0], 1.0 - uv[:, 1]].astype(np.float32)
        f.write(data.tobytes())
        f.write(np.concatenate([faces[fi] for _, _, fi in groups]).astype(np.uint32).ravel().tobytes())
    from PIL import ImageEnhance
    img = g.visual.material.baseColorTexture.convert("RGB")
    img = ImageEnhance.Contrast(ImageEnhance.Color(img).enhance(a.saturation)).enhance(a.contrast)
    img.save(out / f"{code}.jpg", quality=a.quality)
    print(f"{len(v)} vertices, {len(faces)} triangles -> {out / (code + '.hdm')}, {code}.jpg")


if __name__ == "__main__":
    main()
