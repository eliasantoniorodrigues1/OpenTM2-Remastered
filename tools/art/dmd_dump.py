#!/usr/bin/env python3
"""Dump a car's DMD model (tree, meshes, primitives) and extract its DMD / TMS from the disc.

    python tools/art/dmd_dump.py --disc "disc/Twisted Metal 2 (USA).bin" --car RK [--out work/cars] [--obj]

The format is the decomp's docs/FILE_FORMATS.md 2 (references/TM2-Decomp). Writes <out>/<CAR>.DMD and <CAR>.TMS
(the disc's files) and prints the node tree: type, id, children, and per mesh its vertex, normal and primitive
counts and the primitive kinds. --obj also writes each mesh as an .obj (model units, Z up) to look at.
"""
import argparse
import struct
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "references/TM2-Decomp/tools"))
from dmd_lod_dump import Disc  # noqa: E402  (the decomp's read-only ISO reader)

BASE = 0x80019C40
TYPE_NAMES = {0: "mesh", 1: "group", 2: "lod", 3: "anim", 4: "offset", 5: "transform", 8: "hitbox", 9: "select",
              11: "zones", 12: "scale"}
GP0 = {0x20: "F3", 0x24: "FT3", 0x28: "F4", 0x2C: "FT4", 0x30: "G3", 0x34: "GT3", 0x38: "G4", 0x3C: "GT4"}


class Model:
    def __init__(self, data):
        self.d = data
        magic, ver = struct.unpack_from("<II", data, 0)
        assert magic == 0x50535844 and ver == 0x43, "not a PSXD model"
        self.count = self.u32(0x18)
        self.roots = [self.u32(0x1C + 4 * i) for i in range(self.count)]

    def u8(self, o): return self.d[o]
    def u16(self, o): return struct.unpack_from("<H", self.d, o)[0]
    def s16(self, o): return struct.unpack_from("<h", self.d, o)[0]
    def u32(self, o): return struct.unpack_from("<I", self.d, o)[0]
    def s32(self, o): return struct.unpack_from("<i", self.d, o)[0]
    def off(self, p): return p - BASE

    def children(self, o):
        t = self.d[o]
        ptrs = lambda at, n: [self.off(self.u32(at + 4 * i)) for i in range(n)]  # noqa: E731
        if t == 1: return ptrs(o + 0x18, self.u8(o + 0x14))
        if t == 2: return [self.off(self.u32(self.off(self.u32(o + 0x14 + 4 * i)) + 8)) for i in range(self.s32(o + 0x10))]
        if t == 3: return ptrs(o + 0x20, self.u8(o + 0x0B))
        if t == 4: return ptrs(o + 0x14, self.u8(o + 0x12))
        if t == 5: return ptrs(o + 0x28, self.u8(o + 0x26))
        if t == 9: return ptrs(o + 0x10, self.u8(o + 0x06))
        if t == 11: return [self.off(self.u32(o + 0x08)), self.off(self.u32(o + 0x0C))]
        if t == 12: return ptrs(o + 0x08, self.u16(o + 0x06))
        return []

    def prims(self, o):
        """a mesh's primitives: (offset, header bytes, vertex indices, control word, gp0 code)"""
        p, n = self.off(self.u32(o + 0x0C)), self.u32(o + 0x10)
        out = []
        for _ in range(n):
            t, c, words, plen = self.d[p:p + 4]
            ctl = self.u32(p + 0x0C)
            kind = (ctl >> 16) & 7
            nv = 4 if kind == 4 else 3 if kind == 3 else 1
            vi = [self.s16(p + 4 + 2 * i) for i in range(nv)]
            code = self.d[p + 0x13]
            out.append((p, (t, c, words, plen), vi, ctl, code))
            p += 4 * words
        return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--disc", required=True)
    ap.add_argument("--car", default="RK")
    ap.add_argument("--out", default="work/cars")
    ap.add_argument("--obj", action="store_true")
    a = ap.parse_args()
    disc = Disc(a.disc)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    dmd, tms = disc.get(f"/DMD/{a.car}.DMD"), disc.get(f"/TMS/{a.car}.TMS")
    (out / f"{a.car}.DMD").write_bytes(dmd)
    (out / f"{a.car}.TMS").write_bytes(tms)
    m = Model(dmd)
    print(f"{a.car}.DMD {len(dmd)} bytes, {m.count} roots; {a.car}.TMS {len(tms)} bytes, {struct.unpack_from('<I', tms, 12)[0]} images")
    seen, meshes = set(), []

    def walk(o, depth):
        if o in seen:
            print("  " * depth + f"(again {o:#x})")
            return
        seen.add(o)
        t = m.d[o]
        idv = m.u16(o + 2) if t in (0, 1, 2, 3, 4, 5, 8, 9, 11) else 0
        line = f"{'  ' * depth}{TYPE_NAMES.get(t, t)} @{o:#x}" + (f" id {idv}" if idv else "")
        if t == 0:
            ps = m.prims(o)
            vmax = max((max(p[2]) for p in ps if p[2]), default=-1)
            kinds = Counter(GP0.get(p[4] & 0xFC, hex(p[4])) for p in ps)
            r = m.s32(o + 0x28)
            line += f": {len(ps)} prims, {vmax + 1} verts, r {r}, " + " ".join(f"{k}x{v}" for k, v in sorted(kinds.items()))
            meshes.append((o, ps, vmax + 1))
        elif t == 5:
            line += f" T {m.s32(o + 0x18)},{m.s32(o + 0x1C)},{m.s32(o + 0x20)}"
        elif t == 4:
            line += f" T {m.s32(o + 0x04)},{m.s32(o + 0x08)},{m.s32(o + 0x0C)}"
        elif t == 1:
            line += f" r {m.s32(o + 0x10)} flags {m.u8(o + 0x15):#x}"
        elif t == 2:
            recs = [m.off(m.u32(o + 0x14 + 4 * i)) for i in range(m.s32(o + 0x10))]
            line += " bands " + " ".join(f"[{m.u32(r + 4)},{m.u32(r)})" for r in recs)
        print(line)
        for c in m.children(o):
            walk(c, depth + 1)

    for r in m.roots:
        if r:
            walk(m.off(r), 0)
    total = sum(len(p) for _, p, _ in meshes)
    print(f"{len(meshes)} meshes, {total} primitives")
    if a.obj:
        for o, ps, nv in meshes:
            vo = m.off(m.u32(o + 4))
            lines = [f"v {m.s16(vo + 8 * i)} {m.s16(vo + 8 * i + 4)} {-m.s16(vo + 8 * i + 2)}" for i in range(nv)]
            for p in ps:
                vi = p[2]
                if len(vi) == 3:
                    lines.append("f %d %d %d" % tuple(i + 1 for i in vi))
                elif len(vi) == 4:
                    lines.append("f %d %d %d %d" % (vi[0] + 1, vi[1] + 1, vi[3] + 1, vi[2] + 1))
            (out / f"{a.car}_{o:06x}.obj").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
