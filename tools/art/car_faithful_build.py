"""Blender side of the faithful HD cars (OpenTM2 Remastered): the original body (car_original.py) rebuilt as a modern
mesh, in the car's model frame and units, and saved as a .glb for car_faithful.py.

    blender -b -P tools/art/car_faithful_build.py -- ORIG.obj HD_ATLAS.png OUT.glb [--bevel 0.9] [--angle 30]

- The body keeps every original vertex where it was (its shape and proportions are the PS1's): the vertices welded,
  the edges sharper than --angle bevelled (rounded, 3 segments: the light catches them), the normals weighted by face
  area with the bevels hardened (flat panels stay flat, edges read as rounded).
- The tires (car_original.py's tire_* objects, each at its place), each loose piece apart:
  each wheel (the pieces around one axle point on one side) becomes a round tire, a bevelled cylinder as wide as
  its pieces (a lone picture: a third of the diameter inward): its faces the largest flat piece's picture (the hub;
  Sweet Tooth's wheel picture), its tread the 3D piece's own texture eight times around (Hammerhead's, Axel's), or
  without one the picture's top rows.
  Then the axles (the wheels' centres along the length): the front one's two sides steer (kind 1, apart), each other
  axle turns as one (kind 2); one axle alone in the middle (Axel's): kind 2. Objects wheel_<n> with extras "kind" and "pivot".
- The texture: HD_ATLAS.png, the original atlas's layout at a larger scale (the UVs stay the original's).
"""
import math
import sys

import bmesh
import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
orig, atlas, out = argv[:3]
bevel = float(argv[argv.index("--bevel") + 1]) if "--bevel" in argv else 0.9
angle = float(argv[argv.index("--angle") + 1]) if "--angle" in argv else 30.0

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=orig, forward_axis="Y", up_axis="Z")
objs = {o.name: o for o in bpy.context.scene.objects if o.type == "MESH"}
body = objs["body"]
mat = body.material_slots[0].material
img = bpy.data.images.load(atlas)
for n in mat.node_tree.nodes:
    if n.type == "TEX_IMAGE":
        n.image = img
        n.interpolation = "Linear"


def only(ob):
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)


def weld(ob, dist=0.01):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=dist)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=0.001)
    bm.to_mesh(ob.data)
    bm.free()


# the tires' loose pieces
pieces = []
for name in [n for n in objs if n.startswith("tire")]:
    ob = objs[name]
    weld(ob)
    only(ob)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.separate(type="LOOSE")
    bpy.ops.object.mode_set(mode="OBJECT")
    pieces += [o for o in bpy.context.selected_objects]

wheels = []  # [centre, radius, side, [objects or flat quads]]
for ob in pieces:
    me = ob.data
    pts = [ob.matrix_world @ v.co for v in me.vertices]
    lo = Vector((min(p[k] for p in pts) for k in range(3)))
    hi = Vector((max(p[k] for p in pts) for k in range(3)))
    c = (lo + hi) / 2
    r = max(hi.y - lo.y, hi.z - lo.z) / 2
    flat = hi.x - lo.x <= 3.0
    item = None
    if flat:
        uvl = me.uv_layers.active.data
        uvs = [tuple(uvl[li].uv) for p in me.polygons for li in p.loop_indices]
        item = ("flat", lo, hi, (min(u[0] for u in uvs), min(u[1] for u in uvs)), (max(u[0] for u in uvs), max(u[1] for u in uvs)),
                (hi.y - lo.y) * (hi.z - lo.z))
    else:
        item = ("solid", ob)
    for w in wheels:  # (the same wheel: its centre across the car within half its radius, the same side; a hub or
        # an axle stub further in goes with it)
        if math.hypot(w[0].y - c.y, w[0].z - c.z) < 0.5 * max(w[1], r) and (w[2] > 0) == (c.x > 0):
            w[3].append(item)
            w[1] = max(w[1], r)
            break
    else:
        wheels.append([c, r, c.x, [item]])

SEG = 48
made = []  # (object, centre, radius)


def uv_box(ob):
    uvl = ob.data.uv_layers.active.data
    us = [tuple(uvl[li].uv) for p in ob.data.polygons for li in p.loop_indices]
    return (min(u[0] for u in us), min(u[1] for u in us)), (max(u[0] for u in us), max(u[1] for u in us))


