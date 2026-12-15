"""School: brick building with a gabled entrance bay and a clock (v1 landmark builder, front towards -Y)."""
import math


def build(ctx, root, params):
    obj, e, box, cylinder, prism, text, shade, P = ctx.obj, ctx.env, ctx.box, ctx.cylinder, ctx.prism, ctx.text, ctx.shade, ctx.P
    g, w, d, h, color, label = root, params["w"], params["d"], params["h"], params["color"], params["label"]

    def lm_text(name, label, size, maxw, color, parent, loc):
        return text(name, label, size, ctx.ink_flat(color), parent, loc, maxw=maxw)

    obj("body", box(w, d, h), e(color), g, smooth=False, outline=0.03)
    obj("cornice", box(w + 0.3, d + 0.3, 0.05 * h, h), e("#e8e2d4"), g, smooth=False)
    bw, bd = 0.38 * w, 1.0
    yf = -d / 2 - bd
    obj("bay", box(bw, bd + 0.3, 1.12 * h), e(shade(color, 0.12)), g, (0, -d / 2 - bd / 2 + 0.15, 0), smooth=False, outline=0.025)
    obj("gable", prism(bw + 0.4, bd + 0.5, 0.16 * h, 1.12 * h), e("#8f94a3"), g, (0, -d / 2 - bd / 2 + 0.15, 0), smooth=False, outline=0.02)
    obj("door", box(0.14 * w, 0.08, 0.26 * h), e("#6e5a7e"), g, (0, yf - 0.03, 0), smooth=False)
    obj("banner", box(0.34 * w, 0.1, 0.11 * h, 0.4 * h), e("#f1ede6"), g, (0, yf - 0.05, 0), smooth=False)
    lm_text("label", label, 0.09 * h, 0.31 * w, "#2a2d38", g, (0, yf - 0.16, 0.455 * h))
    r = 0.075 * h
    obj("clock", cylinder(r, 0.08, 28, -0.04), e("#ffffff"), g, (0, yf - 0.05, 0.84 * h), (math.pi / 2, 0, 0), outline=0.015)
    obj("hand1", box(0.04, 0.03, 0.8 * r, 0.0), e("#20242e"), g, (0, yf - 0.1, 0.84 * h), smooth=False)
    obj("hand2", box(0.7 * r, 0.03, 0.04), e("#20242e"), g, (0.3 * r, yf - 0.1, 0.84 * h), smooth=False)
    for z in (0.12 * h, 0.55 * h):
        for x in (-0.41, -0.29, 0.29, 0.41):
            obj("wframe", box(0.085 * w, 0.05, 0.2 * h), e("#f1ede6"), g, (x * w, -d / 2 - 0.02, z - 0.01 * h), smooth=False)
            obj("glass", box(0.07 * w, 0.06, 0.18 * h), e(P["glass"]), g, (x * w, -d / 2 - 0.03, z), smooth=False)
    return dict(marks={}, cams={}, parts={})
