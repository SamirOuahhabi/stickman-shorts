"""Chunky cartoon airliner, ~30 m nose to tail, nose towards -Y, centred on the origin, wheels on z = 0."""
import math

L, R, ZC = 30.0, 1.9, 3.6  # length, fuselage radius, fuselage axis height


def radius(s):
    """fuselage radius at distance s from the nose"""
    if s < 4:
        return R * math.sqrt(max(0.0, 1 - ((4 - s) / 4) ** 2))
    if s < 20:
        return R
    return R * (1 - 0.8 * ((s - 20) / 10) ** 1.4)


def slab(pts, t, plane="xy", c=0.0):
    """flat polygon (a, b) extruded t thick: plane xy -> (x, y) at height c; plane yz -> (y, z) at x = c"""
    def b(bm):
        m = (lambda a, q, k: (a, q, c + k * t / 2)) if plane == "xy" else (lambda a, q, k: (c + k * t / 2, a, q))
        lo = [bm.verts.new(m(a, q, -1)) for a, q in pts]
        hi = [bm.verts.new(m(a, q, 1)) for a, q in pts]
        bm.faces.new(lo)
        bm.faces.new(hi)
        n = len(pts)
        for i in range(n):
            bm.faces.new((lo[i], lo[(i + 1) % n], hi[(i + 1) % n], hi[i]))
    return b


def build(ctx, root, params):
    obj, e, box, cyl = ctx.obj, ctx.env, ctx.box, ctx.cylinder
    liv, white, dark = e(params["livery"]), e("#f4f6fa"), e("#232a38")
    stripe, grey = e(params["stripe"]), e("#aeb6c4")
    y0 = -L / 2
    profile = [(radius(s), L / 2 - s) for s in [i * 0.5 for i in range(int(L * 2) + 1)]]  # z runs tail (bottom) .. nose (top)
    obj("fuselage", ctx.lathe(list(reversed(profile)), seg=36, n=1), white, root, (0, 0, ZC),
        (math.pi / 2, 0, 0), outline=0.04)  # rot +90 about X sends +z to -Y: the nose (top of the profile) points to -Y
    # stripe along each side and the cabin windows above it
    for sg in (-1, 1):
        obj("stripe", box(0.06, 14.0, 0.4, 0), stripe, root, (sg * (R - 0.012), y0 + 12.0, ZC - 0.35), smooth=False)
        for i in range(14):
            obj("win", box(0.08, 0.55, 0.5, 0, bevel=0.1), dark, root, (sg * (R - 0.03), y0 + 5.6 + i * 1.0, ZC + 0.3), smooth=False)
        obj("door", box(0.07, 1.1, 2.0, 0, bevel=0.05), grey, root, (sg * (R - 0.02), y0 + 4.0, ZC - 0.8), smooth=False)
    # cockpit: dark windscreen wedge on the nose
    for sg in (-1, 1):
        obj("cockpit", box(0.9, 0.12, 0.55, 0, bevel=0.1), dark, root, (sg * 0.95, y0 + 2.0, ZC + 0.75), (0, 0, -sg * 0.55), smooth=False)
    for sg in (-1, 1):  # swept low wings
        obj("wing", slab([(sg * 1.6, -3.5), (sg * 15.0, 4.2), (sg * 15.0, 6.6), (sg * 1.6, 3.8)], 0.32, "xy", ZC - 0.75),
            white, root, outline=0.03)
        obj("tip", slab([(sg * 15.0, 4.2), (sg * 15.9, 5.0), (sg * 15.9, 6.6), (sg * 15.0, 6.6)], 0.32, "xy", ZC - 0.75),
            liv, root, outline=0.02)
        ex, ey = sg * 6.4, -1.6
        obj("pylon", box(0.35, 2.2, 0.6, 0), grey, root, (ex, ey + 0.4, ZC - 1.35), smooth=False)
        obj("engine", cyl(1.0, 3.2, 28, -1.6), white, root, (ex, ey, 1.55), (math.pi / 2, 0, 0), outline=0.03)
        obj("cowl", cyl(1.04, 0.5, 28, -1.7), liv, root, (ex, ey - 1.4, 1.55), (math.pi / 2, 0, 0), outline=0.02)
        obj("intake", cyl(0.7, 0.05, 24, 0), dark, root, (ex, ey - 1.72, 1.55), (math.pi / 2, 0, 0))
        obj("fan", ctx.ellipsoid(0.28, 0.4, 0.28, 12), grey, root, (ex, ey - 1.65, 1.55))
        # horizontal stabiliser
        obj("stab", slab([(sg * 0.8, 9.2), (sg * 6.2, 12.9), (sg * 6.2, 14.2), (sg * 0.8, 14.0)], 0.22, "xy", ZC + 0.5),
            white, root, outline=0.02)
        # main gear
        gx = sg * 2.7
        obj("strut", box(0.22, 0.22, 1.9, 0.5), grey, root, (gx, 1.4, 0), smooth=False, outline=0.01)
        for dy in (-0.45, 0.45):
            obj("wheel", cyl(0.55, 0.3, 20, -0.15), dark, root, (gx, 1.4 + dy, 0.55), (0, math.pi / 2, 0), outline=0.02)
    obj("fin", slab([(6.8, ZC + 1.3), (11.6, ZC + 6.6), (14.3, ZC + 6.6), (14.6, ZC + 1.0)], 0.3, "yz", 0), liv, root,
        (0, 0, 0), outline=0.03)
    obj("nose_strut", box(0.18, 0.18, 1.7, 0.6), grey, root, (0, y0 + 4.5, 0), smooth=False, outline=0.01)
    obj("nose_wheel", cyl(0.42, 0.3, 20, -0.15), dark, root, (0, y0 + 4.5, 0.42), (0, math.pi / 2, 0), outline=0.02)
    return dict(marks={}, cams={}, parts={})
