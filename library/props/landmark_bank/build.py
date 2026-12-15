"""Bank: civic columns, gold $ on the pediment and a vault door (v1 landmark builder, front towards -Y)."""


def build(ctx, root, params):
    obj, e, box, cylinder, prism, text, shade, P = ctx.obj, ctx.env, ctx.box, ctx.cylinder, ctx.prism, ctx.text, ctx.shade, ctx.P
    g, w, d, h, color, label = root, params["w"], params["d"], params["h"], params["color"], params["label"]

    def lm_text(name, label, size, maxw, color, parent, loc):
        return text(name, label, size, ctx.ink_flat(color), parent, loc, maxw=maxw)

    ctx.prop("landmark_civic", root, params=dict(w=w, d=d, h=h, color=color, label=label, columns=5, symbol="$"))
    obj("vault", box(0.1 * w, 0.06, 0.28 * h, 0.099 * h), e("#8a6a2f"), g, (0, -0.245 * d - 0.03, 0), smooth=False)
    return dict(marks={}, cams={}, parts={})
