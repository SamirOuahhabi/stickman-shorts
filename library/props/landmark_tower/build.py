"""Office tower: glass-banded high-rise with a rooftop billboard (v1 landmark builder, front towards -Y)."""


def build(ctx, root, params):
    obj, e, box, cylinder, prism, text, shade, P = ctx.obj, ctx.env, ctx.box, ctx.cylinder, ctx.prism, ctx.text, ctx.shade, ctx.P
    g, w, d, h, color, label = root, params["w"], params["d"], params["h"], params["color"], params["label"]

    def lm_text(name, label, size, maxw, color, parent, loc):
        return text(name, label, size, ctx.ink_flat(color), parent, loc, maxw=maxw)

    obj("body", box(w, d, h), e(color), g, smooth=False, outline=0.03)
    light = e(shade(color, 0.35))
    for i in range(1, min(14, int(h / 1.4))):
        obj("floor", box(w + 0.08, d + 0.08, 0.1, i * h / min(14, int(h / 1.4))), light, g, smooth=False)
    for i in range(1, 7):
        obj("mull", box(0.12, 0.06, h), light, g, (-w / 2 + i * w / 7, -d / 2 - 0.03, 0), smooth=False)
    obj("crown", box(0.8 * w, 0.8 * d, 0.06 * h, h), e(shade(color, -0.2)), g, smooth=False, outline=0.02)
    sh = max(1.4, 0.14 * h)
    z = h + 0.06 * h + 0.5
    for x in (-0.38 * w, 0.38 * w):
        obj("post", box(0.2, 0.2, 0.5), e("#3b3f4a"), g, (x, -0.3 * d, h + 0.06 * h), smooth=False)
    obj("board", box(0.9 * w, 0.25, sh, z), e("#20242e"), g, (0, -0.3 * d, 0), smooth=False, outline=0.02)
    lm_text("label", label, 0.72 * sh, 0.84 * w, "#f6f2e8", g, (0, -0.3 * d - 0.2, z + sh / 2))
    return dict(marks={}, cams={}, parts={})