for c, r, side_x, items in wheels:
    side = 1 if side_x > 0 else -1
    flats = [x for x in items if x[0] == "flat"]
    solids = [x[1] for x in items if x[0] == "solid"]
    xs = [v for x in flats for v in (x[1].x, x[2].x)]
    for s in solids:
        pts = [s.matrix_world @ v.co for v in s.data.vertices]
        xs += [p.x for p in pts]
    x_out = max(xs) if side > 0 else min(xs)
    x_in = min(xs) if side > 0 else max(xs)
    if abs(x_out - x_in) < 0.5 * r:  # (a picture alone: a third of the diameter wide inward)
        x_in = x_out - side * 2 * r / 3
    cy, cz = c.y, c.z
    cap = None
    if flats:
        _, lo, hi, ulo, uhi, _ = max(flats, key=lambda x: x[5])  # (the largest layer's picture: the hub's)
        cap = (((ulo[0] + uhi[0]) / 2, (ulo[1] + uhi[1]) / 2), ((uhi[0] - ulo[0]) / 2, (uhi[1] - ulo[1]) / 2))
    if solids:  # the tread: the 3D tire's own texture, around
        tlo, thi = uv_box(solids[0])
    elif cap:  # the picture's rubber (its top rows)
        tlo, thi = (cap[0][0] - cap[1][0], cap[0][1] + cap[1][1] * 0.94), (cap[0][0] + cap[1][0], cap[0][1] + cap[1][1] * 0.97)
    else:
        continue
    if not cap:  # no picture: the tread's middle on the faces
        cap = (((tlo[0] + thi[0]) / 2, (tlo[1] + thi[1]) / 2), (0.001, 0.001))
    (uc, ur) = cap
    me = bpy.data.meshes.new("wheel")
    bm = bmesh.new()
    uv = bm.loops.layers.uv.new("UVMap")
    rings = [[bm.verts.new((x, cy + rr * r * math.cos(2 * math.pi * k / SEG), cz + rr * r * math.sin(2 * math.pi * k / SEG)))
              for k in range(SEG)] for x, rr in ((x_out, 0.80), (x_out, 1.0), (x_in, 1.0), (x_in, 0.80))]
    w = abs(x_out - x_in)
    hubs = [bm.verts.new((x_out - side * 0.12 * w, cy, cz)), bm.verts.new((x_in + side * 0.12 * w, cy, cz))]

    def pic(v):  # a point's place in the hub picture
        dy, dz = (v.co.y - cy) / r, (v.co.z - cz) / r
        return (uc[0] - side * dy * ur[0] * 0.98, uc[1] + dz * ur[1] * 0.98)

    def face(vs, uvs=None):
        f = bm.faces.new(vs)
        for li, l in enumerate(f.loops):
            l[uv].uv = uvs[li] if uvs else pic(l.vert)
    long_u = thi[0] - tlo[0] >= thi[1] - tlo[1]
    for k in range(SEG):
        k2 = (k + 1) % SEG
        for a_, b_ in ((0, 1), (2, 3)):
            face([rings[a_][k], rings[a_][k2], rings[b_][k2], rings[b_][k]])
        f0, f1 = (k % 8) / 8, (k % 8 + 1) / 8  # (the tread's picture eight times around)
        if long_u:
            t00, t01 = (tlo[0] + (thi[0] - tlo[0]) * f0, tlo[1]), (tlo[0] + (thi[0] - tlo[0]) * f0, thi[1])
            t10, t11 = (tlo[0] + (thi[0] - tlo[0]) * f1, tlo[1]), (tlo[0] + (thi[0] - tlo[0]) * f1, thi[1])
        else:
            t00, t01 = (tlo[0], tlo[1] + (thi[1] - tlo[1]) * f0), (thi[0], tlo[1] + (thi[1] - tlo[1]) * f0)
            t10, t11 = (tlo[0], tlo[1] + (thi[1] - tlo[1]) * f1), (thi[0], tlo[1] + (thi[1] - tlo[1]) * f1)
        face([rings[1][k], rings[2][k], rings[2][k2], rings[1][k2]], [t00, t01, t11, t10])
        face([hubs[0], rings[0][k2], rings[0][k]])
        face([hubs[1], rings[3][k], rings[3][k2]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("wheel", me)
    bpy.context.scene.collection.objects.link(ob)
    me.materials.append(mat)
    for p in me.polygons:
        p.use_smooth = True
    only(ob)
    m2 = ob.modifiers.new("bevel", "BEVEL")
    m2.width = min(0.35, r * 0.05)
    m2.segments = 2
    m2.limit_method = "ANGLE"
    m2.angle_limit = math.radians(40)
    m2.harden_normals = True
    bpy.ops.object.modifier_apply(modifier="bevel")
    made.append((ob, Vector(((x_out + x_in) / 2, cy, cz)), r))
for ob in pieces:  # (the flat layers' own objects: replaced)
    if ob.name in bpy.data.objects and not any(ob is m[0] for m in made):
        bpy.data.objects.remove(ob)

# the axles: the wheels' centres along the length, within half a radius
axles = []
for ob, c, r in sorted(made, key=lambda x: -x[1].y):
    for ax in axles:
        if abs(ax[0] - c.y) < 0.5 * r:
            ax[1].append((ob, c, r))
            break
    else:
        axles.append([c.y, [(ob, c, r)]])
n = 0
for i, (y, ws) in enumerate(axles):
    if i == 0 and (len(axles) > 1 or y > 15):  # the front: each side steers (one axle well forward: Thumper's and
        # Shadow's rear wheels are the body's)
        for ob, c, r in ws:
            ob.name = f"wheel_{n}"
            ob["kind"], ob["pivot"] = 1, [c.x, c.y, c.z]
            n += 1
            print(f"wheel_{n - 1}: front, centre ({c.x:.1f}, {c.y:.1f}, {c.z:.1f}) radius {r:.1f}")
        continue
    only(ws[0][0])
    for ob, _, _ in ws[1:]:
        ob.select_set(True)
    if len(ws) > 1:
        bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    zc = sum(c.z for _, c, _ in ws) / len(ws)
    ob.name = f"wheel_{n}"
    ob["kind"], ob["pivot"] = 2, [0.0, y, zc]
    n += 1
    print(f"wheel_{n - 1}: axle of {len(ws)}, y {y:.1f}, z {zc:.1f}")

# the body
only(body)
weld(body)
mod = body.modifiers.new("bevel", "BEVEL")
mod.width = bevel
mod.segments = 3
mod.limit_method = "ANGLE"
mod.angle_limit = math.radians(angle)
mod.harden_normals = True
mod.use_clamp_overlap = True
mod.miter_outer = "MITER_ARC"
wn = body.modifiers.new("weighted", "WEIGHTED_NORMAL")
wn.keep_sharp = True
bpy.ops.object.shade_smooth()
bpy.ops.object.modifier_apply(modifier="bevel")
bpy.ops.object.modifier_apply(modifier="weighted")

bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_yup=False, export_extras=True,
                          export_image_format="JPEG", export_jpeg_quality=92, export_apply=True)
print(f"wrote {out}: {len(made)} wheels on {len(axles)} axles")
