"""Parametric interior, enclosed. Floor x -W/2..W/2, y 0..D; back wall at y = D, side walls at x = +-W/2, a ceiling at z = H
(it casts no shadow, so the sun still reaches the floor). Floor, side walls and ceiling run on to y = -YF behind the cams, so
every cam stands inside the box at eye height and sees only room (and the daylight card behind a window or open door).
The front end at y = -YF is never in view. Furniture is built facing -Y in a local frame whose origin is the ground point
under the hip (the sit mark), then turned by `rot`: facing_deg f is the group's rotation_z in degrees. Seats are 0.46 m (the
engine's seated hip is 0.535 m; legs may dangle).

Layout order, so nothing ever collides at any allowed size: floor furniture first (its plan footprints go into `occ`), then
the window and door are slid along their walls (and made narrower if they must) into a stretch that is free, then loose
decor (lamp, plant), then the standing marks `center`, `left`, `right` (settled on the nearest free floor spot), and last the
`door` and `window` marks. Marks and cams that the dressing, window or door setting does not have are hidden by the `when`
block of asset.json; the build still returns them (parked at `center`) so the names always match."""
import math

TH = 0.15  # wall thickness
YF = 14.0  # how far the room runs on in front of y = 0
SEAT = 0.46  # seat top (the engine's seated hip, SIT_HIP in blender/engine.py, is 0.535 m)
WOOD, DARK, METAL, DOORC = "#c8975e", "#7d5636", "#5b6270", "#8a5a38"
GREENS = ("#4f9a58", "#3f8a4c", "#62ab62")
GOODS = ("#e4665a", "#f2b84b", "#5aa469", "#4f8fd0", "#ae7ad0", "#f4f0e6")
SIT_SEATS = ["sofa_1", "sofa_2", "sofa_3", "desk_1.seat", "desk_2.seat", "row1.seat_1", "row1.seat_2", "row1.seat_3",
             "row2.seat_1", "row2.seat_2", "row2.seat_3", "teacher.seat", "counter.staff", "seat_1", "seat_2", "seat_3", "seat_4"]
SEATED = [n for n in SIT_SEATS if n != "counter.staff"]  # the staff stand behind the counter
STAND = ["center", "left", "right", "door", "window", "board", "desk_1.visit", "desk_2.visit", "counter.customer",
         "queue_1", "queue_2", "queue_3", "queue_4"]
CAMS = ["establish", "wide", "left", "right", "door", "window", "high", "sofa", "desk_1", "desk_2", "board", "rows", "shelves",
        "counter", "seats", "display"]
TAN_H = 20.25 / 2  # tan of the half horizontal field of a portrait frame = TAN_H / lens (landscape: 18 / lens); sensor 36 mm, as the engine's camera
EYE = 1.5  # camera height, a standing head
WIN_OPTS, DOOR_OPTS = (1.3, 1.1, 0.9, 0.8), (0.95, 0.85, 0.8)  # widest first: an opening gets narrower only when the room is tight
SHOP_CENTER = (-4.0, 0.25)  # `center` of the shop: metres from the counter in x, fraction of the depth in y
WAIT_CENTER = (-0.42, 0.62)  # `center` of the waiting room: fractions of the width and the depth
SHOP_LEFT = (-0.42, 0.4)  # `left` of the shop and the waiting room: fractions of the width and the depth
WAIT_LEFT = (-0.42, 0.3)
QUEUE = (-0.66, -0.24)  # step of the queue marks away from the customer, per place: toward the left (and a little to the front)
MARK_R = 0.3  # a standing character's radius; marks keep this clear of walls and furniture


def facing(dx, dy):
    return round(math.degrees(math.atan2(dx, -dy)), 1)


def rects_hit(a, b):
    """do two plan rectangles (cx, cy, hw, hd, yaw) overlap (separating axes)"""
    for r in (a, b):
        for ang in (r[4], r[4] + math.pi / 2):
            ax, ay = math.cos(ang), math.sin(ang)
            lo, hi = [], []
            for q in (a, b):
                c = q[0] * ax + q[1] * ay
                ext = q[2] * abs(math.cos(q[4] - ang)) + q[3] * abs(math.sin(q[4] - ang))
                lo.append(c - ext)
                hi.append(c + ext)
            if hi[0] <= lo[1] or hi[1] <= lo[0]:
                return False
    return True


def circle_hits(x, y, r, q):
    """does the circle (x, y, r) touch the plan rectangle q = (cx, cy, hw, hd, yaw)"""
    dx, dy = x - q[0], y - q[1]
    lx, ly = dx * math.cos(q[4]) + dy * math.sin(q[4]), -dx * math.sin(q[4]) + dy * math.cos(q[4])
    return math.hypot(max(abs(lx) - q[2], 0.0), max(abs(ly) - q[3], 0.0)) < r


NEAR = sorted(((0.1 * i, 0.1 * j) for i in range(-40, 41) for j in range(-40, 41)), key=lambda p: p[0] ** 2 + p[1] ** 2)  # offsets, nearest first


