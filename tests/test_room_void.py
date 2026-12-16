"""Library sets `room` and `void`: params, marks and cams for every dressing, a stub-ctx build (no Blender), an episode
that validates and plans."""
import copy
import itertools
import importlib.util
import math
import random
import tempfile
import unittest
from types import SimpleNamespace

from helpers import cli, episode, synth_timeline, write_episode, REPO
from stickman_shorts import caps, config, library, plan

INDEX, _ = library.scan([REPO / "library"])
DRESSINGS = INDEX["room"]["meta"]["params"]["dressing"]["values"]
EPISODE_SETS = dict(lounge=dict(use="room", params=dict(dressing="office", window="left", door="back", door_open=True)), arena=dict(use="void"))


class Node:
    """one recorded ctx.obj / ctx.empty call: name, geometry (None for an empty), parent, local loc and euler rot"""
    def __init__(self, name, geom, parent, loc, rot):
        self.name, self.geom, self.parent, self.loc, self.rot, self.mat = name, geom, parent, tuple(loc), tuple(rot), None


class Rec:
    """a ctx that builds nothing but records geometry: builders return a descriptor, obj/empty return Nodes, anything else a placeholder"""
    def __init__(self):
        self.nodes = []
        self.rng = random.Random(1)
        self.P = {}
        self.shade = lambda h, k: h
        self.box = lambda w, d, h, z0=0.0, bevel=0.0: ("box", w, d, h, z0)
        self.cylinder = lambda r, h, seg=24, z0=0.0: ("cyl", r, h, z0)
        self.ellipsoid = lambda sx, sy, sz, seg=24: ("ell", sx, sy, sz)

    def obj(self, name, geom, mat, parent=None, loc=(0, 0, 0), rot=(0, 0, 0), **kw):
        n = Node(name, geom, parent, loc, rot)
        n.mat = mat
        self.nodes.append(n)
        return n

    def empty(self, name, parent=None, loc=(0, 0, 0), rot=(0, 0, 0)):
        return self.obj(name, None, None, parent, loc, rot)

    def text(self, name, body, size, mat, parent=None, loc=(0, 0, 0), **kw):
        return self.obj(name, None, None, parent, loc, (math.pi / 2, 0, 0))

    def prop(self, aid, parent=None, loc=(0, 0, 0), rot_deg=0, params=None):
        root = self.empty(aid, parent, loc, (0, 0, math.radians(rot_deg)))
        meta = INDEX[aid]["meta"]
        res = load_build(aid).build(self, root, library.resolve_params(meta, params or {})[0])
        return dict(res, root=root)

    def __getattr__(self, name):  # env, toon, ink_flat, hexc, kf, warn, ...
        return lambda *a, **k: SimpleNamespace(name=name)


def load_build(aid):
    spec = importlib.util.spec_from_file_location("b_" + aid, INDEX[aid]["file"])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SIZES = (dict(), dict(width=5, depth=4.5, height=2.5, window="back", door="back"),
         dict(width=10, depth=9, height=4, window="right", door="left", door_open=True),
         dict(width=5, depth=9, height=4, window="left", door="right"), dict(width=10, depth=4.5, height=2.5))
YF = 14.0  # the room runs on this far in front of y = 0 (library/sets/room/build.py)


def open_rays(c, W, D, H, aspect):
    """frame rays of cam `c` (aspect = width / height) that leave the room box through its open front end"""
    px, py, pz = c["pos"]
    f = [a - b for a, b in zip(c["look"], c["pos"])]
    n = math.sqrt(sum(v * v for v in f))
    f = [v / n for v in f]
    r = [f[1], -f[0], 0.0]  # f x z
    rn = math.hypot(r[0], r[1])
    r = [v / rn for v in r]
    u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]]
    half = 18.0 / c["lens"]  # sensor 36 mm on the longer side
    th, tv = (half * aspect, half) if aspect < 1 else (half, half / aspect)
    bad = []
    for i in range(-4, 5):
        for j in range(-4, 5):
            d = [f[k] + i / 4 * th * r[k] + j / 4 * tv * u[k] for k in range(3)]
            hits = []
            for axis, lo, hi in ((0, -W / 2, W / 2), (1, -YF, D), (2, 0.0, H)):
                for plane in (lo, hi):
                    if d[axis]:
                        t = (plane - c["pos"][axis]) / d[axis]
                        if t > 0:
                            hits.append((t, axis, plane))
            if min(hits)[1:] == (1, -YF):
                bad.append((i / 4, j / 4))
    return bad


