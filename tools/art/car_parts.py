#!/usr/bin/env python3
"""Find a car's body and tire meshes in its DMD (for car_hd_mesh.py): what an HD body stands for.

    python tools/art/car_parts.py work/cars/RK [work/cars/HH ...]

The car's root group (id = type * 16) holds a select node (id + 1) whose children are its looks: 0 intact, 1 damaged
(then its wreck and other parts). In each of the first two: the body is the set of sibling distance-LOD nodes with
the most primitives that is not under a transform with an id (special parts: Axel's), its meshes far to near; the
tires are the meshes under the select node with id + 2 and under wheel transforms (two or more siblings sharing an id). Prints them as REPLACED would list them.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dmd_dump import Model  # noqa: E402


def lod_meshes(m, lod):
    """a LOD node's meshes with the start of each one's distance band (a band can be a group: Dark Tooth's near body
    and its animated pieces; the group's own meshes then)"""
    kids = m.children(lod)
    bands = [m.u32(m.off(m.u32(lod + 0x14 + 4 * i)) + 4) for i in range(m.s32(lod + 0x10))]
    if len(kids) != len(bands):
        return list(zip(bands, [c for c in kids if m.d[c] == 0]))
    return [(b, x) for b, c in zip(bands, kids) for x in ([c] if m.d[c] == 0 else [g for g in m.children(c) if m.d[g] == 0] if m.d[c] == 1 else [])]


def offset_of(m, o):
    """a transform's or offset node's translation (model units)"""
    return (m.s32(o + 0x18), m.s32(o + 0x1C), m.s32(o + 0x20)) if m.d[o] == 5 else (m.s32(o + 4), m.s32(o + 8), m.s32(o + 12))


def find(m):
    """per look (intact, damaged): the body (its LOD meshes, far to near: the HD body is drawn in its place, in its
    frame), the tires and the other parts it covers (hidden), and every mesh's translation in the look's frame; "inst":
    each tire mesh's every place (a wheel group shared by its transforms: Hammerhead's four from one; of a rolling
    tire's frames, the first)"""
    root = m.off(m.roots[0])
    rid = m.u16(root + 2)
    sel = [c for c in m.children(root) if m.d[c] == 9 and m.u16(c + 2) == rid + 1]
    if not sel:
        return None
    out = []
    for look in m.children(sel[0])[:2]:
        sets, tires, at, ids, band, inst = [], [], {}, {}, {}, {}

        def count(o):  # transforms sharing an id: the wheels (Hammerhead's four, Axel's two, Minion's six)
            if m.d[o] in (4, 5) and m.u16(o + 2):
                ids[m.u16(o + 2)] = ids.get(m.u16(o + 2), 0) + 1
            for c in m.children(o):
                count(c)
        count(look)

        def walk(o, special, wheel, t):
            k = m.d[o]
            if k in (4, 5):
                t = tuple(a + b for a, b in zip(t, offset_of(m, o)))
            if k in (1, 4, 5) and m.u16(o + 2) and o != look:  # (an id: a part the game moves or swaps, kept)
                wheel = wheel or (k != 1 and ids[m.u16(o + 2)] >= 2)
                special = True
            if k == 0:
                at.setdefault(o, t)
                if wheel:
                    inst.setdefault(o, []).append(t)
                if wheel and o not in tires:
                    tires.append(o)
            if k == 9 and m.u16(o + 2) == rid + 2:
                first = True
                for c in m.children(o):
                    if m.d[c] == 0:
                        at.setdefault(c, t)
                        tires.append(c) if c not in tires else None
                        if first:  # (the others: its rolling frames)
                            inst.setdefault(c, []).append(t)
                        first = False
                return
            kids = m.children(o)
            lods = [x for c in kids if m.d[c] == 2 for x in lod_meshes(m, c)]
            for bs, x in lods:
                band.setdefault(x, bs)
            if lods and not wheel:
                for _, x in lods:
                    at.setdefault(x, t)
                sets.append((special, lods))
            for c in kids:  # (into the LOD nodes too: Roadkill's tires are under one)
                walk(c, special, wheel, t)
        walk(look, False, False, (0, 0, 0))
        prims = lambda ms: sum(m.u32(x + 0x10) for _, x in ms)  # noqa: E731
        plain = [ls for sp, ls in sets if not sp] or [ls for _, ls in sets]
        main = max(plain, key=prims) if plain else []
        bands = {}
        for b, x in main:  # (one mesh per band: parts drawn together are not LODs)
            if b not in bands or m.u32(x + 0x10) > m.u32(bands[b] + 0x10):
                bands[b] = x
        body = [bands[b] for b in sorted(bands, reverse=True)]
        parts = [x for sp, ls in sets if not sp for _, x in ls if x not in body]  # (the body's other pieces: covered)
        out.append({"body": body, "tires": tires, "parts": parts, "at": at, "band": band, "inst": inst})
    return rid, out


def main():
    for path in sys.argv[1:]:
        m = Model(Path(path + ".DMD").read_bytes())
        r = find(m)
        if not r:
            print(Path(path).name, "no looks select")
            continue
        rid, looks = r
        for name, lk in zip(("intact", "damaged"), looks):
            h = lambda xs: " ".join(f"{x:#x}{'' if lk['at'][x] == (0, 0, 0) else lk['at'][x]}" for x in xs)  # noqa: E731
            print(f"{Path(path).name} {name}: body {h(lk['body'])} ({sum(m.u32(x + 0x10) for x in lk['body'])} prims); "
                  f"tires {h(lk['tires'])}; parts {h(lk['parts'])}")


if __name__ == "__main__":
    main()
