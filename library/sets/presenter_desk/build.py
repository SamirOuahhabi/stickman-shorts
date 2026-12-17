"""Presenter desk: a calm room with one desk facing the camera, for a presenter who opens and closes an episode. Floor x -W/2..W/2, back wall at
y = BACK; floor, side walls and ceiling run on to y = -FRONT behind the cams, so no cam sees outside. The presenter sits behind the desk at the
origin side (`seat`), a guest stands at the desk's end (`guest`) and `stand` is clear floor beside the desk. A monitor stands at the left end of the
desk, its screen turned toward the presenter and the camera. With wall_emblem gear, a gear ring with circuit traces hangs behind the presenter's head."""
import math

W, H, BACK, FRONT, TH = 6.4, 2.9, 1.25, 12.0, 0.15
SEAT = 0.46  # seat top (the engine's seated hip is 0.535 m)
TOP = 0.72  # desk top
DY0, DY1 = -1.12, -0.36  # the desk top's front and back edge
DW = 2.1
EMBLEM_Z, EMBLEM_R = 1.33, 0.62


def build(ctx, root, params):
    obj, e, box, cyl, torus, flat = ctx.obj, ctx.env, ctx.box, ctx.cylinder, ctx.torus, ctx.ink_flat
    wall, trim, acc = params["wall_color"], params["trim_color"], params["accent"]
    mt, ma, mdark = e(trim), e(acc), e(ctx.shade(trim, -0.35))
    rad = math.radians
    parts = {}
    depth = BACK + FRONT
    ym = (BACK - FRONT) / 2

    # ---- the room
    parts["floor"] = obj("floor", box(W + 2 * TH, depth + TH, 0.1, -0.1), e(params["floor_color"]), root, (0, ym + TH / 2, 0), smooth=False)
    for k in range(-5, 6):
        obj("board", box(0.015, depth, 0.004), e(ctx.shade(params["floor_color"], -0.12)), root, (k * 0.58, ym, 0), smooth=False)
    parts["wall"] = obj("wall_back", box(W + 2 * TH, TH, H), e(wall), root, (0, BACK + TH / 2, 0), smooth=False)
    obj("skirt", box(W, 0.04, 0.14), mt, root, (0, BACK - 0.02, 0), smooth=False)
    for sx in (-1, 1):
        obj("wall_side", box(TH, depth, H), e(ctx.shade(wall, -0.08)), root, (sx * (W / 2 + TH / 2), ym, 0), smooth=False)
        obj("skirt", box(0.04, depth, 0.14), mt, root, (sx * (W / 2 - 0.02), ym, 0), smooth=False)
    ceil = obj("ceiling", box(W + 2 * TH, depth + TH, 0.1, H), e(ctx.shade(wall, 0.4)), root, (0, ym + TH / 2, 0), smooth=False)
    ceil.visible_shadow = False  # the sun reaches the room through it

    # ---- the emblem: a gear ring (teeth pointing in) with circuit traces
    if params["wall_emblem"] == "gear":
        g = parts["emblem"] = ctx.empty("emblem", root, (0, BACK - 0.04, EMBLEM_Z))
        R = EMBLEM_R
        pale = flat(ctx.shade(wall, 0.62))
        obj("disc", cyl(R * 0.98, 0.02, 64), flat(ctx.shade(wall, 0.22)), g, (0, 0.02, 0), (rad(90), 0, 0), smooth=False)
        obj("ring", torus(R * 1.1, R * 0.15, seg=64), mt, g, scale=(1, 0.22, 1), outline=0.012)
        for k in range(16):
            a = 2 * math.pi * k / 16
            obj("tooth", box(0.13, 0.05, 0.1, -0.05, bevel=0.012), mt, g, (math.sin(a) * R * 0.93, 0.0, math.cos(a) * R * 0.93), (0, a, 0), smooth=False)
        for rr in (1.0, 1.23):
            obj("line", torus(R * rr, 0.006, seg=64, sides=6), pale, g, (0, -0.025, 0))
        for k in range(8):  # traces: an arc of short bars ending in a ring
            a0 = 2 * math.pi * (k + 0.2) / 8
            for i in range(4):
                a = a0 + 0.085 * i
                obj("trace", box(R * 1.12 * 0.09, 0.008, 0.011, -0.0055), pale, g, (math.sin(a) * R * 1.11, -0.037, math.cos(a) * R * 1.11), (0, a, 0), smooth=False)
            a = a0 + 0.085 * 3 + 0.07
            obj("node", torus(0.017, 0.006, seg=14, sides=6), pale, g, (math.sin(a) * R * 1.11, -0.037, math.cos(a) * R * 1.11))

    # ---- shelves either side, with books
    books = (acc, "#f2d22e", "#8f5bd6", ctx.shade(wall, 0.6), "#e0584a", trim, "#2fb5b0")
    for sx in (-1, 1):
        for j, z in enumerate((1.2, 1.72)):
            g = ctx.empty("shelf", root, (sx * 1.95, BACK - 0.14, z))
            obj("plank", box(1.15, 0.26, 0.04, -0.04), mt, g, smooth=False, outline=0.01)
            x, i = -0.5, 0
            while x < (0.12 if (j + (sx > 0)) % 2 else 0.34):
                w, h = 0.05 + ctx.rng.random() * 0.035, 0.22 + ctx.rng.random() * 0.1
                obj("book", box(w, 0.18, h, bevel=0.004), e(books[(i * 3 + j * 2 + (sx > 0)) % len(books)]), g, (x + w / 2, 0.0, 0), smooth=False, outline=0.007)
                x, i = x + w + 0.006, i + 1
            if (j + (sx > 0)) % 2:
                obj("pot", cyl(0.065, 0.11, 16), e("#f1ede6"), g, (0.36, 0, 0), smooth=False, outline=0.008)
                for k in range(6):
                    a = rad(60 * k)
                    obj("leaf", ctx.ellipsoid(0.032, 0.02, 0.1, 10), e(("#4f9a58", "#62ab62")[k % 2]), g, (0.36 + 0.05 * math.sin(a), 0.05 * math.cos(a), 0.2), (0.5 * math.cos(a), -0.5 * math.sin(a), 0), outline=0.006)

    # ---- the chair
    g = ctx.empty("chair", root)
    obj("seat", box(0.48, 0.46, 0.08, SEAT - 0.08, bevel=0.03), mdark, g, smooth=False, outline=0.012)
    obj("back", box(0.46, 0.07, 0.42, SEAT + 0.08, bevel=0.03), mdark, g, (0, 0.30, 0), (-0.1, 0, 0), smooth=False, outline=0.012)
    obj("post", cyl(0.03, SEAT - 0.1, 10, 0.1), mt, g, smooth=False)
    for k in range(2):
        obj("base", box(0.6, 0.06, 0.04, 0.05), mt, g, rot=(0, 0, rad(45 + 90 * k)), smooth=False)

    # ---- the desk and what stands on it
    d = parts["desk"] = ctx.empty("desk", root, (0, (DY0 + DY1) / 2, 0))
    dd = DY1 - DY0
    wood = params["desk_color"]
    obj("top", box(DW, dd, 0.05, TOP - 0.05, bevel=0.012), e(wood), d, smooth=False, outline=0.014)
    obj("front", box(DW - 0.12, 0.03, TOP - 0.13, 0.08), mt, d, (0, -dd / 2 + 0.1, 0), smooth=False, outline=0.01)
    for sx in (-1, 1):
        obj("side", box(0.05, dd - 0.08, TOP - 0.05), mdark, d, (sx * (DW / 2 - 0.06), 0, 0), smooth=False, outline=0.01)
    m = parts["monitor"] = ctx.empty("monitor", d, (-0.72, 0.08, TOP), (0, 0, rad(38)))
    obj("foot", box(0.24, 0.17, 0.018), mdark, m, smooth=False, outline=0.008)
    obj("neck", box(0.05, 0.04, 0.16), mdark, m, (0, 0.03, 0), smooth=False)
    obj("case", box(0.62, 0.045, 0.39, 0.11, bevel=0.012), mdark, m, smooth=False, outline=0.011)
    parts["screen"] = obj("screen", box(0.57, 0.01, 0.34, 0.135), flat("#16233a"), m, (0, -0.022, 0), smooth=False)
    cols = (ctx.shade(acc, 0.3), "#f2d22e", "#a6d83a", "#f06fae", "#e6eef7")
    for i, (ind, *ws) in enumerate(((0, 0.10, 0.16), (1, 0.14, 0.08), (2, 0.08, 0.17), (2, 0.12,), (1, 0.06,), (0, 0.09, 0.12, 0.07), (1, 0.18,), (0, 0.05,))):  # lines of code
        x = -0.25 + ind * 0.045
        for k, w in enumerate(ws):
            obj("code", box(w, 0.006, 0.017), flat(cols[(i * 2 + k) % 5]), m, (x + w / 2, -0.028, 0.43 - i * 0.037), smooth=False)
            x += w + 0.02
    kb = parts["keyboard"] = ctx.empty("keyboard", d, (0, 0.14, TOP))
    obj("keys", box(0.44, 0.15, 0.02, bevel=0.006), e("#e6ebf2"), kb, smooth=False, outline=0.007)
    for r in range(3):
        obj("row", box(0.39, 0.03, 0.004, 0.02), e("#b9c4d3"), kb, (0, -0.042 + 0.042 * r, 0), smooth=False)
    obj("mouse", ctx.ellipsoid(0.034, 0.052, 0.022, 16), e("#e6ebf2"), d, (0.36, 0.13, TOP + 0.012), outline=0.006)
    mug = parts["mug"] = ctx.empty("mug", d, (0.62, 0.0, TOP))
    obj("cup", cyl(0.05, 0.11, 20), ma, mug, smooth=False, outline=0.008)
    obj("coffee", cyl(0.042, 0.004, 20, 0.109), flat("#4a2d1f"), mug, smooth=False)
    obj("handle", torus(0.032, 0.009, seg=18, sides=8), ma, mug, (0.06, 0, 0.056), outline=0.006)
    obj("pad", box(0.2, 0.27, 0.022, bevel=0.004), e("#f2d22e"), d, (0.84, 0.06, TOP), (0, 0, rad(-12)), smooth=False, outline=0.007)

    marks = dict(seat=dict(pos=[0, 0, 0], facing_deg=0), stand=dict(pos=[-1.75, -0.75, 0], facing_deg=15), guest=dict(pos=[1.6, -0.6, 0], facing_deg=-35))
    cams = dict(wide=dict(pos=[0, -5.2, 1.5], look=[0, 0.3, 1.1], lens=30),
                medium=dict(pos=[0, -3.2, 1.42], look=[0, 0.0, 1.22], lens=44),
                close=dict(pos=[0, -2.8, 1.36], look=[0, 0.0, 1.3], lens=62),
                side=dict(pos=[1.9, -3.2, 1.5], look=[-0.1, -0.1, 1.05], lens=36),
                screen=dict(pos=[0.35, -2.1, 1.25], look=[-0.72, -0.66, 1.02], lens=50))
    cams["establish"] = cams["wide"]
    return dict(marks=marks, cams=cams, parts=parts)
