"""Hospital: pale block, colour band and a big sign (v1 landmark builder, front towards -Y)."""


def build(ctx, root, params):
    obj, e, box, cylinder, prism, text, shade, P = ctx.obj, ctx.env, ctx.box, ctx.cylinder, ctx.prism, ctx.text, ctx.shade, ctx.P
    g, w, d, h, color, label = root, params["w"], params["d"], params["h"], params["color"], params["label"]

    def lm_text(name, label, size, maxw, color, parent, loc):
        return text(name, label, size, ctx.ink_flat(color), parent, loc, maxw=maxw)

    obj("body", box(w, d, h), e("#f2efe8"), g, smooth=False, outline=0.03)
    obj("band", box(w + 0.1, d + 0.1, 0.07 * h, 0.36 * h), e(color), g, smooth=False)
    obj("roofslab", box(w + 0.4, d + 0.4, 0.04 * h, h), e("#dcd8cf"), g, smooth=False)
    s = min(0.2 * w, 0.26 * h)
    obj("sign", box(s, 0.3, s, 0.667 * h), e(color), g, (0, -d / 2 - 0.1, 0), smooth=False, outline=0.02)
    lm_text("label", label, 0.83 * s, 0.86 * s, "#ffffff", g, (0, -d / 2 - 0.3, 0.667 * h + s / 2))
    for z in (0.13 * h, 0.52 * h):
        for x in (-0.35, -0.183, 0.183, 0.35):
            obj("win", box(0.108 * w, 0.06, 0.16 * h), e(P["glass"]), g, (x * w, -d / 2 - 0.03, z), smooth=False)
    obj("door", box(0.2 * w, 0.06, min(0.2 * w, 0.27 * h)), e(P["glass"]), g, (0, -d / 2 - 0.03, 0), smooth=False)
    return dict(marks={}, cams={}, parts={})
