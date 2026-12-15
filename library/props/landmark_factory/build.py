"""Factory: sawtooth roof, chimney and a dark sign (v1 landmark builder, front towards -Y)."""


def sawtooth(w, d, h, z0=0.0):
    """right-triangle prism: slope rising toward +X, vertical glazed face at +X, extruded along Y"""
    def b(bm):
        v = [bm.verts.new(p) for p in ((-w / 2, -d / 2, z0), (w / 2, -d / 2, z0), (w / 2, -d / 2, z0 + h),
                                       (-w / 2, d / 2, z0), (w / 2, d / 2, z0), (w / 2, d / 2, z0 + h))]
        for f in ((0, 1, 2), (5, 4, 3), (0, 3, 4, 1), (1, 4, 5, 2), (2, 5, 3, 0)):
            bm.faces.new([v[i] for i in f])
    return b


def build(ctx, root, params):
    obj, e, box, cylinder, prism, text, shade, P = ctx.obj, ctx.env, ctx.box, ctx.cylinder, ctx.prism, ctx.text, ctx.shade, ctx.P
    g, w, d, h, color, label = root, params["w"], params["d"], params["h"], params["color"], params["label"]

    def lm_text(name, label, size, maxw, color, parent, loc):
        return text(name, label, size, ctx.ink_flat(color), parent, loc, maxw=maxw)

    hall = 0.62 * h
    obj("body", box(w, d, hall), e(color), g, smooth=False, outline=0.03)
    obj("plinth", box(w + 0.1, d + 0.1, 0.05 * h), e(shade(color, -0.3)), g, smooth=False)
    n = 4
    for i in range(n):
        obj("saw", sawtooth(w / n, d + 0.2, 0.2 * h, hall), e("#6d7690"), g, (-w / 2 + (i + 0.5) * w / n, 0, 0), smooth=False, outline=0.02)
        obj("sawglass", box(0.02, d * 0.9, 0.15 * h, hall + 0.02 * h), e(P["glass"]), g, (-w / 2 + (i + 1) * w / n + 0.01, 0, 0), smooth=False)
    cx, cy = 0.3 * w, 0.2 * d
    obj("chimney", cylinder(0.05 * w, 1.0 * h, 20), e(shade(color, -0.15)), g, (cx, cy, 0), outline=0.03)
    obj("chimtop", cylinder(0.062 * w, 0.06 * h, 20, 0.97 * h), e("#2a2d38"), g, (cx, cy, 0), outline=0.02)
    obj("band", box(w + 0.1, d + 0.1, 0.04 * h, 0.5 * h), e(shade(color, 0.25)), g, smooth=False)
    obj("sign", box(0.5 * w, 0.25, 0.12 * h, 0.4 * h), e("#20242e"), g, (0, -d / 2 - 0.1, 0), smooth=False, outline=0.02)
    lm_text("label", label, 0.09 * h, 0.46 * w, "#f6f2e8", g, (0, -d / 2 - 0.26, 0.46 * h))
    for x in (-0.38, -0.2, 0.2, 0.38):
        obj("win", box(0.1 * w, 0.06, 0.12 * h), e(P["glass"]), g, (x * w, -d / 2 - 0.03, 0.15 * h), smooth=False)
    obj("door", box(0.2 * w, 0.06, 0.26 * h), e("#4a4f5c"), g, (0, -d / 2 - 0.03, 0), smooth=False)
    return dict(marks={}, cams={}, parts={})
