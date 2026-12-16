"""Blender-side check (run by tests/test_walk.py): blender -b --factory-startup -P walk_slide.py -- SCENE.json OUT.json
Builds and animates the scene with the engine, then for every character and frame finds the lower foot (the ankle for the classic design, the ankle
joint of the bean) and records how far that foot moved in the world since the previous frame while it stood on the floor (ankle within 1.2 cm of its
lowest height). OUT.json: {cast id: max planted slide in cm}."""
import json
import os
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
scene, out = argv[:2]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "blender"))
os.environ["STICKMAN_NO_BLEND"] = "1"
sys.argv = [sys.argv[0], "--", scene, "resolve", out + ".resolved"]
import engine  # noqa: E402

engine.run()
scn, sc = bpy.context.scene, json.load(open(scene))
ids = [c["id"] for c in sc["cast"]] + [c["id"] for c in sc.get("crowd", [])]


def feet(cid):
    ob = [bpy.data.objects.get(f"{cid}_ft{s}") for s in "RL"]
    if ob[0] is not None:
        return [o.matrix_world.translation.copy() if o.matrix_world.to_scale().x > 0.5 else None for o in ob]
    kn = [bpy.data.objects[f"{cid}_kn{s}"] for s in "RL"]  # classic: the end of the shin
    return [o.matrix_world @ Vector((0, 0, -0.43)) if o.matrix_world.to_scale().x > 0.5 else None for o in kn]


pos = {}
for f in range(sc["render"]["frames"]):
    scn.frame_set(f)
    for cid in ids:
        pos[cid, f] = feet(cid)
res = {}
for cid in ids:
    ground = min(p.z for (c, _), ps in pos.items() if c == cid for p in ps if p is not None)
    worst = 0.0
    for f in range(1, sc["render"]["frames"]):
        cur, prev = pos[cid, f], pos[cid, f - 1]
        if None in cur or None in prev:
            continue
        k = min((0, 1), key=lambda i: cur[i].z)
        if cur[k].z - ground < 0.012 and prev[k].z - ground < 0.012:
            worst = max(worst, Vector((cur[k].x - prev[k].x, cur[k].y - prev[k].y, 0)).length * 100)
    res[cid] = round(worst, 2)
json.dump(res, open(out, "w"))