def project(c, pt, aspect=9 / 16):
    """(x, y) of world point `pt` in normalised frame units where 1 = half the frame height, seen by cam `c`; None behind it"""
    f = [a - b for a, b in zip(c["look"], c["pos"])]
    n = math.sqrt(sum(v * v for v in f))
    f = [v / n for v in f]
    r = [f[1], -f[0], 0.0]
    rn = math.hypot(r[0], r[1])
    r = [v / rn for v in r]
    u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]]
    v = [a - b for a, b in zip(pt, c["pos"])]
    z = sum(a * b for a, b in zip(v, f))
    if z <= 0.05:
        return None
    t = 18.0 / c["lens"]  # tan of the half angle of the longer side
    tv = t if aspect < 1 else t * aspect
    return sum(a * b for a, b in zip(v, r)) / z / (t * aspect if aspect < 1 else t) * aspect, sum(a * b for a, b in zip(v, u)) / z / tv


def run_build(aid, given, ctx=None):
    meta = INDEX[aid]["meta"]
    params, errs = library.resolve_params(meta, given)
    assert not errs, errs
    ctx = ctx or Rec()
    root = ctx.empty("root")
    res = load_build(aid).build(ctx, root, params)
    ctx.root = root
    return res, meta


# ---- geometry audit: characters on every listed mark against the recorded furniture, walls and frames
SITTING = ("sofa_1", "sofa_2", "sofa_3", "desk_1.seat", "desk_2.seat", "row1.seat_1", "row1.seat_2", "row1.seat_3", "row2.seat_1",
           "row2.seat_2", "row2.seat_3", "teacher.seat", "seat_1", "seat_2", "seat_3", "seat_4")
HEAD_R = 0.212  # blender/engine.py HEAD_R
SEAT_HIP = 0.535  # blender/engine.py SIT_HIP: the seated hip; the seat top is 0.46
FLOOR_LEVEL = 0.03  # things lower than this (rug, board stripes, the floor slab) are not obstacles


def _mat(rot):
    """3 x 3 of an XYZ euler"""
    (cx, cy, cz), (sx, sy, sz) = [[math.cos(a) for a in rot], [math.sin(a) for a in rot]]
    return [[cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx], [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx], [-sy, cy * sx, cy * cx]]


def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def world(node):
    """(rotation, location) of a node in the set's frame"""
    if node.parent is None:
        return _mat(node.rot), list(node.loc)
    pr, pl = world(node.parent)
    return _mul(pr, _mat(node.rot)), [pl[i] + sum(pr[i][k] * node.loc[k] for k in range(3)) for i in range(3)]


