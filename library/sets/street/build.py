"""The v1/v2 street, built exactly as the old engine did. The engine adds sky, sun, lamp glow, characters and the crowd."""
import math
import random

# default footprint of each end landmark (x, y centre; w across, d deep, h tall); layout.landmarks overrides it
LM_DEFAULT = dict(left=dict(x=-17, y=5.0, w=12, d=8, h=10), right=dict(x=17, y=5.0, w=14, d=9, h=10.7))


def build(ctx, root, params):
    P, obj, box, env, shade = ctx.P, ctx.obj, ctx.box, ctx.env, ctx.shade
    layout, parts = params["layout"], {}
    rnd = random.Random(7)

    def big(n, c, w, d, h, z0, loc):
        obj(n, box(w, d, h, z0), env(P[c] if c in P else c), root, loc=loc, smooth=False)

    big("lawn", "lawn", 200, 200, 0.1, -0.13, (0, 0, 0))
    big("walk_near", "walk", 60, 3.0, 0.15, -0.15, (0, -0.2, 0))
    for x in range(-30, 31, 2):
        big("joint", shade(P["walk"], -0.1), 0.03, 3.0, 0.005, 0.0, (x, -0.2, 0))
    big("curb", "curb", 60, 0.25, 0.17, -0.15, (0, 1.42, 0))
    big("road", "road", 60, 7.0, 0.13, -0.13, (0, 5.0, 0))  # top at 0, above the lawn (-0.03)
    for x in range(-29, 30, 3):
        big("dash", "road_line", 1.6, 0.16, 0.01, 0.0, (x, 5.0, 0))
    for y in (1.75, 8.25):
        big("edge", "edge_line", 60, 0.1, 0.01, 0.0, (0, y, 0))
    big("curb_far", "curb", 60, 0.25, 0.17, -0.15, (0, 8.6, 0))
    big("walk_far", "walk", 60, 2.4, 0.15, -0.15, (0, 9.9, 0))

    for h in layout.get("houses", []):
        g = ctx.empty("house", root, (h["x"], h["y"], 0), (0, 0, 0 if h.get("front", -1) < 0 else math.pi))
        w, d, ht = h["w"], h["d"], h["h"]
        obj("hbody", box(w, d, ht), env(h.get("wall", P["houses"][0])), g, smooth=False, outline=0.02)
        obj("trim", box(w + 0.1, d + 0.1, 0.18, ht), env(P["trim"]), g, smooth=False)
        obj("roof", ctx.prism(w + 0.6, d + 0.6, 2.2, ht + 0.16), env(h.get("roof", P["roofs"][0])), g, smooth=False, outline=0.02)
        rows = (1.4, ht * 0.66)
        for wx in (-w / 4, w / 4):
            for wz in rows:
                if wz == rows[0] and wx > 0:
                    obj("door", box(0.9, 0.06, 2.0), env("#6e5a7e"), g, (wx, -d / 2 - 0.02, 0), smooth=False)
                    continue
                obj("wframe", box(1.15, 0.05, 1.25), env(P["trim"]), g, (wx, -d / 2 - 0.02, wz - 0.1), smooth=False)
                obj("glass", box(0.95, 0.06, 1.05), env(P["glass"]), g, (wx, -d / 2 - 0.03, wz), smooth=False)
        obj("hedge", box(w - 1.2, 0.8, 0.8, bevel=0.3), env(P["hedge"]), g, (0, -d / 2 - 1.2, 0), outline=0.02)

    for t in layout.get("trees", []):
        s = t.get("s", 1.0)
        g = ctx.empty("tree", root, (t["x"], t["y"], 0))
        obj("trunk", ctx.cylinder(0.13 * s, 2.2 * s, 10), env(P["trunk"]), g, smooth=False)

        def blob(bm):
            import bmesh  # inside the function: the module must import without Blender (stickman library check)
            bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.2 * s)
            for v in bm.verts:
                v.co *= 1 + rnd.uniform(-0.06, 0.06)
        c = t.get("color", P["trees"][0])
        obj("crown", blob, env(c), g, (0, 0, 2.6 * s), outline=0.02)
        obj("crown2", blob, env(shade(c, 0.12)), g, (0.7 * s, 0.3, 2.1 * s), scale=(0.65, 0.65, 0.65), outline=0.02)

    for i, lp in enumerate(layout.get("lamps", [])):
        g = ctx.empty("lamp", root, (lp["x"], lp["y"], 0))
        obj("pole", ctx.cylinder(0.05, 3.6, 12), env("#3b3f4a"), g, outline=0.01)
        # the engine swaps this head's material for the glowing bulb when the episode has world_keys
        parts[f"lamp_head_{i}"] = obj("lhead", ctx.ellipsoid(0.2, 0.2, 0.14), env("#fff3c4"), g, (0, 0, 3.7), outline=0.01)

    for side, lm in (params["landmarks"] or {}).items():
        if side not in ("left", "right") or not lm:
            continue
        box_ = dict(LM_DEFAULT[side])
        box_.update((layout.get("landmarks") or {}).get(side) or {})
        kind = lm.get("kind")
        pr = dict(w=box_["w"], d=box_["d"], h=box_["h"], label=str(lm.get("label") or ""))
        if lm.get("color"):
            pr["color"] = lm["color"]
        if not ctx.has("landmark_" + str(kind)):
            ctx.warn(f"unknown landmark kind {kind!r} on {side}, skipped")
            continue
        # +X end landmark faces -X, -X end faces +X; local front is -Y
        res = ctx.prop("landmark_" + kind, root, (box_["x"], box_["y"], 0), -90 if box_["x"] > 0 else 90, pr)
        parts["landmark_" + side] = res["root"]

    return dict(
        marks={"left": dict(pos=[-0.6, 0, 0], facing_deg=60), "centre": dict(pos=[0, 0, 0], facing_deg=0),
               "right": dict(pos=[0.6, 0, 0], facing_deg=-60)},
        cams={"establish": dict(pos=[-4.5, -7.5, 2.3], look=[0.4, 0.5, 1.2], lens=32)},
        parts=parts)
