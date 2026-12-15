"""Civic hall: stepped columned temple front with a pediment (v1 landmark builder, front towards -Y)."""


COLS = {6: (-0.357, -0.214, -0.071, 0.071, 0.214, 0.357), 5: (-0.3, -0.15, 0.0, 0.15, 0.3)}  # x / w


def build(ctx, root, params):
    obj, e, box, cylinder, prism, text, shade, P = ctx.obj, ctx.env, ctx.box, ctx.cylinder, ctx.prism, ctx.text, ctx.shade, ctx.P
    g, w, d, h, color, label = root, params["w"], params["d"], params["h"], params["color"], params["label"]

    def lm_text(name, label, size, maxw, color, parent, loc):
        return text(name, label, size, ctx.ink_flat(color), parent, loc, maxw=maxw)

    cols, sym = COLS[params["columns"]], params["symbol"]
    stone, dark = e(color), e(shade(color, -0.25))
    st = 0.033 * h
    for i, (sw, sd) in enumerate(((1.0, 1.0), (0.93, 0.933), (0.857, 0.867))):
        obj("step", box(w * sw, d * sd, st, i * st), stone, g, smooth=False, outline=0.02)
    z0, ch = 3 * st, 0.58 * h
    obj("cella", box(0.75 * w, 0.667 * d, ch, z0), dark, g, (0, 0.09 * d, 0), smooth=False, outline=0.02)
    for cx in cols:
        obj("col", cylinder(0.027 * w, ch, 16, z0), e("#eceef2"), g, (cx * w, -0.356 * d, 0), outline=0.02)
    eh = 0.103 * h
    obj("entab", box(0.857 * w, 0.867 * d, eh, z0 + ch), stone, g, smooth=False, outline=0.02)
    obj("ped", prism(0.886 * w, 0.889 * d, 0.224 * h, z0 + ch + eh), dark, g, smooth=False, outline=0.02)
    lm_text("label", label, 0.77 * eh, 0.78 * w, "#2a2d38", g, (0, -0.44 * d, z0 + ch + eh / 2))
    if sym:  # gold symbol on the pediment face
        lm_text("sym", sym, 0.17 * h, 0.2 * w, "#c9a227", g, (0, -0.4445 * d - 0.05, z0 + ch + eh + 0.075 * h))
    return dict(marks={}, cams={}, parts={})