def obstacles(nodes):
    """solid shapes of a build as ('box', cx, cy, yaw, hw, hd, z0, z1) or ('cyl', cx, cy, r, z0, z1); a tilted part counts as its world bounding box"""
    out = []
    for n in nodes:
        if not n.geom or n.name in ("outside",):
            continue
        R, L = world(n)
        g = n.geom
        tilt = max(abs(R[2][0]), abs(R[2][1]))
        if g[0] == "box":
            _, w, d, h, z0 = g
            if tilt < 0.2 and abs(R[2][2]) > 0.97:
                z = (L[2] + z0, L[2] + z0 + h)
                cx = L[0] + R[0][2] * 0
                out.append(("box", L[0], L[1], math.atan2(R[1][0], R[0][0]), w / 2, d / 2, z[0], z[1]))
                continue
            pts = [(sx * w / 2, sy * d / 2, z0 + zz) for sx in (-1, 1) for sy in (-1, 1) for zz in (0, h)]
        elif g[0] == "cyl":
            _, r, h, z0 = g
            if tilt < 0.2 and abs(R[2][2]) > 0.97:
                out.append(("cyl", L[0], L[1], r, L[2] + z0, L[2] + z0 + h))
                continue
            pts = [(sx * r, sy * r, z0 + zz) for sx in (-1, 1) for sy in (-1, 1) for zz in (0, h)]
        else:
            _, a, b, c = g
            pts = [(sx * a, sy * b, sz * c) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
        w3 = [[L[i] + sum(R[i][k] * p[k] for k in range(3)) for i in range(3)] for p in pts]
        xs, ys, zs = zip(*w3)
        out.append(("box", (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, 0.0, (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2, min(zs), max(zs)))
    return [o for o in out if o[-1] > FLOOR_LEVEL]


def hits(ob, x, y, r, z0, z1):
    """does the vertical cylinder (x, y, r, z0..z1) touch obstacle `ob`; returns the horizontal overlap depth or 0"""
    if ob[-1] <= z0 or ob[-2] >= z1:
        return 0.0
    if ob[0] == "cyl":
        return max(0.0, ob[3] + r - math.hypot(x - ob[1], y - ob[2]))
    _, cx, cy, yaw, hw, hd = ob[:6]
    dx, dy = x - cx, y - cy
    lx, ly = dx * math.cos(yaw) + dy * math.sin(yaw), -dx * math.sin(yaw) + dy * math.cos(yaw)
    gap = math.hypot(max(abs(lx) - hw, 0.0), max(abs(ly) - hd, 0.0))
    return max(0.0, r - gap)


def body(name, mark):
    """vertical cylinders (x, y, r, z0, z1) of a character on a mark: standing = 0.3 m radius, 1.8 m tall; seated = torso, thigh, shin"""
    x, y, _ = mark["pos"]
    if name not in SITTING:
        return [(x, y, 0.3, FLOOR_LEVEL + 0.01, 1.8)]
    f = math.radians(mark["facing_deg"])
    fx, fy = math.sin(f), -math.cos(f)
    return [(x, y, 0.17, SEAT_HIP, 1.45), (x + fx * 0.2, y + fy * 0.2, 0.08, SEAT_HIP - 0.05, SEAT_HIP + 0.05),
            (x + fx * 0.43, y + fy * 0.43, 0.08, SEAT_HIP - 0.05, SEAT_HIP + 0.05), (x + fx * 0.43, y + fy * 0.43, 0.08, 0.05, SEAT_HIP - 0.05)]


def fits(dressing, extra):
    """is this size one the dressing allows (asset.json `needs`)"""
    return not library.resolve_params(INDEX["room"]["meta"], dict(extra, dressing=dressing))[1]


def audit(prm):
    """(marks checked, problems [(mark, what, depth)], closest pair (distance, a, b)) for a room with params `prm`"""
    ctx = Rec()
    res, meta = run_build("room", prm, ctx)
    shown = library.listed(dict(meta=meta), "marks", prm)
    obs = obstacles(ctx.nodes)
    bad = []
    for n in shown:
        for (x, y, r, z0, z1) in body(n, res["marks"][n]):
            for ob in obs:
                d = hits(ob, x, y, r, z0, z1)
                if d > 0.005:
                    bad.append((n, ob[0] + "@%.2f,%.2f" % (ob[1], ob[2]), round(d, 3)))
    pairs = [(math.dist(res["marks"][a]["pos"][:2], res["marks"][b]["pos"][:2]), a, b) for i, a in enumerate(shown) for b in list(shown)[i + 1:]]
    return len(shown), bad, min(pairs)


AUDIT_WIDTHS, AUDIT_DEPTHS = (5, 6, 8, 10), (4.5, 6, 9)
WALLS = ("none", "left", "back", "right")


def audit_variants():
    """every dressing x width x depth x door/window wall (door open as well when there is a door)"""
    for d in DRESSINGS:
        for w in AUDIT_WIDTHS:
            for dp in AUDIT_DEPTHS:
                for dr in WALLS:
                    for wn in WALLS:
                        for op in ((False, True) if dr != "none" else (False,)):
                            yield dict(dressing=d, width=w, depth=dp, door=dr, window=wn, door_open=op)


class Sets(unittest.TestCase):
    def test_listed(self):
        self.assertEqual(cli("library", "check").returncode, 0)
        out = cli("library", "list", "--kind", "set").stdout
        self.assertIn("room", out)
        self.assertIn("void", out)

    def test_room_every_dressing(self):
        for d in DRESSINGS:
            for extra in SIZES:
                if not fits(d, extra):
                    continue
                res, meta = run_build("room", dict(extra, dressing=d))
                self.assertEqual(set(res["marks"]), set(meta["marks"]), d)
                self.assertEqual(set(res["cams"]), set(meta["cams"]), d)
                W, D = extra.get("width", 6.0), extra.get("depth", 5.0)
                for n, m in res["marks"].items():
                    x, y, _ = m["pos"]
                    self.assertTrue(abs(x) < W / 2 and 0 < y < D, (d, n, m, extra))
                for n, c in res["cams"].items():
                    self.assertLess(c["pos"][1], 0, (d, n))  # on the open side of y = 0
                    self.assertTrue(16 <= c["lens"] <= 90, (d, n, c))
                    self.assertTrue(all(math.isfinite(v) for v in c["pos"] + c["look"]))

    def test_room_cams_see_only_the_room(self):
        """geometric proof: the room is a closed box (floor, ceiling, back and side walls) that runs on to y = -YF behind the cams.
        From every cam, in 9:16 and 16:9, a grid of rays through the frame must leave the box through a wall, the floor or the
        ceiling, never through the open end, and every cam must stand inside the box."""
        for d in DRESSINGS:
            for extra in SIZES:
                if not fits(d, extra):
                    continue
                res, meta = run_build("room", dict(extra, dressing=d))
                W, D, H = (extra.get("width", 6.0), extra.get("depth", 5.0), extra.get("height", 2.8))
                for n, c in res["cams"].items():
                    px, py, pz = c["pos"]
                    self.assertTrue(abs(px) < W / 2 and -YF < py < D and 0 < pz < H - 0.05, (d, n, c, extra))
                    for aspect in (9 / 16, 16 / 9):
                        bad = open_rays(c, W, D, H, aspect)
                        self.assertEqual(bad, [], (d, n, extra, aspect, bad[:3]))

    def test_standing_marks_do_not_block_furniture_cams(self):
        """no standing mark within 0.4 m of the line from a furniture cam to its group, between the two"""
        for d in DRESSINGS:
            for extra in SIZES:
                if not fits(d, extra):
                    continue
                res, meta = run_build("room", dict(extra, dressing=d))
                shown = library.listed(dict(meta=meta), "marks", dict(extra, dressing=d))
                stand = [n for n in ("center", "left", "right") if n in shown]
                for cn in library.listed(dict(meta=meta), "cams", dict(extra, dressing=d)):
                    if cn not in ("sofa", "desk_1", "desk_2", "board", "rows", "shelves", "counter", "seats", "display"):
                        continue
                    c = res["cams"][cn]
                    ax, ay = c["pos"][:2]
                    bx, by = c["look"][:2]
                    L2 = (bx - ax) ** 2 + (by - ay) ** 2
                    for n in stand:
                        mx, my = res["marks"][n]["pos"][:2]
                        t = ((mx - ax) * (bx - ax) + (my - ay) * (by - ay)) / L2
                        dist = math.hypot(ax + t * (bx - ax) - mx, ay + t * (by - ay) - my)
                        self.assertFalse(0 < t < 1 and dist < 0.4, (d, cn, n, round(dist, 2), extra))

    def test_every_listed_mark_stands_clear_of_furniture_walls_and_frames(self):
        """for every dressing x width {5, 6, 8, 10} x depth {4.5, 6, 9} x door wall x window wall (door open too): a character on each
        listed mark (standing: 0.3 m radius, 1.8 m tall; seated: torso, thigh and shin over the seat) touches no furniture, wall, door
        leaf or frame, and no two listed marks are closer than 0.5 m in plan. Sizes a dressing does not allow (`needs`) are skipped."""
        done = 0
        for prm in audit_variants():
            if library.resolve_params(INDEX["room"]["meta"], prm)[1]:
                continue
            count, bad, closest = audit(prm)
            self.assertEqual(bad, [], prm)
            self.assertGreaterEqual(closest[0], 0.5, (prm, closest))
            done += 1
        self.assertGreater(done, 1500)

    def test_odd_sizes_stand_clear_too(self):
        for d in DRESSINGS:
            for w, dp in ((5.25, 4.75), (5.5, 5.5), (7, 7.5), (9, 4.5), (5, 8.5)):
                for dr, wn in itertools.product(WALLS, WALLS):
                    prm = dict(dressing=d, width=w, depth=dp, door=dr, window=wn)
                    if library.resolve_params(INDEX["room"]["meta"], prm)[1]:
                        continue
                    count, bad, closest = audit(prm)
                    self.assertEqual(bad, [], prm)
                    self.assertGreaterEqual(closest[0], 0.5, (prm, closest))

    def test_marks_that_do_not_exist_are_parked_on_center(self):
        """a mark that `when` hides is a copy of `center`; one that it lists is not (the build and asset.json agree)"""
        for prm in itertools.islice(audit_variants(), 0, None, 7):
            if library.resolve_params(INDEX["room"]["meta"], prm)[1]:
                continue
            res, meta = run_build("room", prm)
            shown = library.listed(dict(meta=meta), "marks", prm)
            for n, m in res["marks"].items():
                if n != "center":
                    self.assertEqual(n in shown, m["pos"] != res["marks"]["center"]["pos"], (n, prm))

    def test_heads_do_not_overlap_from_the_cams_that_show_them(self):
        """9:16, real head radius: from `wide` and the furniture cams no listed mark's head overlaps another's (a graze of 0.01 of the
        half frame height is allowed; two seated marks, and the `door` and `window` marks in their openings, are not compared). Exempt, by construction: `shelves`, `seats` and `display` look at the back wall from the front
        left, straight over the counter and the queue (they stand between those cams and the wall), so they do not show
        `counter.customer` and `queue_k`; those pairs are not checked for these three cams. Also no standing mark sits between `wide`
        and the seated group."""
        wall_cams = ("shelves", "seats", "display")
        for d in DRESSINGS:
            for extra in SIZES + (dict(width=7, depth=9), dict(width=5.5, depth=4.5)):
                prm = dict(extra, dressing=d)
                if library.resolve_params(INDEX["room"]["meta"], prm)[1]:
                    continue  # below the dressing's minimum size
                res, meta = run_build("room", prm)
                shown = library.listed(dict(meta=meta), "marks", prm)
                cams = library.listed(dict(meta=meta), "cams", prm)
                heads = {n: (*res["marks"][n]["pos"][:2], 1.15 if n in SITTING else 1.62) for n in shown}
                for cn in ("wide", "counter") + wall_cams:
                    if cn not in cams:
                        continue
                    c = res["cams"][cn]
                    k = 18.0 / c["lens"]
                    pr = {}
                    for n, h in heads.items():
                        q = project(c, h)
                        if q and abs(q[0]) <= 9 / 16 and abs(q[1]) <= 1.0:
                            pr[n] = (q, math.dist(c["pos"], h))
                    for a, b in itertools.combinations(pr, 2):
                        if cn in wall_cams and any(n.startswith("queue") or n == "counter.customer" for n in (a, b)):
                            continue
                        if a in SITTING and b in SITTING or "door" in (a, b) or "window" in (a, b):
                            continue  # people on one bench or in one grid of desks stack by design; the door and window marks stand in the openings, behind whoever is in front
                        gap = math.dist(pr[a][0], pr[b][0]) - (HEAD_R / pr[a][1] + HEAD_R / pr[b][1]) / k
                        self.assertGreater(gap, -0.01, (d, cn, a, b, prm))
                sit = [h for n, h in heads.items() if n in SITTING]
                if sit:
                    gx, gy = sum(h[0] for h in sit) / len(sit), sum(h[1] for h in sit) / len(sit)
                    ax, ay = res["cams"]["wide"]["pos"][:2]
                    L2 = (gx - ax) ** 2 + (gy - ay) ** 2
                    for n in ("center", "left", "right"):
                        mx, my = res["marks"][n]["pos"][:2]
                        t = ((mx - ax) * (gx - ax) + (my - ay) * (gy - ay)) / L2
                        dist = math.hypot(ax + t * (gx - ax) - mx, ay + t * (gy - ay) - my)
                        self.assertFalse(0 < t < 1 and dist < 0.5, (d, "wide", n, round(dist, 2), prm))

    def test_wide_cam_frames_the_room_from_the_top_fifth(self):
        """9:16 `wide`: the crown line (back wall top) is in the top fifth of the frame"""
        for d in DRESSINGS:
            for extra in SIZES:
                if not fits(d, extra):
                    continue
                res, _ = run_build("room", dict(extra, dressing=d))
                W, D, H = (extra.get(k, dv) for k, dv in (("width", 6), ("depth", 5), ("height", 2.8)))
                top = project(res["cams"]["wide"], (0, D, H))[1]
                self.assertTrue(0.5 < top < 0.8, (d, extra, round(top, 2)))

    def test_when_hides_marks_and_cams_that_do_not_exist(self):
        meta = INDEX["room"]
        home = library.listed(meta, "marks", dict(dressing="home"))
        self.assertIn("sofa_1", home)
        self.assertNotIn("sofa_1", library.listed(meta, "marks", dict(dressing="office")))
        self.assertNotIn("door", library.listed(meta, "marks", {}))
        self.assertIn("door", library.listed(meta, "marks", dict(door="left")))
        self.assertNotIn("window", library.listed(meta, "cams", dict(dressing="home")))
        self.assertIn("only with dressing = home", library.hidden_note(meta, "marks", "sofa_1"))
        self.assertEqual(library.listed(INDEX["void"], "marks", {}), INDEX["void"]["meta"]["marks"])  # no `when`: everything
        bad = dict(INDEX["room"]["meta"], when=dict(marks=dict(nope=dict(dressing=["home"])), cams=dict(sofa=dict(dressing=["kitchen"]))))
        errs = library.validate_meta(bad, "set", "room")
        self.assertEqual(len([e for e in errs if e.startswith("when.")]), 2, errs)
        for broken in (dict(marks=[]), dict(nothing={}), dict(marks=dict(sofa_1="home")), dict(cams=dict(sofa=dict(dressing="home")))):
            errs = library.validate_meta(dict(INDEX["room"]["meta"], when=broken), "set", "room")
            self.assertTrue([e for e in errs if "when" in e], (broken, errs))

    def test_listed_and_hidden_note_are_pure(self):
        meta = INDEX["room"]
        for params in (None, {}, dict(dressing="shop", door="left")):
            before = copy.deepcopy(params)
            library.listed(meta, "marks", params)
            self.assertEqual(params, before)
        self.assertEqual(library.listed(meta, "cams", dict(dressing="home")), library.listed(meta, "cams", dict(dressing="home")))
        self.assertEqual(library.hidden_note(meta, "cams", "wide"), "")  # unconditional: no note
        self.assertEqual(library.hidden_note(meta, "marks", "queue_1"), "only with dressing = shop or waiting")

    def test_room_dressing_marks_are_distinct(self):
        res, _ = run_build("room", dict(dressing="classroom", depth=6))
        seats = [res["marks"][f"row{r}.seat_{j}"]["pos"] for r in (1, 2) for j in (1, 2, 3)]
        self.assertEqual(len({tuple(p) for p in seats}), 6)
        res, _ = run_build("room", dict(dressing="home"))
        self.assertEqual(len({tuple(res["marks"][f"sofa_{k}"]["pos"]) for k in (1, 2, 3)}), 3)

    def test_needs_gives_a_dressing_its_own_minimum_size(self):
        meta = INDEX["room"]["meta"]
        _, errs = library.resolve_params(meta, dict(dressing="classroom", depth=5))
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("room.depth", errs[0])
        self.assertIn("classroom", errs[0])
        self.assertIn("at least 6", errs[0])
        self.assertEqual(library.resolve_params(meta, dict(dressing="classroom", depth=6))[1], [])
        self.assertEqual(library.resolve_params(meta, dict(dressing="home", depth=4.5))[1], [])
        for k in ("door", "window"):  # a needs entry may also list the values an enum param may take
            for wall in ("left", "back"):
                _, errs = library.resolve_params(meta, {"dressing": "classroom", "depth": 6, k: wall})
                self.assertEqual(len(errs), 1, errs)
                self.assertIn(f"room.{k}: {wall!r}: not possible for dressing = classroom (use one of: none, right)", errs[0])
            self.assertEqual(library.resolve_params(meta, {"dressing": "classroom", "depth": 6, k: "right"})[1], [])
            self.assertEqual(library.resolve_params(meta, {"dressing": "home", k: "left"})[1], [])
            for bad in ({"dressing": {"classroom": {k: ["front"]}}}, {"dressing": {"classroom": {k: []}}}, {"dressing": {"classroom": {k: 6}}}):
                self.assertTrue([e for e in library.validate_meta(dict(meta, needs=bad), "set", "room") if e.startswith("needs")], bad)
        for bad in ({"dressing": {"classroom": {"depth": "big"}}}, {"dressing": {"kitchen": {"depth": 6}}}, {"width": {"6": {"depth": 6}}},
                    {"dressing": {"classroom": {"colour": 6}}}, []):
            errs = library.validate_meta(dict(meta, needs=bad), "set", "room")
            self.assertTrue([e for e in errs if e.startswith("needs")], (bad, errs))
        cfg = copy.deepcopy(EPISODE_SETS)
        cfg["lounge"]["params"] = dict(dressing="classroom", depth=5)
        raw = episode(world=dict(sets=cfg), lines=LINES, blocking=[], shots=[dict(at=0, type="set", set="lounge", cam="wide")])
        self.assertTrue(any("needs at least 6" in e for e in config.validate(raw)))

    def test_parts_are_exported(self):
        want = dict(empty=set(), home={"sofa"}, office={"desk_1", "desk_2", "screen_1", "screen_2", "board"}, classroom={"board", "rows"},
                    shop={"counter", "shelves"}, waiting={"counter", "screen_1", "seats", "display"})
        for d in DRESSINGS:
            for prm in (dict(dressing=d, width=7, depth=7), dict(dressing=d, width=7, depth=7, door="right", window="right" if d == "classroom" else "back")):
                res, _ = run_build("room", prm)
                self.assertEqual(set(res["parts"]), want[d] | ({"door", "window_1"} if "door" in prm else set()), (d, set(res["parts"])))
                self.assertTrue(all(isinstance(v, Node) for v in res["parts"].values()), d)
        res, _ = run_build("void", {})
        self.assertEqual(set(res["parts"]), {"backdrop", "floor"})

    def test_void_marks_and_cams(self):
        res, meta = run_build("void", {})
        self.assertEqual(set(res["marks"]), set(meta["marks"]))
        self.assertEqual(set(res["cams"]), set(meta["cams"]))
        for k in range(1, 7):
            self.assertIn(f"p{k}", res["marks"])
        for k in range(1, 9):
            self.assertIn(f"r{k}", res["marks"])
        for c in ("wide", "mid", "close", "high", "left", "right", "top"):
            self.assertLess(res["cams"][c]["pos"][1], 0.1)
        self.assertEqual(res["cams"]["top"]["look"][2], 0)

    def test_picture_param(self):
        def pic(**prm):  # the home dressing's picture parts -> {object name: flat colour}
            ctx = Rec()
            ctx.ink_flat = lambda h: h
            run_build("room", dict(dressing="home", **prm), ctx)
            return {n.name: n.mat for n in ctx.nodes if n.name.startswith("pic_")}
        day = ("#9fd0f0", "#6fae4f", "#f6cf4a")
        got = pic()
        self.assertEqual(set(got), {"pic_frame", "pic_sky", "pic_hill", "pic_sun"})
        self.assertEqual((got["pic_sky"], got["pic_hill"], got["pic_sun"]), day)  # the default is the day picture, as before
        self.assertEqual(pic(picture="day"), got)
        night = pic(picture="night")
        self.assertEqual(set(night), set(got))
        self.assertNotEqual((night["pic_sky"], night["pic_hill"], night["pic_sun"]), day)
        self.assertEqual(pic(picture="none"), {})
        _, errs = library.resolve_params(INDEX["room"]["meta"], dict(picture="dusk"))
        self.assertTrue(any("expected one of" in e for e in errs), errs)

    def test_bad_params_are_rejected_with_a_message(self):
        for given, frag in ((dict(width=2), "out of range"), (dict(depth=99), "out of range"), (dict(window="front"), "expected one of"),
                            (dict(dressing="kitchen"), "expected one of"), (dict(wall_color="beige"), "colour"), (dict(door_open="yes"), "true/false"),
                            (dict(nope=1), "unknown")):
            _, errs = library.resolve_params(INDEX["room"]["meta"], given)
            self.assertTrue(any(frag in e for e in errs), (given, errs))
        _, errs = library.resolve_params(INDEX["void"]["meta"], dict(floor_lines="dots", size=2))
        self.assertEqual(len(errs), 2, errs)


LINES = [dict(who="ann", text="I am here."), dict(who="bob", text="Take a seat."), dict(who="ann", text="Thank you."), dict(who="bob", text="Of course.")]


class Episode(unittest.TestCase):
    def raw(self):
        return episode(world=dict(sets=copy.deepcopy(EPISODE_SETS)), lines=LINES, blocking=[
            dict(at="line:1", place=dict(ann="lounge.door", bob="lounge.desk_1.seat")),
            dict(at="line:1", pose=dict(bob="sit")),
            dict(at="line:2", walk=dict(ann="lounge.desk_1.visit"), dur=1.5),
            dict(at="line:3", place=dict(ann="arena.center", bob="arena.r1"))],
            shots=[dict(at=0, type="set", set="lounge", cam="wide"), dict(at="line:2", type="two", set="lounge"), dict(at="line:3", type="set", set="arena", cam="top")])

    def test_validates_and_plans(self):
        raw = self.raw()
        self.assertEqual(config.validate(raw), [])
        with tempfile.TemporaryDirectory() as d:
            cfg = config.resolve(write_episode(d, raw))
        lines, frames = synth_timeline([3, 3, 3, 3], [ln["who"] for ln in cfg["lines"]])
        scene = plan.build_scene(cfg, dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env={c["id"]: [0.0] * frames for c in cfg["cast"]}))
        self.assertEqual([s["use"] for s in scene["sets"][1:]], ["room", "void"])

    def test_marks_cams_and_parts_of_another_dressing_are_errors_that_say_so(self):
        # the lounge is an office: the sofa's seats, cam and part exist only in a home
        for edit, want in ((lambda r: r["blocking"][0]["place"].update(ann="lounge.sofa_1"), 'unknown mark "sofa_1" in set lounge'),
                           (lambda r: r["blocking"][2]["walk"].update(ann="lounge.sofa_1"), 'unknown mark "sofa_1" in set lounge'),
                           (lambda r: r["shots"][0].update(cam="sofa"), "unknown cam 'sofa'")):
            raw = self.raw()
            edit(raw)
            errs = [e for e in config.validate(raw) if want in e]
            self.assertEqual(len(errs), 1, config.validate(raw))
            self.assertIn("exists only with dressing = home", errs[0])
            self.assertIn("desk_1", errs[0])  # the list names what this dressing has
            self.assertNotIn("sofa_2", errs[0])  # and not what it lacks
        raw = self.raw()
        raw["shots"][1] = dict(at="line:2", type="two", set="lounge", frame=dict(size="medium", subjects=["ann", "lounge.sofa"]))
        errs = config.validate(raw)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("shots[1].frame.subjects[1]", errs[0])
        self.assertIn("set lounge parts: desk_1, desk_2, screen_1, screen_2, board, door, window_1", errs[0])
        raw["shots"][1]["frame"]["subjects"][1] = "lounge.desk_1"
        self.assertEqual(config.validate(raw), [])
        raw = self.raw()
        raw["world"]["sets"]["lounge"]["params"]["dressing"] = "home"
        raw["blocking"] = [dict(at="line:1", place=dict(ann="lounge.sofa_1", bob="lounge.door"))]
        raw["shots"] = [dict(at=0, type="set", set="lounge", cam="sofa")]
        self.assertEqual(config.validate(raw), [])
        with tempfile.TemporaryDirectory() as d:  # plan replays the blocking with the same params
            cfg = config.resolve(write_episode(d, raw))
        lines, frames = synth_timeline([3, 3, 3, 3], [ln["who"] for ln in cfg["lines"]])
        plan.build_scene(cfg, dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env={c["id"]: [0.0] * frames for c in cfg["cast"]}))
        ent = next(a for a in caps.build()["assets"] if a["id"] == "room")
        self.assertIn("when", ent)
        self.assertIn("needs", ent)

    def test_unknown_mark_and_bad_param_are_errors(self):
        raw = self.raw()
        raw["blocking"][0]["place"]["ann"] = "lounge.sofa_9"
        self.assertTrue(any("unknown mark" in e for e in config.validate(raw)))
        raw = self.raw()
        raw["world"]["sets"]["lounge"]["params"]["width"] = 1
        self.assertTrue(any("width" in e for e in config.validate(raw)))


if __name__ == "__main__":
    unittest.main()
