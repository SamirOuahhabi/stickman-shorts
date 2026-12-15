"""Airport gate. Floor x -9..9, y -9..8; window wall at y = 8 with an airliner parked outside (nose towards -X/-Y,
about 20 m beyond the glass). Seat rows face the camera (-Y), the board stands at the right."""

X0, X1, Y0, Y1 = -7.0, 7.0, -9.0, 8.0
BOARD = (3.3, 4.2)
STAND = [(-4.8, 6.9, 175), (-2.0, 6.8, 190), (5.6, 6.9, 165), (-5.4, -1.0, 200)]  # extra standing spots


def build(ctx, root, params):
    obj, e, box = ctx.obj, ctx.env, ctx.box
    light, mid, dark = "#eef1f5", "#c9d0dc", "#3a4252"
    obj("floor", box(X1 - X0, Y1 - Y0, 0.1, -0.1), e("#9fb0c4"), root, (0, (Y0 + Y1) / 2, 0), smooth=False)
    obj("carpet", box(13.6, 5.0, 0.02, 0), e("#6f86a6"), root, (0, 3.6, 0), smooth=False)
    obj("tarmac", box(140, 90, 0.1, -0.15), e("#8a93a0"), root, (0, Y1 + 45, 0), smooth=False)
    obj("tarmac_line", box(0.25, 80, 0.02, -0.05), e("#f2cb3c"), root, (6, Y1 + 45, 0), (0, 0, 0.0), smooth=False)
    # window wall: low sill, lintel, mullions, side walls
    obj("sill", box(X1 - X0, 0.5, 0.9), e(mid), root, (0, Y1, 0), smooth=False, outline=0.02)
    obj("lintel", box(X1 - X0 + 0.6, 0.5, 1.0, 4.4), e(light), root, (0, Y1, 0), smooth=False, outline=0.02)
    for i in (-1.5, -0.5, 0.5, 1.5):
        obj("mullion", box(0.16, 0.24, 3.5, 0.9), e(dark), root, (i * 3.5, Y1, 0), smooth=False, outline=0.015)
    for sg in (-1, 1):
        obj("wall", box(0.3, Y1 - Y0, 5.4), e(light), root, (sg * (X1 + 0.15), (Y0 + Y1) / 2, 0), smooth=False, outline=0.02)
    obj("gate_sign", box(2.0, 0.12, 0.5, 4.6), e("#f2cb3c"), root, (0, Y1 - 0.3, 0), smooth=False, outline=0.02)
    ctx.text("gate_txt", "GATE " + params["gate"], 0.34, ctx.ink_flat("#20242e"), root, (0, Y1 - 0.38, 4.85), maxw=1.8, extrude=0.02)
    # the plane, parked at an angle: nose towards the camera side
    ctx.prop("airliner", root, (0.0, 30.0, 0), -25, dict(livery=params["livery"]))
    # seat rows, facing the camera
    rows = [(-1.9, 2.0), (-1.9, 5.0)]
    res = [ctx.prop("seat_row", root, (x, y, 0), 0, dict(seats=3, style="airport", color="#3b6fb6")) for x, y in rows]
    ctx.prop("departure_board", root, (BOARD[0], BOARD[1], 0), 0,
             dict(title=params["board_title"], rows=params["board_rows"], highlight=params["highlight"]))
    # extras: free seats (row 0 seat 3, row 1 all), then standing
    free = [(rows[0][0] + (i - 1) * 0.56, rows[0][1]) for i in (2,)] + [(rows[1][0] + (i - 1) * 0.56, rows[1][1]) for i in range(3)]
    ctx.rng.shuffle(free)
    for k in range(params["passengers"]):
        if k < len(free):
            ctx.figure(root, (free[k][0], free[k][1], 0), 0, 100 + k, "sit")
        else:
            x, y, f = STAND[(k - len(free)) % len(STAND)]
            ctx.figure(root, (x, y, 0), f, 100 + k)
    m = res[0]["marks"]
    marks = dict(window=dict(pos=[0.0, 7.1, 0], facing_deg=180),
                 seat_1=dict(pos=[rows[0][0] + m["seat_1"]["pos"][0], rows[0][1], 0], facing_deg=0),
                 seat_2=dict(pos=[rows[0][0] + m["seat_2"]["pos"][0], rows[0][1], 0], facing_deg=0),
                 board=dict(pos=[BOARD[0], BOARD[1] - 1.6, 0], facing_deg=0))
    cams = dict(establish=dict(pos=[0.8, -7.0, 4.2], look=[0.8, 6.0, 0.5], lens=24),
                board=dict(pos=[BOARD[0] - 0.6, -1.6, 1.5], look=[BOARD[0], BOARD[1], 2.0], lens=26),
                window=dict(pos=[-0.8, 3.8, 1.75], look=[-1.8, 22.0, 2.6], lens=28))
    return dict(marks=marks, cams=cams, parts={})
