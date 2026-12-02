#!/usr/bin/env python3
"""Find a car's body and tire meshes in its DMD (for car_hd_mesh.py): what an HD body stands for.

    python tools/art/car_parts.py work/cars/RK [work/cars/HH ...]

The car's root group (id = type * 16) holds a select node (id + 1) whose children are its looks: 0 intact, 1 damaged
(then its wreck and other parts). In each of the first two: the body is the distance-LOD node with the most
primitives that is not under a transform with an id (those are special parts: Hammerhead's wheels, Axel's) and the
tires are the meshes under the select node with id + 2. Prints them as REPLACED would list them.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dmd_dump import Model  # noqa: E402


def lod_meshes(m, lod):
    return [c for c in m.children(lod) if m.d[c] == 0]


def find(m):
    root = m.off(m.roots[0])
    rid = m.u16(root + 2)
    sel = [c for c in m.children(root) if m.d[c] == 9 and m.u16(c + 2) == rid + 1]
    if not sel:
        return None
    looks = m.children(sel[0])[:2]
    out = []
    for look in looks:
        lods, tires = [], []

        def walk(o, special):
            t = m.d[o]
            if t == 5 and m.u16(o + 2):
                special = True
            if t == 9 and m.u16(o + 2) == rid + 2:
                tires.extend(c for c in m.children(o) if m.d[c] == 0)
                return
            if t == 2 and not special:
                ms = lod_meshes(m, o)
                if ms:
                    lods.append((sum(m.u32(x + 0x10) for x in ms), ms))
            for c in m.children(o):
                walk(c, special)
        walk(look, False)
        body = max(lods, key=lambda x: x[0])[1] if lods else []
        out.append((body, tires))
    return rid, out


def main():
    for path in sys.argv[1:]:
        m = Model(Path(path + ".DMD").read_bytes())
        r = find(m)
        if not r:
            print(Path(path).name, "no looks select")
            continue
        rid, looks = r
        bodies = [b for b, _ in looks]
        tires = [t for _, t in looks]
        print(f"{Path(path).name}: root {rid}, intact body {[hex(x) for x in bodies[0]]} "
              f"({sum(m.u32(x + 0x10) for x in bodies[0])} prims), damaged body {[hex(x) for x in bodies[1]] if len(bodies) > 1 else []}, "
              f"tires {[hex(x) for t in tires for x in t]}")


if __name__ == "__main__":
    main()
