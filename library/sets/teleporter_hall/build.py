"""Teleporter hall. Hall floor x -8..8, y -9..10; glass wall at y = 10 (frame only: the backdrop shows through the
gaps); booth centred at (0, 6) with its door towards the camera (-Y); backdrop landmark outside at y = 28."""
import math

BOOTH_Y = 6.0
HALL_W, Y0, Y1 = 6.0, -8.0, 10.0


def build(ctx, root, params):
    obj, e, box, cyl = ctx.obj, ctx.env, ctx.box, ctx.cylinder
    acc = params["accent"]
    light, mid, dark = "#e6ebf2", "#c4cdd9", "#3a4252"
    accm = ctx.flat("hall_accent", ctx.hexc(acc))
    # floor, outside plaza
    obj("floor", box(2 * HALL_W, Y1 - Y0, 0.1, -0.1), e("#dfe5ec"), root, (0, (Y0 + Y1) / 2, 0), smooth=False)
    obj("plaza", box(120, 70, 0.1, -0.15), e("#c9d3cc"), root, (0, Y1 + 35, 0), smooth=False)
    # glowing guide lines from the entry to the booth
    for x in (-0.9, 0.9):
        obj("line", box(0.08, BOOTH_Y - 0.6 - Y0, 0.01, 0), accm, root, (x, (Y0 + BOOTH_Y - 0.6) / 2, 0))
    # side walls (solid, light) with a dark skirting
    for sg in (-1, 1):
        obj("wall", box(0.3, Y1 - Y0, 5.0), e(light), root, (sg * (HALL_W + 0.15), (Y0 + Y1) / 2, 0), smooth=False, outline=0.02)
        obj("skirt", box(0.34, Y1 - Y0, 0.4), e(mid), root, (sg * (HALL_W + 0.15), (Y0 + Y1) / 2, 0), smooth=False)
        obj("wstrip", box(0.05, Y1 - Y0, 0.08, 2.6), accm, root, (sg * (HALL_W - 0.02), (Y0 + Y1) / 2, 0))
    # glass wall frame: sill, lintel, mullions
    obj("sill", box(2 * HALL_W, 0.4, 0.5), e(mid), root, (0, Y1, 0), smooth=False, outline=0.02)
    obj("lintel", box(2 * HALL_W + 0.6, 0.4, 0.7, 4.8), e(light), root, (0, Y1, 0), smooth=False, outline=0.02)
    for i in range(-3, 4):
        obj("mullion", box(0.14, 0.2, 4.3, 0.5), e(dark), root, (i * 2.0, Y1, 0), smooth=False, outline=0.015)
    obj("transom", box(2 * HALL_W, 0.16, 0.1, 2.8), e(dark), root, (0, Y1, 0), smooth=False)
    # backdrop landmark outside
    kind = params["backdrop"]
    if kind != "none":
        pr = ctx.prop("landmark_" + kind, root, (0, 24, 0), 0, dict(label=params["label"]))
        pr["root"].scale = (1.25, 1.25, 1.25)
    # booth
    booth = ctx.prop("teleport_booth", root, (0, BOOTH_Y, 0), 0, dict(accent=acc))
    # overhead sign hung in front of the glass, above the booth
    obj("sign_bar", box(3.2, 0.12, 0.6, 3.6), e(dark), root, (0, BOOTH_Y + 2.6, 0), smooth=False, outline=0.02)
    ctx.text("sign", params["sign"], 0.4, accm, root, (0, BOOTH_Y + 2.52, 3.9), maxw=2.9, extrude=0.02)
    # railings along the walkway
    for sg in (-1, 1):
        x = sg * 2.3
        for y in (-3.0, 1.0):
            obj("post", box(0.1, 0.1, 1.0), e(dark), root, (x, y, 0), smooth=False, outline=0.01)
        obj("rail", box(0.07, 4.1, 0.07, 0.95), accm, root, (x, -1.0, 0))
        obj("rail2", box(0.05, 4.1, 0.05, 0.55), e(mid), root, (x, -1.0, 0))
    # benches against the side walls, pillars for depth
    for sg in (-1, 1):
        ctx.prop("seat_row", root, (sg * (HALL_W - 0.6), 2.0, 0), -90 * sg, dict(seats=3, style="airport", color="#5a6a82"))
        ctx.prop("seat_row", root, (sg * (HALL_W - 0.6), -3.5, 0), -90 * sg, dict(seats=3, style="airport", color="#5a6a82"))
        for y in (-5.5, -1.5, 4.0):
            obj("pillar", cyl(0.25, 5.0, 16), e(light), root, (sg * 4.6, y, 0), outline=0.02)
            obj("pillar_ring", cyl(0.27, 0.1, 16, 2.4), accm, root, (sg * 4.6, y, 0))
    f = BOOTH_Y - 2.3
    marks = dict(booth_inside=dict(pos=[0, BOOTH_Y, 0], facing_deg=0),
                 booth_front=dict(pos=[0, f, 0], facing_deg=180),
                 booth_exit=dict(pos=[0, f, 0], facing_deg=0),  # same spot, facing out: where someone stepping out of the booth ends
                 booth_side=dict(pos=[1.1, f, 0], facing_deg=-90),
                 entry_a=dict(pos=[-0.45, 0, 0], facing_deg=180),
                 entry_b=dict(pos=[0.45, 0, 0], facing_deg=180))
    cams = dict(establish=dict(pos=[-3.2, -6.0, 2.4], look=[0.2, 3.4, 1.5], lens=24),
                booth=dict(pos=[-1.7, -0.6, 1.6], look=[0, 4.8, 1.3], lens=30),
                side=dict(pos=[-2.4, 0.9, 1.5], look=[0.55, f, 1.2], lens=32))
    return dict(marks=marks, cams=cams, parts=dict(booth_glow=booth["parts"]["glow"]))
