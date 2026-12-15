"""Seat row centred on x = 0, seats facing -Y (marks facing 0). Marks seat_1..seat_6 are always declared: seat_i is
the i-th seat from the -X end, or the last seat when the row has fewer than i. Seat top 0.47 m; mark pos is the
ground point under the hip (about 0.1 m in front of the backrest)."""


def build(ctx, root, params):
    obj, e, box = ctx.obj, ctx.env, ctx.box
    n, style, col = params["seats"], params["style"], params["color"]
    cush, dark, metal = e(col), e(ctx.shade(col, -0.3)), e("#4a4f5c")
    plane = style == "plane"
    pitch = 0.58 if plane else 0.56
    w = 0.5 if plane else 0.54
    x0 = -(n - 1) * pitch / 2
    xs = [x0 + i * pitch for i in range(n)]
    if plane:
        for x in xs:
            obj("pan", box(w, 0.5, 0.11, 0.36, bevel=0.03), cush, root, (x, 0, 0), smooth=False, outline=0.015)
            obj("back", box(w, 0.12, 0.85, 0.42, bevel=0.04), cush, root, (x, 0.26, 0), (-0.12, 0, 0), smooth=False, outline=0.015)
            obj("head", box(0.32, 0.1, 0.2, 1.18, bevel=0.03), dark, root, (x, 0.32, 0), smooth=False, outline=0.015)
        for x in [x0 - pitch / 2 + 0.03, *[v + pitch / 2 - 0.0 for v in xs]]:
            obj("arm", box(0.07, 0.5, 0.08, 0.56, bevel=0.02), metal, root, (x, -0.0, 0), smooth=False, outline=0.01)
            obj("leg", box(0.05, 0.4, 0.4), metal, root, (x, 0.05, 0), smooth=False)
    else:
        for x in xs:
            obj("pan", box(w, 0.5, 0.07, 0.40, bevel=0.02), cush, root, (x, 0, 0), smooth=False, outline=0.015)
            obj("back", box(w, 0.07, 0.46, 0.5, bevel=0.02), cush, root, (x, 0.27, 0), (-0.1, 0, 0), smooth=False, outline=0.015)
        L = n * pitch + 0.1
        obj("beam", box(L, 0.1, 0.08, 0.3), metal, root, (0, 0.1, 0), smooth=False, outline=0.01)
        for x in (-L / 2 + 0.1, L / 2 - 0.1):
            obj("leg", box(0.06, 0.4, 0.3), metal, root, (x, 0.1, 0), smooth=False)
        for x in [x0 - pitch / 2, *[v + pitch / 2 for v in xs]]:
            obj("arm", box(0.05, 0.4, 0.05, 0.56), metal, root, (x, 0.0, 0), smooth=False)
    marks = {f"seat_{i}": dict(pos=[xs[min(i, n) - 1], 0.0, 0], facing_deg=0) for i in range(1, 7)}
    return dict(marks=marks, cams={}, parts={})
