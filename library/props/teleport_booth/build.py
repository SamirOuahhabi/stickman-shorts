"""Teleport booth: ~1.3 m wide, 2.5 m tall capsule open at the front (-Y), glow rings top and bottom, a plinth.
parts: glow = the top ring; every glowing piece shares ONE material (glow.active_material), so an effect can
brighten or recolour all of them at once."""
import math


def arc_wall(r0, r1, a0, a1, z0, z1, seg=28):
    """curved wall segment between radii r0 < r1 and angles a0..a1 (radians, 0 = +X, 90deg = +Y = the back)"""
    def b(bm):
        n = seg + 1
        cols = []
        for i in range(n):
            a = a0 + (a1 - a0) * i / seg
            c, s = math.cos(a), math.sin(a)
            cols.append([bm.verts.new((r * c, r * s, z)) for r in (r0, r1) for z in (z0, z1)])
        for p, q in zip(cols, cols[1:]):
            # vertex order in a column: (r0,z0) (r0,z1) (r1,z0) (r1,z1)
            bm.faces.new((p[0], q[0], q[1], p[1]))  # inner face
            bm.faces.new((p[2], p[3], q[3], q[2]))  # outer face
            bm.faces.new((p[1], q[1], q[3], p[3]))  # top edge
            bm.faces.new((p[0], p[2], q[2], q[0]))  # bottom edge
        for col in (cols[0], cols[-1]):
            bm.faces.new((col[0], col[1], col[3], col[2]))
    return b


def build(ctx, root, params):
    obj, e, box, cyl, torus = ctx.obj, ctx.env, ctx.box, ctx.cylinder, ctx.torus
    acc, body = params["accent"], params["body"]
    glow_m = ctx.flat("booth_glow", ctx.hexc(acc))
    shell, dark = e(body), e(ctx.shade(body, -0.35))
    R_OUT, R_IN, H = 0.72, 0.64, 2.5
    obj("plinth", cyl(0.98, 0.14, 40, -0.13),  # sunk: top at z=0.01 so feet at a z=0 mark stand on the floor
        e(ctx.shade(body, -0.2)), root, outline=0.02)
    obj("floor", cyl(0.7, 0.012, 40, 0.0), e(ctx.shade(acc, 0.7)), root)
    # shell: open wedge of 100 degrees at the front (-Y), so the doorway is ~1.1 m wide
    gap = math.radians(50)
    a0, a1 = -math.pi / 2 + gap, 3 * math.pi / 2 - gap
    obj("wall", arc_wall(R_IN, R_OUT, a0, a1, 0.01, 2.4), shell, root, smooth=False, outline=0.02)
    obj("liner", arc_wall(R_IN - 0.04, R_IN, a0, a1, 0.01, 2.4), dark, root, smooth=False)
    obj("roof", cyl(0.84, 0.16, 40, 2.4), shell, root, outline=0.02)
    obj("cap", cyl(0.55, 0.06, 40, 2.56), dark, root, outline=0.02)
    parts = {}
    for sgn in (-1, 1):  # door jambs with a glowing strip
        a = -math.pi / 2 + sgn * gap
        x, y = 0.68 * math.cos(a), 0.68 * math.sin(a)
        obj("jamb", box(0.16, 0.16, 2.3, 0.0), dark, root, (x, y, 0), (0, 0, a + math.pi / 2), smooth=False, outline=0.015)
        obj("strip", box(0.04, 0.05, 2.0, 0.28), glow_m, root, (x + 0.0, y - 0.09, 0), (0, 0, a + math.pi / 2))
    parts["glow"] = obj("ring_top", torus(0.74, 0.05, 48, 8, axis="Z"), glow_m, root, (0, 0, 2.3))
    obj("ring_mid", torus(0.74, 0.04, 48, 8, axis="Z"), glow_m, root, (0, 0, 0.45))
    obj("ring_base", torus(0.9, 0.04, 48, 8, axis="Z"), glow_m, root, (0, 0, 0.03))
    obj("beacon", ctx.ellipsoid(0.18, 0.18, 0.1), glow_m, root, (0, 0, 2.66))
    return dict(marks=dict(inside=dict(pos=[0, 0, 0], facing_deg=0), front=dict(pos=[0, -2.3, 0], facing_deg=180)),
                cams={}, parts=parts)
