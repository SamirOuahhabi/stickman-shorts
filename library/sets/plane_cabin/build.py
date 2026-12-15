"""Airliner cabin cutaway, 2+2 seats, aisle along Y, rows facing -Y (towards a camera at the front). The +X side
has a wall with oval sky-coloured windows; the -X side is open (low lip) so the shared sky lighting reaches in; no
ceiling, only overhead bins on a thin strip each side. Row i is at y = 1.2 + 0.95 i; marks are in row 0."""

PITCH, Y_FIRST, XW = 0.95, 1.2, 1.5  # row pitch, first row y, inner face of the +X wall


def build(ctx, root, params):
    obj, e, box = ctx.obj, ctx.env, ctx.box
    n = params["rows"]
    yend = Y_FIRST + PITCH * (n - 1) + 1.2
    light, mid, dark = "#eef1f5", "#c9d0dc", "#3a4252"
    seat = "#3b6fb6"
    L = yend + 3.0
    yc = (yend - 3.0) / 2
    obj("floor", box(3.4, L, 0.1, -0.1), e("#5b6b80"), root, (0, yc, 0), smooth=False, outline=0.02)
    obj("aisle", box(0.5, L, 0.012, 0), e("#d9534f"), root, (0, yc, 0), smooth=False)
    obj("lip", box(0.12, L, 0.4, 0), e(mid), root, (-1.7, yc, 0), smooth=False, outline=0.02)
    obj("wall", box(0.15, L, 2.4), e(light), root, (XW + 0.075, yc, 0), smooth=False, outline=0.02)
    obj("rear", box(3.4, 0.15, 2.4), e(mid), root, (0, yend, 0), smooth=False, outline=0.02)
    obj("rear_door", box(0.9, 0.06, 1.9, 0), e(dark), root, (0, yend - 0.1, 0), smooth=False)
    for sg, x in ((1, 1.25), (-1, -1.25)):  # overhead bins hang from a thin ceiling strip
        obj("bin", box(0.55, L - 3.2, 0.4, 1.75, bevel=0.06), e(light), root, (x, yc + 0.1, 0), smooth=False, outline=0.02)
        obj("strip", box(0.9, L - 3.2, 0.06, 2.3), e(mid), root, (sg * 1.25, yc + 0.1, 0), smooth=False)
    for y in [Y_FIRST - 0.5 + PITCH * i for i in range(0, n + 1, 2)]:
        obj("rib", box(0.06, 0.06, 2.3), e(mid), root, (-1.72, y, 0), smooth=False)
    marks_src, taken, free = {}, {(0, "R", 0), (0, "R", 1)}, []
    for i in range(n):
        y = Y_FIRST + PITCH * i
        for side, xc in (("R", 0.88), ("L", -0.88)):
            r = ctx.prop("seat_row", root, (xc, y, 0), 0, dict(seats=2, style="plane", color=seat))
            if i == 0 and side == "R":
                marks_src = r["marks"]
            for k in range(2):
                if (i, side, k) not in taken:
                    free.append((xc + (k - 0.5) * 0.58, y))
        obj("win", ctx.ellipsoid(0.05, 0.2, 0.28, 16), e(light), root, (XW - 0.02, y, 1.2), outline=0.01)
        obj("pane", ctx.ellipsoid(0.03, 0.15, 0.22, 16), ctx.ink_flat("#9fd0f0"), root, (XW - 0.05, y, 1.2))
    ctx.rng.shuffle(free)
    for k, (x, y) in enumerate(free[:params["passengers"]]):
        ctx.figure(root, (x, y, 0), 0, 200 + k, "sit")
    y1 = Y_FIRST
    p = lambda k: [0.88 + marks_src[k]["pos"][0], y1, 0]
    marks = dict(seat_aisle=dict(pos=p("seat_1"), facing_deg=0), seat_window=dict(pos=p("seat_2"), facing_deg=0))
    cams = dict(establish=dict(pos=[0.15, -2.6, 1.6], look=[0.1, 6.0, 1.1], lens=26),
                window=dict(pos=[0.2, y1 - 2.2, 1.2], look=[1.2, y1, 1.15], lens=30))
    return dict(marks=marks, cams=cams, parts={})
