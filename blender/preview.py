"""Library asset preview (SPEC 10.4), run by `stickman library preview`; reuses the engine's builders.

usage: blender -b --factory-startup -P blender/preview.py -- '<json: {id, params, paths}>'
  sets   : paths = {cam name: png}; every mark is a small cone along its facing, stand-in figures on the first two marks
  props  : paths = {"view": png}; three-quarter camera fitted to the bounding box
  effects: paths = {"f0".."f3": png}; the effect applied to a stand-in figure over 1 s, 4 frames across the span
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine as E  # noqa: E402


def cone(bm):
    import bmesh
    bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=0.16, radius2=0.0, depth=0.7)


def draw_marks(marks):
    mat = E.flat("mark", E.hexc("#ff2bd6"))
    for name, m in marks.items():
        g = E.empty("mark_" + name, None, m["pos"], (0, 0, math.radians(m["facing_deg"])))
        E.obj("cone", cone, mat, g, (0, -0.5, 0.1), (math.pi / 2, 0, 0), smooth=False)  # tip towards -Y = facing 0


def bounds():
    pts = [ob.matrix_world @ Vector(c) for ob in bpy.data.objects if ob.type in ("MESH", "FONT") for c in ob.bound_box]
    lo, hi = Vector(map(min, zip(*pts))), Vector(map(max, zip(*pts)))
    return (lo + hi) / 2, (hi - lo).length / 2


def camera(name, pos, look, lens):
    return E.make_camera(name, 0, 1, pos, look, lens, pos, 8.0, False)


def render(cam, path):
    scn = bpy.context.scene
    scn.camera = cam
    scn.render.filepath = path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.ops.render.render(write_still=True)


def main():
    a = json.loads(sys.argv[sys.argv.index("--") + 1])
    worlds = json.load(open(os.path.join(E.REPO, "presets", "worlds.json")))["suburb"]
    world = dict(preset="suburb", time=worlds["times"]["afternoon"], palette=worlds["palette"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scn = bpy.context.scene
    E.COL = scn.collection
    E.init_materials()
    E.setup_world(world)
    E.pick_engine(scn)
    scn.eevee.taa_render_samples = 24
    scn.view_settings.view_transform = "Standard"
    scn.render.image_settings.file_format, scn.render.image_settings.color_mode = "PNG", "RGB"
    scn.render.resolution_percentage = 100
    scn.render.resolution_x, scn.render.resolution_y = (540, 960) if "f0" in a["paths"] else (1080, 1920)
    lib = E.make_lib(0, 24, world)
    info = lib.assets.get(a["id"])
    if info is None:
        raise SystemExit(f"unknown asset {a['id']!r}")
    ctx = lib.make_ctx(lib, "preview")
    kind = info["kind"]
    ground = lambda: E.obj("ground", E.box(80, 80, 0.1, -0.1), E.env(E.P["walk"]), loc=(0, 0, 0), smooth=False)
    if kind == "effect":
        ground()
        fig = ctx.figure(None, (0, 0, 0), 0, 1)
        lib.apply_effect(ctx, a["id"], fig, 1, 25, a["params"])
        cam = camera("view", Vector((1.3, -4.2, 1.35)), Vector((0, 0, 0.95)), 40)
        for i in range(4):
            scn.frame_set(round(1 + 24 * i / 3))
            render(cam, a["paths"][f"f{i}"])
        return
    res = lib.build(ctx, a["id"], E.empty("preview", None, (0, 0, 0)), a["params"])
    draw_marks(res["marks"])
    if kind == "set":
        for i, m in enumerate(list(res["marks"].values())[:2]):
            ctx.figure(None, m["pos"], m["facing_deg"], i)
        for name, path in a["paths"].items():
            c = res["cams"][name]
            render(camera(name, Vector(c["pos"]), Vector(c["look"]), c["lens"]), path)
        return
    bpy.context.view_layer.update()
    ctr, r = bounds()  # before the ground exists, or it would be the bounding box
    ground()
    lens = 50
    d = r / math.sin(math.atan(18 / lens)) * 1.5  # portrait frame: the horizontal field is the tight one
    render(camera("view", ctr + Vector((-0.55, -0.8, 0.32)).normalized() * d, ctr, lens), a["paths"]["view"])


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(1)
