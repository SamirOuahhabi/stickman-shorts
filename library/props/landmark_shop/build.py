"""Shop: low storefront with a striped awning (v1 landmark builder, front towards -Y)."""


def build(ctx, root, params):
    obj, e, box, cylinder, prism, text, shade, P = ctx.obj, ctx.env, ctx.box, ctx.cylinder, ctx.prism, ctx.text, ctx.shade, ctx.P
    g, w, d, h, color, label = root, params["w"], params["d"], params["h"], params["color"], params["label"]

    def lm_text(name, label, size, maxw, color, parent, loc):
        return text(name, label, size, ctx.ink_flat(color), parent, loc, maxw=maxw)

    obj("body", box(w, d, h), e(color), g, smooth=False, outline=0.03)
    obj("signband", box(w + 0.1, 0.25, 0.26 * h, 0.72 * h), e("#2a2d38"), g, (0, -d / 2 - 0.1, 0), smooth=False, outline=0.02)
    lm_text("label", label, 0.19 * h, 0.9 * w, "#f6f2e8", g, (0, -d / 2 - 0.26, 0.85 * h))
    n = 8
    aw = shade(color, -0.3)
    for i in range(n):
        obj("awn", box(w * 1.02 / n, 1.5, 0.08), e("#f6f2e8" if i % 2 else aw), g, (-w * 0.51 + (i + 0.5) * w * 1.02 / n, -d / 2 - 0.7, 0.58 * h),
            (-0.3, 0, 0), smooth=False, outline=0.012)
    obj("window", box(0.58 * w, 0.06, 0.32 * h), e(P["glass"]), g, (-0.14 * w, -d / 2 - 0.03, 0.12 * h), smooth=False)
    obj("door", box(0.15 * w, 0.06, 0.42 * h), e("#6e5a7e"), g, (0.34 * w, -d / 2 - 0.03, 0), smooth=False)
    return dict(marks={}, cams={}, parts={})