def build(ctx, root, params):
    obj, e, box, cyl, ell = ctx.obj, ctx.env, ctx.box, ctx.cylinder, ctx.ellipsoid
    W, D, H = params["width"], params["depth"], params["height"]
    dress, acc = params["dressing"], params["accent"]
    mw, mf, mt, ma = e(params["wall_color"]), e(params["floor_color"]), e(params["trim_color"]), e(acc)
    mwood, mdark, mmetal = e(WOOD), e(DARK), e(METAL)
    rad = math.radians
    parts = {}

    # ---- plan bookkeeping: `occ` holds what a standing character must keep clear of (furniture, wall decor, window/door space)
    occ = []

    def reserve(cx, cy, hw, hd, yaw=0.0):
        occ.append((cx, cy, hw, hd, yaw))

    def foot(gx, gy, rot, xl, xh, yl, yh):
        """reserve the rectangle x xl..xh, y yl..yh of a group at (gx, gy) turned `rot` degrees"""
        lx, ly, a = (xl + xh) / 2, (yl + yh) / 2, rad(rot)
        reserve(gx + lx * math.cos(a) - ly * math.sin(a), gy + lx * math.sin(a) + ly * math.cos(a), (xh - xl) / 2, (yh - yl) / 2, a)

    def spot_free(x, y, r=MARK_R, pad=0.1):
        return (-W / 2 + r + pad <= x <= W / 2 - r - pad and r + pad <= y <= D - r - pad and not any(circle_hits(x, y, r, q) for q in occ))

    # ---- openings (asset.json `needs` rejects a classroom door/window on the left or back wall; the mapping below only guards direct calls)
    win, door = params["window"], params["door"]
    if dress == "classroom":  # the board takes the left wall and the teacher's desk the back wall
        win, door = ["right" if s in ("left", "back") else s for s in (win, door)]
    ops = {"back": [], "left": [], "right": []}
    t_side = {"left": lambda y: y + YF, "right": lambda y: D - y}  # world y -> t along the side wall
    tw = {"back": lambda x: x + W / 2 + TH, "left": lambda y: y + YF, "right": lambda y: D - y}  # world coordinate along the wall -> t
    sgn = {"back": 1, "left": 1, "right": -1}  # t grows with the world coordinate u (x on the back wall, y on the sides), or against it

    def opening_rect(kind, wall, u, w):
        """plan rectangle to keep clear for an opening at world coordinate `u`: the frame, the mark and the open door leaf"""
        lo, hi, dep = (w / 2 + 0.2, w / 2 + 0.1, 1.2) if kind == "door" else (w / 2 + 0.2, w / 2 + 0.2, 0.95)
        a, b = sorted((u - sgn[wall] * lo, u + sgn[wall] * hi))
        if wall == "back":
            return ((a + b) / 2, D - dep / 2, (b - a) / 2, dep / 2, 0.0)
        return ((-W / 2 + dep / 2) if wall == "left" else (W / 2 - dep / 2), (a + b) / 2, dep / 2, (b - a) / 2, 0.0)

    inward = {"back": (0, -1), "left": (1, 0), "right": (-1, 0)}
    tdir = {"back": (1, 0), "left": (0, 1), "right": (0, -1)}

    def world_xy(wall, u):
        return (u, D) if wall == "back" else ((-W / 2 if wall == "left" else W / 2), u)

    def opening_mark(kind, wall, u):
        """where the `door` / `window` mark stands: just inside the opening (the door one a step to the side of the open leaf)"""
        ox, oy = world_xy(wall, u)
        ix, iy = inward[wall]
        tx_, ty_ = tdir[wall]
        if kind == "door":
            return ox + ix * 0.75 - 0.3 * tx_, oy + iy * 0.75 - 0.3 * ty_, facing(ix, iy)
        return ox + ix * 0.55, oy + iy * 0.55, facing(-ix, -iy)

    def place_opening(kind, wall, pref, widths):
        """slide the opening along its wall to the nearest stretch that is free, the widest width that fits first"""
        lim = (-W / 2, W / 2) if wall == "back" else (0.0, D)
        for w in widths:
            a0, a1 = lim[0] + w / 2 + 0.2, lim[1] - w / 2 - 0.2
            n = int((a1 - a0) / 0.05) + 1
            for u in sorted((a0 + 0.05 * i for i in range(n)), key=lambda v: abs(v - pref)):
                q = opening_rect(kind, wall, u, w)
                mx, my, _ = opening_mark(kind, wall, u)
                if not any(rects_hit(q, o) for o in occ) and all(math.hypot(mx - fx, my - fy) >= 0.55 for fx, fy in fixed):
                    return u, w
        return pref, widths[-1]  # nowhere free: the audit in tests/test_room_void.py reports it

    # ---- furniture parts
    def grp(name, x, y, rot=0.0):
        return ctx.empty(name, root, (x, y, 0), (0, 0, rad(rot)))

    def chair(g, kind="wood", mat=None):
        m = mat or mdark
        if kind == "office":
            obj("seat", box(0.46, 0.46, 0.08, SEAT - 0.08, bevel=0.03), m, g, (0, 0, 0), smooth=False, outline=0.012)
            obj("back", box(0.44, 0.07, 0.4, SEAT + 0.04, bevel=0.03), m, g, (0, 0.25, 0), (-0.1, 0, 0), smooth=False, outline=0.012)
            obj("post", cyl(0.03, SEAT - 0.1, 10, 0.1), mmetal, g, (0, 0, 0), smooth=False)
            for k in range(2):
                obj("base", box(0.6, 0.06, 0.04, 0.05), mmetal, g, (0, 0, 0), (0, 0, rad(45 + 90 * k)), smooth=False)
        else:
            obj("seat", box(0.44, 0.44, 0.05, SEAT - 0.05, bevel=0.012), m, g, (0, 0, 0), smooth=False, outline=0.012)
            obj("back", box(0.44, 0.04, 0.36, SEAT + 0.05, bevel=0.012), m, g, (0, 0.24, 0), smooth=False, outline=0.012)
            for sx in (-1, 1):
                for sy in (-1, 1):
                    obj("leg", box(0.04, 0.04, SEAT - 0.05), mmetal, g, (sx * 0.19, sy * 0.19, 0), smooth=False)

    def desk(g, w=1.3, d=0.7, y=-0.32, top=0.72, mat=None):
        m = mat or mwood
        obj("top", box(w, d, 0.04, top - 0.04, bevel=0.01), m, g, (0, y - d / 2, 0), smooth=False, outline=0.012)
        for sx in (-1, 1):
            obj("side", box(0.04, d - 0.06, top - 0.04), mdark, g, (sx * (w / 2 - 0.04), y - d / 2, 0), smooth=False, outline=0.01)
        obj("modesty", box(w - 0.08, 0.03, 0.4, top - 0.44), mdark, g, (0, y - d + 0.05, 0), smooth=False)

    def monitor(g, x, y):
        obj("stand", box(0.2, 0.16, 0.02, 0.74), mmetal, g, (x, y, 0), smooth=False)
        obj("neck", box(0.04, 0.04, 0.14, 0.74), mmetal, g, (x, y, 0), smooth=False)
        scr = obj("screen", box(0.54, 0.04, 0.34, 0.86, bevel=0.01), e("#2a303c"), g, (x, y, 0), smooth=False, outline=0.01)
        obj("glow", box(0.48, 0.01, 0.28, 0.89), ctx.ink_flat("#8fc4e8"), g, (x, y + 0.025, 0), smooth=False)
        obj("keys", box(0.4, 0.13, 0.015, 0.74), e("#cfd5de"), g, (x * 0.3, y + 0.42, 0), smooth=False)
        return scr

    walls = {"back": (ctx.empty("wall_back", root, (-W / 2 - TH, D, 0)), W + 2 * TH),
             "left": (ctx.empty("wall_left", root, (-W / 2, -YF, 0), (0, 0, rad(90))), D + YF),
             "right": (ctx.empty("wall_right", root, (W / 2, D, 0), (0, 0, rad(-90))), D + YF)}

    def wall_board(wall, t, w, hh, z0, face, ink):
        g = walls[wall][0]
        obj("frame", box(w + 0.1, 0.04, hh + 0.1, z0 - 0.05), mt, g, (t, -0.02, 0), smooth=False, outline=0.012)
        fc = obj("face", box(w, 0.03, hh, z0), face, g, (t, -0.05, 0), smooth=False)
        obj("tray", box(w * 0.9, 0.1, 0.03, z0 - 0.07), mmetal, g, (t, -0.07, 0), smooth=False)
        for dx, zz, ww in ((-0.3, 0.75, 0.5), (-0.2, 0.55, 0.7), (0.3, 0.3, 0.4), (-0.3, 0.3, 0.2)):
            obj("scrawl", box(min(ww, w * 0.4), 0.01, 0.025, z0 + hh * zz), ink, g, (t + dx * w * 0.5, -0.07, 0), smooth=False)
        return fc

    def plant(x, y):
        g = grp("plant", x, y)
        obj("pot", cyl(0.17, 0.34, 14), e("#b5623f"), g, (0, 0, 0), smooth=False, outline=0.012)
        for k in range(5):
            a = rad(72 * k)
            obj("leaf", ell(0.09, 0.05, 0.3, 10), e(GREENS[k % 3]), g, (0.12 * math.sin(a), 0.12 * math.cos(a), 0.65), (0.45 * math.cos(a), -0.45 * math.sin(a), 0), outline=0.01)
        obj("leaf", ell(0.1, 0.1, 0.28, 10), e(GREENS[0]), g, (0, 0, 0.75), outline=0.01)
        return g

    def counter(cx, ym, L, top, front):
        g = grp("counter", cx, ym)
        obj("body", box(0.6, L, top - 0.05, 0, bevel=0.01), mwood, g, (0, 0, 0), smooth=False, outline=0.015)
        obj("front", box(0.04, L - 0.1, top - 0.2, 0.08), front, g, (-0.3, 0, 0), smooth=False)
        obj("slab", box(0.78, L + 0.08, 0.05, top - 0.05, bevel=0.01), mdark, g, (-0.04, 0, 0), smooth=False, outline=0.015)
        foot(cx, ym, 0, -0.43, 0.35, -L / 2 - 0.04, L / 2 + 0.04)
        parts["counter"] = g
        return g

    marks = {k: None for k in STAND + SIT_SEATS}
    tg = {}  # cam targets: name -> (x, y, z, width, cam x offset)
    fixed = []  # (x, y) of every mark placed so far: loose marks keep 0.6 m from them
    loose = []  # (name, preferred x, y, facing) for the standing marks that settle on free floor
    later = []  # decor that goes in only where there is room: callables run after the openings are placed

    def mark(name, x, y, f, hold=True):
        marks[name] = dict(pos=[round(x, 3), round(y, 3), 0], facing_deg=round(f, 1))
        fixed.append((x, y))
        if hold and name not in SEATED:  # until the openings are placed, a mark keeps its standing room free of them
            reserve(x, y, 0.3, 0.3)

    def want(name, x, y, f):
        loose.append((name, x, y, f))

    # ---- dressings
    if dress == "home":
        sy = D - 0.6
        g = grp("sofa", 0, sy)
        parts["sofa"] = g
        obj("seat", box(2.24, 0.86, 0.2, 0.2, bevel=0.03), ma, g, (0, 0.1, 0), smooth=False, outline=0.015)
        obj("base", box(2.24, 0.86, 0.2, 0.0), e(ctx.shade(acc, -0.4)), g, (0, 0.1, 0), smooth=False)
        obj("back", box(2.24, 0.22, 0.55, 0.4, bevel=0.04), ma, g, (0, 0.44, 0), smooth=False, outline=0.015)
        for sx in (-1, 1):
            obj("arm", box(0.17, 0.86, 0.3, 0.2, bevel=0.04), e(ctx.shade(acc, -0.15)), g, (sx * 1.035, 0.1, 0), smooth=False, outline=0.015)
        for k in (-1, 0, 1):
            obj("cushion", box(0.62, 0.62, 0.07, SEAT - 0.07, bevel=0.025), e(ctx.shade(acc, 0.12)), g, (k * 0.64, -0.02, 0), smooth=False, outline=0.012)
        foot(0, sy, 0, -1.12, 1.12, -0.33, 0.55)
        for k in (1, 2, 3):
            mark(f"sofa_{k}", (k - 2) * 0.64, sy, 0)
        tg["sofa"] = (0, sy - 0.2, 1.0, 3.4, -0.3 * W)
        rg = grp("rug", 0, D - 2.0)
        obj("rug", box(2.8, 1.7, 0.015, 0), e(ctx.shade(acc, -0.25)), rg, (0, 0, 0), smooth=False)
        obj("rug_in", box(2.4, 1.3, 0.02, 0), e("#e8dcc4"), rg, (0, 0, 0), smooth=False)
        tb = grp("table", 0, D - 1.9)
        obj("top", box(0.95, 0.5, 0.05, 0.33, bevel=0.01), mwood, tb, (0, 0, 0), smooth=False, outline=0.012)
        for sx in (-1, 1):
            for sy_ in (-1, 1):
                obj("leg", box(0.05, 0.05, 0.33), mdark, tb, (sx * 0.4, sy_ * 0.2, 0), smooth=False)
        foot(0, D - 1.9, 0, -0.48, 0.48, -0.25, 0.25)
        pw = 1.0
        wg = walls["back"][0]
        pt = tw["back"](0)
        if params["picture"] != "none":
            sky, hill, sun = ("#9fd0f0", "#6fae4f", "#f6cf4a") if params["picture"] == "day" else ("#1f2b4d", "#243f33", "#ece9d8")
            obj("pic_frame", box(pw, 0.04, 0.7, 1.35), mdark, wg, (pt, -0.02, 0), smooth=False, outline=0.012)
            obj("pic_sky", box(pw - 0.12, 0.02, 0.58, 1.41), ctx.ink_flat(sky), wg, (pt, -0.045, 0), smooth=False)
            obj("pic_hill", box(pw - 0.12, 0.02, 0.22, 1.41), ctx.ink_flat(hill), wg, (pt, -0.05, 0), smooth=False)
            obj("pic_sun", ell(0.09, 0.01, 0.09, 12), ctx.ink_flat(sun), wg, (pt + pw * 0.22, -0.055, 1.82))

        def lamp():
            for lx in (1.55, -1.55):
                if spot_free(lx, D - 0.3, 0.25, 0.0) and not any(rects_hit((lx, D - 0.3, 0.2, 0.2, 0.0), q) for q in occ):
                    lg = grp("lamp", lx, D - 0.3)
                    obj("base", cyl(0.16, 0.04, 14), mmetal, lg, (0, 0, 0), smooth=False)
                    obj("pole", cyl(0.02, 1.4, 8, 0.04), mmetal, lg, (0, 0, 0), smooth=False)
                    obj("shade", cyl(0.2, 0.3, 16, 1.4), ctx.ink_flat("#ffe9b0"), lg, (0, 0, 0), outline=0.012)
                    reserve(lx, D - 0.3, 0.2, 0.2)
                    return
        later.append(lamp)
        want("center", -0.38 * W, 0.62 * D, 0)  # beside the sofa group, off the line from `wide`
        want("left", -0.38 * W, 0.3 * D, 25)
        want("right", 0.38 * W, 0.45 * D, -25)

    elif dress == "office":
        yd = 0.62 * D
        for k, sg in ((1, -1), (2, 1)):  # desks angled 35 degrees toward the middle and the camera: three-quarter faces
            hx, rot = sg * 0.25 * W, -sg * 35
            g = grp(f"desk_{k}", hx, yd, rot)
            parts[f"desk_{k}"] = g
            chair(g, "office", ma)
            desk(g, 1.3, 0.7)
            parts[f"screen_{k}"] = monitor(g, -sg * 0.3, -0.85)  # on the side away from the camera line, so the face stays clear
            foot(hx, yd, rot, -0.65, 0.65, -1.02, -0.3)
            foot(hx, yd, rot, -0.3, 0.3, -0.3, 0.3)
            mark(f"desk_{k}.seat", hx, yd, rot)
            want(f"desk_{k}.visit", hx + sg * 0.95, yd + 0.55, -sg * 55)
            tg[f"desk_{k}"] = (hx, yd, 1.0, 3.0, -sg * 0.2 * W)
        bw = min(2.6, max(1.2, W - 3.3))
        parts["board"] = wall_board("back", tw["back"](0), bw, 1.1, 1.0, e("#f4f6f8"), ctx.ink_flat("#3d6fb6"))
        reserve(0, D - 0.05, bw / 2 + 0.1, 0.05)
        mark("board", 0, D - 0.6, 0)
        tg["board"] = (0, D - 0.3, 1.5, bw + 1.2, -0.34 * W)

        def pot():
            for px in (W / 2 - 0.4, -W / 2 + 0.4):
                if spot_free(px, D - 0.4, 0.25, 0.0):
                    plant(px, D - 0.4)
                    reserve(px, D - 0.4, 0.2, 0.2)
                    return
        later.append(pot)
        want("center", 0.3 * W, 0.12 * D, 0)  # beside the desks: the line from `wide` or a desk cam to a sitter stays clear
        want("left", -0.4 * W, 0.4 * D, 25)
        want("right", 0.4 * W, 0.42 * D, -25)

    elif dress == "classroom":
        yb = 0.28 * D  # the board hangs on the left wall in the front half; the students sit behind it and look toward the front
        bl = min(2.4, 0.5 * D)
        parts["board"] = wall_board("left", tw["left"](yb), bl, 1.15, 1.0, e("#2f5d50"), ctx.ink_flat("#f4f0e6"))
        reserve(-W / 2 + 0.05, yb, 0.05, bl / 2 + 0.1)
        y0 = max(0.5 * D, yb + 1.4)
        sp = min(1.1, (D - 0.7 - y0) / 2)
        hx2 = 0.0
        rows = parts["rows"] = ctx.empty("rows", root)
        for r in (1, 2):
            hx = -W / 2 + 1.25 + (r - 1) * 1.1
            hx2 = hx
            for j in (1, 2, 3):
                hy = y0 + (j - 1) * sp
                f = facing(-W / 2 + 0.1 - hx, yb - hy)
                g = ctx.empty(f"row{r}_{j}", rows, (hx, hy, 0), (0, 0, rad(f)))
                chair(g, "wood", ma)
                desk(g, 0.64, 0.5, -0.3, 0.72)
                obj("book", box(0.24, 0.17, 0.02, 0.72), e(GOODS[(r + j) % 6]), g, (0.05, -0.5, 0), (0, 0, rad(10 * j)), smooth=False)
                foot(hx, hy, f, -0.3, 0.3, -0.85, 0.27)
                mark(f"row{r}.seat_{j}", hx, hy, f)
        tg["rows"] = (-W / 2 + 1.9, y0 + sp, 0.95, 3.2, -0.3 * W)  # from the front left: the students look that way
        mark("board", -W / 2 + 0.8, yb, 50)
        tg["board"] = (-W / 2 + 0.3, yb, 1.4, bl + 1.0, 0.2 * W)
        # the teacher's desk goes at the back right, or as far along the back wall as the rows and the room allow
        tx = W / 2 - 1.4
        cand = [tx - 0.1 * i for i in range(0, 30) if tx - 0.1 * i > hx2 + 1.2]
        for tx in cand:
            if not any(rects_hit((tx, D - 0.5 - 0.34, 0.75, 0.55, 0.0), q) for q in occ):
                break
        g = grp("teacher", tx, D - 0.5, 0)
        chair(g, "office", mdark)
        desk(g, 1.4, 0.7, -0.32, 0.74)
        obj("books", box(0.3, 0.22, 0.12, 0.78), e(GOODS[3]), g, (0.3, -0.62, 0), smooth=False, outline=0.01)
        obj("books", box(0.28, 0.2, 0.08, 0.9), e(GOODS[0]), g, (0.3, -0.62, 0), (0, 0, rad(12)), smooth=False, outline=0.01)
        foot(tx, D - 0.5, 0, -0.72, 0.72, -1.05, 0.3)
        mark("teacher.seat", tx, D - 0.5, 0)
        ax0, ax1 = hx2 + 0.75, W / 2 - 0.4  # the aisle right of the rows
        want("left", ax1, 0.6 * D, 25)
        want("center", (ax0 + ax1) / 2, 0.3 * D, 0)
        want("right", ax1, 0.16 * D, -25)

    elif dress in ("shop", "waiting"):
        ccx, ym = W / 2 - 1.7, (0.55 * D if dress == "shop" else min(0.55 * D, D - 2.5))
        L = min(2.2, D * 0.45)
        wg = walls["back"][0]
        if dress == "shop":
            g = counter(ccx, ym, L, 1.02, ma)
            obj("till", box(0.34, 0.3, 0.14, 1.07, bevel=0.02), e("#d9dde4"), g, (0.0, L * 0.25, 0), smooth=False, outline=0.01)
            obj("till_screen", box(0.2, 0.04, 0.14, 1.2), e("#2a303c"), g, (0.0, L * 0.25, 0), (-0.5, 0, 0), smooth=False)
            obj("goods", box(0.3, 0.3, 0.2, 1.07), e(GOODS[1]), g, (0.0, -L * 0.25, 0), smooth=False, outline=0.01)
            sw = min(2.8, W - 3.0)
            sh = ctx.empty("shelves", wg, (tw["back"](0), 0, 0))
            parts["shelves"] = sh
            for sx in (-1, 1):
                obj("upright", box(0.05, 0.34, 1.95), mdark, sh, (sx * sw / 2, -0.17, 0), smooth=False, outline=0.01)
            obj("back", box(sw, 0.02, 1.95), e(ctx.shade(WOOD, -0.25)), sh, (0, -0.01, 0), smooth=False)
            for zz in (0.1, 0.55, 0.95, 1.35, 1.75):
                obj("shelf", box(sw, 0.34, 0.035, zz), mdark, sh, (0, -0.17, 0), smooth=False, outline=0.01)
            for zz in (0.135, 0.585, 0.985, 1.385):
                x = -sw / 2 + 0.12
                while x < sw / 2 - 0.2:
                    iw, ih = ctx.rng.choice((0.12, 0.16, 0.22)), ctx.rng.choice((0.14, 0.2, 0.26))
                    obj("item", box(iw, 0.18, ih, zz, bevel=0.01), e(ctx.rng.choice(GOODS)), sh, (x + iw / 2, -0.17, 0), smooth=False, outline=0.008)
                    x += iw + ctx.rng.choice((0.03, 0.06))
            reserve(0, D - 0.17, sw / 2 + 0.05, 0.17)
            bw = min(1.8, sw - 0.1)
            zb = max(2.05, min(H - 0.65, 2.15))
            obj("sign_board", box(bw, 0.05, 0.42, zb), mdark, sh, (0, -0.03, 0), smooth=False, outline=0.012)
            ctx.text("sign", params["label"] or "OPEN", 0.3, ctx.ink_flat("#f6e7c6"), sh, (0, -0.07, zb + 0.21), maxw=bw - 0.2, extrude=0.02)
            tg["shelves"] = (0, D - 0.3, 1.0, sw + 1.2, -0.3 * W)
            want("center", ccx + SHOP_CENTER[0], SHOP_CENTER[1] * D, 0)  # back left, in front of the shelves, away from the queue that leaves the counter toward the front left
            want("left", SHOP_LEFT[0] * W, SHOP_LEFT[1] * D, 20)
            want("right", W / 2 - 0.7, 0.12 * D, -20)
        else:
            g = counter(ccx, ym, L, 0.98, e("#d9dde4"))
            obj("monitor_stand", box(0.16, 0.14, 0.02, 1.0), mmetal, g, (0.05, L * 0.2, 0), smooth=False)
            parts["screen_1"] = obj("monitor", box(0.04, 0.5, 0.32, 1.12), e("#2a303c"), g, (0.1, L * 0.2, 0), smooth=False, outline=0.01)
            obj("bell", cyl(0.06, 0.04, 12, 1.0), e("#e0b94a"), g, (-0.1, -L * 0.3, 0), smooth=False)
            sc = 0.0
            sr = ctx.prop("seat_row", root, (sc, D - 0.62, 0), 0, dict(seats=4, style="airport", color=acc))
            parts["seats"] = sr["root"]
            foot(sc, D - 0.62, 0, -1.2, 1.2, -0.45, 0.4)
            for k in range(1, 5):
                mark(f"seat_{k}", sc + sr["marks"][f"seat_{k}"]["pos"][0], D - 0.62, 0)
            tg["seats"] = (sc, D - 0.6, 0.8, 3.2, -0.25 * W)
            st = tw["back"](sc)
            zc = H - 0.75
            obj("clock", cyl(0.27, 0.05, 24, 0), mt, wg, (st - 0.85, -0.04, zc), (rad(90), 0, 0), outline=0.012)
            obj("clock_face", cyl(0.23, 0.02, 24, 0), ctx.ink_flat("#fbf3e4"), wg, (st - 0.85, -0.07, zc), (rad(90), 0, 0))
            obj("hand_h", box(0.025, 0.01, 0.13, 0), ctx.ink_flat("#20242e"), wg, (st - 0.85, -0.085, zc), smooth=False)
            obj("hand_m", box(0.02, 0.01, 0.19, 0), ctx.ink_flat("#20242e"), wg, (st - 0.85, -0.085, zc), (0, rad(-90), 0), smooth=False)
            dw = 0.9
            parts["display"] = obj("display", box(dw, 0.06, 0.5, zc - 0.25), e("#20242e"), wg, (st + 0.6, -0.03, 0), smooth=False, outline=0.012)
            ctx.text("number", params["label"] or "12", 0.36, ctx.ink_flat("#ffb43a"), wg, (st + 0.6, -0.08, zc), maxw=dw - 0.12, extrude=0.02)
            reserve(sc, D - 0.05, 1.2, 0.05)  # the clock and the display hang over the seats
            tg["display"] = (sc, D - 0.3, H - 0.9, 3.2, -0.3 * W)
            want("center", WAIT_CENTER[0] * W, WAIT_CENTER[1] * D, 0)  # beside the seats, clear of the queue
            want("left", WAIT_LEFT[0] * W, WAIT_LEFT[1] * D, 20)
            want("right", W / 2 - 0.7, 0.12 * D, -20)
        tg["counter"] = (ccx - 0.2, ym, 1.1, 3.0, 0.5)
        mark("counter.staff", ccx + 0.85, ym, -65)  # the two face each other across the counter, turned a little toward the camera
        mark("counter.customer", ccx - 0.9, ym, 65)
        qx, qy = QUEUE
        sc_ = min(1.0, (ccx - 0.9 + W / 2 - 0.4) / (-4 * qx)) if qx < 0 else 1.0  # a narrow room squeezes the step
        for k in range(1, 5):  # a line leaving the counter (searched so the heads stay apart from `wide` and `counter`)
            want(f"queue_{k}", ccx - 0.9 + qx * sc_ * k, ym + qy * sc_ * k, 60)

    else:  # empty
        yc = 0.4 * D
        want("center", 0, yc, 0)
        want("left", -0.3 * W, yc, 25)
        want("right", 0.3 * W, yc, -25)

    # ---- window and door: slid along their walls to a free stretch (the door first: it needs the most room)
    opened = {}
    for kind, wall, pref, opts in (("door", door, W / 2 - 1.0 if door == "back" else 0.8 * D, DOOR_OPTS),
                                   ("window", win, -W / 2 + 1.3 if win == "back" else 0.42 * D, WIN_OPTS)):
        if wall == "none":
            continue
        u, w = place_opening(kind, wall, pref, opts)
        reserve(*opening_rect(kind, wall, u, w))
        t = tw[wall](u) if wall != "back" else u + W / 2 + TH
        ops[wall].append(dict(kind=kind, t=t, w=w, z0=0.95 if kind == "window" else 0.0, z1=2.1))
        opened[kind] = (wall, u, w)

    # ---- floor, ceiling, walls (with the openings cut in)
    LF = D + YF
    obj("floor", box(W, LF, 0.1, -0.1), mf, root, (0, (D - YF) / 2, 0), smooth=False)
    mb = e(ctx.shade(params["floor_color"], -0.1))
    n = max(2, int(W / 0.6) // 2 * 2)
    for i in range(1, n, 2):
        obj("board", box(W / n, LF, 0.008, 0), mb, root, (-W / 2 + (i + 0.5) * W / n, (D - YF) / 2, 0), smooth=False)
    ceil = obj("ceiling", box(W + 2 * TH, LF + TH, 0.1, H), e(ctx.shade(params["wall_color"], 0.25)), root, (0, (D - YF + TH) / 2, 0), smooth=False)
    ceil.visible_shadow = False  # the sun reaches the room through it

    def seg(g, name, a, b, z0, z1, mat, y, th):
        if b - a > 1e-3 and z1 - z0 > 1e-3:
            obj(name, box(b - a, th, z1 - z0, z0), mat, g, ((a + b) / 2, y, 0), smooth=False)

    leafm = e(DOORC)
    for name, (g, L) in walls.items():
        cuts = sorted(ops[name], key=lambda o: o["t"])
        solids, x = [], 0.0
        for o in cuts:
            solids.append((x, o["t"] - o["w"] / 2))
            x = o["t"] + o["w"] / 2
        solids.append((x, L))
        for a, b in solids:
            seg(g, "wall", a, b, 0, H, mw, TH / 2, TH)
            seg(g, "skirt", a, b, 0, 0.12, mt, -0.02, 0.04)
        seg(g, "crown", 0, L, H - 0.07, H, mt, -0.03, 0.06)
        for o in cuts:
            t, w, z0, z1 = o["t"], o["w"], o["z0"], o["z1"]
            a, b = t - w / 2, t + w / 2
            seg(g, "wall", a, b, 0, z0, mw, TH / 2, TH)
            seg(g, "wall", a, b, z1, H, mw, TH / 2, TH)
            dd = TH + 0.06
            # the view out: a pale card behind the opening (sets get no time of day, so it is a fixed daylight colour)
            obj("outside", box(w + 6.0, 0.02, H + 2.0, -1.0), ctx.ink_flat("#d3e8f5"), g, (t, TH + 0.5, 0), smooth=False)  # big enough to fill any view through the opening
            if o["kind"] == "window":  # the frame pieces hang under one empty so effects can address the window
                fg = parts["window_1"] = ctx.empty("window_1", g, (t, 0, 0))
                fx = t
            else:
                fg, fx = g, 0.0
            for xx in (a - 0.035, b + 0.035):
                obj("jamb", box(0.07, dd, z1 - z0 + 0.07, z0), mt, fg, (xx - fx, TH / 2 - 0.03, 0), smooth=False)
            obj("header", box(w + 0.14, dd, 0.07, z1), mt, fg, (t - fx, TH / 2 - 0.03, 0), smooth=False)
            if o["kind"] == "window":
                obj("sill", box(w + 0.2, dd + 0.06, 0.05, z0 - 0.05), mt, fg, (0, TH / 2 - 0.06, 0), smooth=False)
                obj("mullion", box(0.04, 0.04, z1 - z0, z0), mt, fg, (0, TH / 2, 0), smooth=False)
                obj("transom", box(w, 0.04, 0.04, (z0 + z1) / 2), mt, fg, (0, TH / 2, 0), smooth=False)
            elif params["door_open"]:
                piv = ctx.empty("door_pivot", g, (b, 0, 0), (0, 0, rad(70)))
                parts["door"] = obj("door", box(w - 0.04, 0.05, z1 - 0.02, 0.0), leafm, piv, (-w / 2, 0, 0), smooth=False, outline=0.012)
                obj("knob", box(0.06, 0.09, 0.06, 1.0), mt, piv, (-w + 0.12, 0, 0), smooth=False)
            else:
                parts["door"] = obj("door", box(w - 0.02, 0.05, z1 - 0.02, 0.0), leafm, g, (t, TH / 2, 0), smooth=False, outline=0.012)
                obj("knob", box(0.06, 0.09, 0.06, 1.0), mt, g, (t + w / 2 - 0.12, TH / 2 - 0.03, 0), smooth=False)

    # ---- loose decor, then the standing marks: each on the free floor spot nearest its preferred place
    for fn in later:
        fn()
    opening_marks = [(kind, *opening_mark(kind, opened[kind][0], opened[kind][1])) for kind in ("door", "window") if kind in opened]
    for nm, x, y, f in opening_marks:
        mark(nm, x, y, f, hold=False)

    # wide: the camera stands where the back wall is as wide as the portrait frame; a deep room pulls the lens longer instead
    lens_w = 16
    yw = min(-0.6, D - W * lens_w / 20.25)
    lens_w = max(lens_w, min(46, round(20.25 * (D - yw) / W)))
    px0 = (0.2 if dress == "classroom" else 0.15) * W  # off the axis so a figure on `center` does not hide the middle seat; the classroom board is on the left wall: look at it from the right

    # the lines of sight from the furniture cams and from `wide` to their groups stay free of loose marks
    sights = [((x + off, -0.8), (x, y)) for x, y, z, wd, off in tg.values()]
    sat = [marks[n]["pos"] for n in SEATED if marks.get(n)]
    if sat:
        sights.append(((px0, yw), (sum(p[0] for p in sat) / len(sat), sum(p[1] for p in sat) / len(sat))))

    def off_sight(x, y):
        for (ax, ay), (bx, by) in sights:
            t = ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2)
            if 0 < t < 1 and math.hypot(ax + t * (bx - ax) - x, ay + t * (by - ay) - y) < 0.55:
                return False
        return True

    def settle(px, py, sight=True):
        """the free spot nearest (px, py): clear of furniture and walls, 0.6 m from every mark so far"""
        def ok(x, y):
            return spot_free(x, y) and (off_sight(x, y) or not sight) and all(math.hypot(x - fx, y - fy) >= 0.6 for fx, fy in fixed)
        if ok(px, py):
            return px, py
        for dx, dy in NEAR:
            if ok(px + dx, py + dy):
                return px + dx, py + dy
        return px, py

    for nm, px, py, f in sorted(loose, key=lambda m: not m[0].startswith("queue")):  # the queue first: it keeps its line unless a window or door is in the way
        x, y = settle(px, py, not nm.startswith("queue"))  # the queue is meant to be in front of the counter cam
        mark(nm, x, y, f, hold=False)
    for nm in ("desk_1.visit", "desk_2.visit"):
        if marks.get(nm):
            k = nm[5]
            sx, sy = marks[f"desk_{k}.seat"]["pos"][:2]
            marks[nm]["facing_deg"] = facing(sx - marks[nm]["pos"][0], sy - marks[nm]["pos"][1])
    for k, v in marks.items():
        if v is None:
            marks[k] = dict(marks["center"])  # not part of this dressing / setting: hidden by asset.json "when"

    # ---- cams: at eye height inside the room, on the open side of y = 0, looking level or a little down
    def cam(px, py, pz, lx, ly, lz, width, lens=None):
        d = math.hypot(lx - px, ly - py)
        ln = lens or max(16, min(90, round(TAN_H * 2 * d / width)))
        px = max(-W / 2 + 0.3, min(W / 2 - 0.3, px))
        return dict(pos=[round(px, 2), round(max(-YF + 1, min(py, -0.5)), 2), round(pz, 2)], look=[round(lx, 2), round(ly, 2), round(lz, 2)], lens=ln)

    # pitch down so the crown line lands at 0.6 of the half frame height (the top fifth) and the floor group sits near the middle
    dB = D - yw
    pitch = math.atan(0.6 * 18 / lens_w) - math.atan((H - EYE) / dB)
    cams = dict(wide=cam(px0, yw, EYE, -px0 * 0.5, D, EYE - dB * math.tan(pitch), W, lens_w))
    cams["establish"] = cams["wide"]
    for name, sg in (("left", -1), ("right", 1)):
        cams[name] = cam(sg * (W / 2 - 0.5), -0.8, EYE, -sg * 0.1 * W, D, EYE - 0.15, 1, 22)
    cams["high"] = cam(0, yw, min(H - 0.3, 2.5), 0, D * 0.55, 0.7, 1, lens_w)
    pull = {"back": (0, -1), "left": (0.55, -0.83), "right": (-0.55, -0.83)}
    for kind, z in (("door", 1.05), ("window", 1.35)):
        if kind in opened:
            wall, u, w = opened[kind]
            ox, oy = world_xy(wall, u)
            vx, vy = pull[wall]
            R = max(5.5, (oy + 0.8) / -vy if vy else 5.5)
            cams[kind] = cam(ox + vx * R, oy + vy * R, EYE, ox, oy, z, 3.2)
        else:
            cams[kind] = dict(cams["wide"])
    for name in ("sofa", "desk_1", "desk_2", "board", "rows", "shelves", "counter", "seats", "display"):
        if name in tg:
            x, y, z, wd, off = tg[name]
            cams[name] = cam(x + off, -0.8, EYE, x, y, z, wd)
        else:
            cams[name] = dict(cams["wide"])
    return dict(marks=marks, cams=cams, parts=parts)
