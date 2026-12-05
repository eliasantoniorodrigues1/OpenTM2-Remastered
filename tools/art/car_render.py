"""Render a car mesh from a few angles in Blender (OpenTM2 Remastered): to compare the original and the HD bodies.

    blender -b -P tools/art/car_render.py -- MESH OUT.png [--size 512] [--pixel] [--samples 32] [--cpu]

MESH: an .obj (car_original.py: model frame, X across, Y forward, Z up) or a .glb (car_faithful.py). Four views side
by side: front three-quarter, side, rear three-quarter, top. Cycles on the GPU when there is one. --pixel: nearest
texels (the PS1's look).
"""
import math
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
mesh_path, out_path = argv[0], argv[1]
size = int(argv[argv.index("--size") + 1]) if "--size" in argv else 512
samples = int(argv[argv.index("--samples") + 1]) if "--samples" in argv else 32
pixel = "--pixel" in argv
cpu = "--cpu" in argv  # (the GPU busy: ComfyUI)

bpy.ops.wm.read_factory_settings(use_empty=True)
if mesh_path.endswith(".obj"):
    bpy.ops.wm.obj_import(filepath=mesh_path, forward_axis="Y", up_axis="Z")
else:
    bpy.ops.import_scene.gltf(filepath=mesh_path)
    from mathutils import Matrix
    for o in bpy.context.scene.objects:  # (car_faithful's .glb keeps the model frame, Z up: undo the import's Y-up turn)
        if o.parent is None:
            o.matrix_world = Matrix.Rotation(math.radians(-90), 4, "X") @ o.matrix_world
    bpy.context.view_layer.update()
objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
for o in objs:
    for s in o.material_slots:
        if s.material and s.material.use_nodes:
            for n in s.material.node_tree.nodes:
                if n.type == "TEX_IMAGE":
                    n.interpolation = "Closest" if pixel else "Linear"
                    # alpha: the PS1's see-through texels
                    bsdf = next((x for x in s.material.node_tree.nodes if x.type == "BSDF_PRINCIPLED"), None)
                    if bsdf and not bsdf.inputs["Alpha"].is_linked:
                        s.material.node_tree.links.new(n.outputs["Alpha"], bsdf.inputs["Alpha"])
            s.material.blend_method = "HASHED" if hasattr(s.material, "blend_method") else None
lo = Vector((min(min((o.matrix_world @ Vector(c))[i] for c in o.bound_box) for o in objs) for i in range(3)))
hi = Vector((max(max((o.matrix_world @ Vector(c))[i] for c in o.bound_box) for o in objs) for i in range(3)))
centre, radius = (lo + hi) / 2, (hi - lo).length / 2

sc = bpy.context.scene
sc.render.engine = "CYCLES"
sc.cycles.samples = samples
sc.cycles.use_denoising = True
try:
    if cpu:
        raise KeyError
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA", "HIP"):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices()
            if any(d.type == kind for d in prefs.devices):
                for d in prefs.devices:
                    d.use = d.type == kind
                sc.cycles.device = "GPU"
                break
        except TypeError:
            pass
except KeyError:
    pass
sc.render.resolution_x = sc.render.resolution_y = size
sc.render.film_transparent = False
world = bpy.data.worlds.new("w")
sc.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.55, 0.6, 0.68, 1)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.9
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
sun.data.energy = 3.5
sun.rotation_euler = (math.radians(40), math.radians(15), math.radians(35))
sc.collection.objects.link(sun)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
cam.data.lens = 70
cam.data.clip_end = radius * 10  # (Dark Tooth: hundreds of units)
sc.collection.objects.link(cam)
sc.camera = cam

views = [(-35, 18), (-90, 8), (145, 18), (-60, 70)]  # (yaw from the front, pitch), degrees
tiles = []
for i, (yaw, pitch) in enumerate(views):
    y, p = math.radians(yaw), math.radians(pitch)
    d = radius * 3.6
    # the front is +Y
    cam.location = centre + Vector((math.sin(-y) * math.cos(p) * d * -1, math.cos(y) * math.cos(p) * d, math.sin(p) * d))
    cam.rotation_euler = (centre - cam.location).to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = f"{out_path}.{i}.png"
    bpy.ops.render.render(write_still=True)
    tiles.append(sc.render.filepath)

# side by side
imgs = [bpy.data.images.load(t) for t in tiles]
w = size * len(imgs)
out = bpy.data.images.new("out", w, size)
px = [0.0] * (w * size * 4)
for k, im in enumerate(imgs):
    src = list(im.pixels)
    for row in range(size):
        a = row * size * 4
        b = (row * w + k * size) * 4
        px[b:b + size * 4] = src[a:a + size * 4]
out.pixels = px
out.filepath_raw = out_path
out.file_format = "PNG"
out.save()
import os  # noqa: E402
for t in tiles:
    os.remove(t)
