"""config + timeline -> build/scene.json (SPEC section 6), captions.ass, shot table and audit warnings."""
import json
import math
import random

from . import camera, captions, library, segments as segmentmod, shots as shotmod
from .config import SKIN_TONES, STYLE_DEFAULTS, CliError, blocking_track, preset_file, q, resolve_look, segment_ranges, uses_sets

# footprint of each landmark kind in its own frame: w across the facade, d deep, h tall (metres, scale 1)
LANDMARK_BOX = {"hospital": (12, 8, 10), "civic": (14, 9, 10.7), "tower": (9, 9, 30), "school": (14, 8, 7), "shop": (10, 6, 4),
               "bank": (12, 8, 9), "factory": (16, 9, 8)}  # factory h excludes the chimney
LAMP = (-2.1, 1.0)
WALK_SPEED = 2.2  # m/s, the fastest a crowd member may walk
STREET_X, STREET_Y = (-10.0, 10.0), (-1.6, 10.5)
SIDEWALK_Y = ((-1.6, 1.3), (8.8, 10.5))  # near and far sidewalk bands
EXIT_X = 16.5  # scatter targets lie beyond |x| > 16 (off screen)


def make_layout(cfg):
    """Seeded world layout, built verbatim by the engine (positions follow the original prototype street)."""
    rng = random.Random(cfg["seed"])
    pal = cfg["world"]["palette"]
    houses, trees = [], []
    for x in range(-12, 13, 7):
        for dx, y, front in ((0, 14.2, -1), (3.5, -11.5, 1)):
            houses.append(dict(x=round(x + dx + rng.uniform(-0.4, 0.4), 2), y=y, w=round(rng.uniform(5.2, 6.4), 2), d=5.0,
                               h=round(rng.uniform(5.0, 6.0), 2), front=front, wall=rng.choice(pal["houses"]),
                               roof=rng.choice(pal["roofs"])))
    for x in (-9, -3.5, 4.5, 10):
        trees.append(dict(x=round(x + rng.uniform(-0.5, 0.5), 2), y=10.6, s=round(rng.uniform(0.85, 1.05), 2),
                          color=rng.choice(pal["trees"])))
    for x in (-7.5, 6.5):
        trees.append(dict(x=x, y=-2.6, s=0.95, color=rng.choice(pal["trees"])))
    lms = {}
    for side, x in (("left", -17), ("right", 17)):
        w, d, h = LANDMARK_BOX[cfg["world"]["landmarks"][side]["kind"]]
        lms[side] = dict(x=x, y=5.0, w=w, d=d, h=h)
    return dict(houses=houses, trees=trees, lamps=[dict(x=LAMP[0], y=LAMP[1])], landmarks=lms)


def place_cast(cfg):
    n = len(cfg["cast"])
    if not n:
        return []
    xs = [c["x"] if c["x"] is not None else round((i - (n - 1) / 2) * 1.2, 3) for i, c in enumerate(cfg["cast"])]
    centre = sum(xs) / n
    out = []
    for c, x in zip(cfg["cast"], xs):
        face = 0.0 if abs(x - centre) < 1e-6 else (90.0 - c["turn"] if x < centre else -90.0 + c["turn"])
        out.append(dict(id=c["id"], name=c["name"], x=x, facing_deg=face, look=c["look"], **({"acting": c["acting"]} if c.get("acting") else {})))
    if n == 1:  # a lone character faces the camera (-Y), turned toward screen centre
        out[0]["facing_deg"] = 20.0 if xs[0] <= 0 else -20.0
    return out


def cast_centre(cast):
    return sum(c["x"] for c in cast) / len(cast) if cast else 0.0


def mute_color(hexc, k):
    """shot_rules.crowd_mute: move a colour toward its grey by k and darken it by up to 35 % (k = 1), so the cast reads against the extras"""
    r, g, b = (int(hexc[i:i + 2], 16) for i in (1, 3, 5))
    grey = 0.299 * r + 0.587 * g + 0.114 * b
    return "#" + "".join(f"{round((c + (grey - c) * k) * (1 - 0.35 * k)):02x}" for c in (r, g, b))


def place_crowd(cfg, cast, warns):
    """Seeded extras (SPEC 9.2): >= 1 m apart, >= 1.5 m from cast, outside the camera corridor, inside the street."""
    cr, n = cfg["crowd"], cfg["crowd"]["count"]
    cx = cast_centre(cast)
    rng = random.Random(f"{cr['seed']}:place")
    pts = []
    for _ in range(n):
        for _try in range(4000):
            if cr["spread"] == "around":
                r, a = rng.uniform(3, 7), rng.uniform(0, 2 * math.pi)
                x, y = cx + r * math.cos(a), r * math.sin(a)
            else:
                x = rng.uniform(*STREET_X)
                lo, hi = STREET_Y if cr["spread"] == "street" else rng.choice(SIDEWALK_Y)
                y = rng.uniform(lo, hi)
            x, y = round(x, 2), round(y, 2)
            if not (STREET_X[0] <= x <= STREET_X[1] and STREET_Y[0] <= y <= STREET_Y[1]):
                continue
            if y < 0.5 and abs(x - cx) < 3.5:
                continue
            if any(math.hypot(x - c["x"], y) < max(1.5, cfg["shot_rules"]["extras_radius"]) for c in cast) or any(math.hypot(x - px, y - py) < 1.0 for px, py in pts):
                continue
            pts.append((x, y))
            break
        else:
            break
    if len(pts) < n:
        warns.append(f"crowd: only {len(pts)} of {n} extras fit in the \"{cr['spread']}\" area -> lower world.crowd.count or use spread=street")
    look_rng = random.Random(f"{cr['seed']}:looks")
    chars = preset_file("characters")
    colors = preset_file("worlds")[cfg["world"]["preset"]]["crowd_colors"]
    taken = {c["look"]["top_color"].lower() for c in cfg["cast"]}  # extras are background: never reuse a cast member's look
    colors = [c for c in colors if c.lower() not in taken] or colors
    cast_presets = {c["preset"] for c in cfg["cast"]}
    skin_rng = random.Random(f"{cr['seed']}:skins")  # its own stream: the extras' presets and colours are the same in either design
    bean = cfg["style"]["character"]["design"] == "bean"
    pool = ([p for p in chars if p not in cast_presets] or list(chars)) if cr["looks"] == "mixed" else [cr["looks"]] if isinstance(cr["looks"], str) else cr["looks"]
    out, prev = [], None
    for i, (x, y) in enumerate(pts):
        mixed = cr["looks"] == "mixed"
        for _try in range(50):  # mixed: no two neighbours share preset and colours (bounded: a tiny pool may not allow it)
            pid = look_rng.choice(pool) if mixed else pool[i % len(pool)]
            over = dict(build=round(look_rng.uniform(0.9, 1.1), 2), height=round(look_rng.uniform(0.92, 1.06), 2))
            if mixed:
                over.update(top_color=look_rng.choice(colors), bottom_color=look_rng.choice(colors), accent=None)
                if bean:
                    over["skin_color"] = skin_rng.choice(SKIN_TONES)
            key = (pid, over.get("top_color"), over.get("bottom_color"))
            if not mixed or key != prev:
                break
        prev = key
        face = math.degrees(math.atan2(cx - x, y)) + rng.uniform(-40, 40)  # 0 deg = facing -Y
        look = resolve_look(dict(preset=pid, look=over))
        if cfg["shot_rules"]["crowd_mute"]:
            look = dict(look, **{k: mute_color(look[k], cfg["shot_rules"]["crowd_mute"]) for k in ("top_color", "bottom_color")})
        out.append(dict(id=f"x{i + 1:02d}", x=x, y=y, facing_deg=round(face, 1), phase=round(rng.random(), 2), look=look))
    return out


def crowd_positions(crowd, actions, frame):
    """{id: (x, y)} at `frame` from homes + movement actions (ease-in-out, from wherever they were at the start)."""
    pos = {m["id"]: (m["x"], m["y"]) for m in crowd}
    for act in sorted((a for a in actions if "targets" in a), key=lambda a: a["start"]):
        for m, tgt in act["targets"].items():
            if frame >= act["end"]:
                pos[m] = tuple(tgt)
            elif frame > act["start"]:
                t = (frame - act["start"]) / (act["end"] - act["start"])
                t = t * t * (3 - 2 * t)
                pos[m] = (pos[m][0] + (tgt[0] - pos[m][0]) * t, pos[m][1] + (tgt[1] - pos[m][1]) * t)
    return pos


def _ring_targets(center, n, cast, rng, warns, keep=1.0):
    cx = cast_centre(cast)
    """n points 1.6-3.5 m from `center`, >= 0.9 m apart, >= 1 m from cast; prefers the far side of the cast (camera side stays clear)."""
    pts, rmax = [], 3.5
    for _ in range(n):
        for tries in range(1, 100000):
            if tries % 600 == 0:
                rmax += 0.5
                warns.append(f"gather: ring around ({center[0]:.1f}, {center[1]:.1f}) is too small for {n} people; widened to {rmax:.1f} m -> lower the beat's share or world.crowd.count")
            r = rng.uniform(1.6, rmax)
            a = math.radians(rng.uniform(-20, 200) if tries % 600 < 300 else rng.uniform(0, 360))
            x, y = round(center[0] + r * math.cos(a), 2), round(center[1] + r * math.sin(a), 2)
            if (STREET_X[0] <= x <= STREET_X[1] and STREET_Y[0] <= y <= STREET_Y[1]
                    and not (y < 0.5 and abs(x - cx) < 3.5)  # never in the camera corridor
                    and all(math.hypot(x - px, y - py) >= 0.9 for px, py in pts) and all(math.hypot(x - c["x"], y) >= keep for c in cast)):
                pts.append((x, y))
                break
    return pts


def build_crowd_actions(cfg, cast, crowd, lines, frames, warns):
    """Crowd beats -> scene.json `crowd_actions` with plan-computed movement targets (SPEC 9.1/9.2)."""
    seed, acts = cfg["crowd"]["seed"], []
    ids = [m["id"] for m in crowd]
    home = {m["id"]: (m["x"], m["y"]) for m in crowd}
    cur, gone = dict(home), set()
    centre = [round(cast_centre(cast), 3), 0.0]
    xy = {c["id"]: [c["x"], 0.0] for c in cast}
    todo = [(shotmod.beat_frames(lines[b["line"] - 1], b.get("span", [0, 1])), i, b) for i, b in enumerate(cfg["beats"]) if "crowd" in b]
    for (a, e), i, b in sorted(todo, key=lambda t: (t[0][0], t[1])):
        act, rng = b["crowd"], random.Random(f"{seed}:{i}")
        if not ids:
            warns.append(f"beats[{i}]: crowd {act} but there is no crowd -> set world.crowd.count (e.g. stickman set <dir> world.crowd.count=12)")
            continue
        pool = [m for m in ids if (m in gone or cur[m] != home[m])] if act == "return" else [m for m in ids if m not in gone]
        k = round(b.get("share", 1) * len(pool))
        members = sorted(rng.sample(pool, min(len(pool), max(1, k) if b.get("share", 1) > 0 else 0)))
        if not members:
            why = ("nobody is away, everyone is already home -> add a scatter or gather beat before this return" if act == "return" and not pool else
                   "everyone has already left -> add a return beat first" if not pool else "share is 0 -> raise share above 0")
            warns.append(f"beats[{i}]: crowd {act} has nobody to act on: {why}")
            continue
        toward = xy.get(b.get("toward"))
        rec = dict(action=act, start=a, end=a if act == "look" else e)
        if act not in ("look", "gather", "scatter", "return"):
            rec["ramp"] = 8
        rec["members"] = members
        if act in ("look", "point"):
            rec["toward"] = toward
        elif act in ("gather", "scatter", "return"):
            if act == "gather":
                ctr = toward or centre
                tg = _ring_targets(ctr, len(members), cast, rng, warns, max(1.0, cfg["shot_rules"]["extras_radius"]))
                order = sorted(members, key=lambda m: cur[m][0])  # sorted pairing keeps paths from crossing
                targets = {m: t for m, t in zip(order, sorted(tg))}
                rec["toward"] = ctr
            elif act == "scatter":
                targets = {m: (round(math.copysign(EXIT_X + rng.uniform(0, 1.5), cur[m][0] or rng.choice((-1, 1))), 2), cur[m][1]) for m in members}
            else:
                targets = {m: home[m] for m in members}
            walk = max(math.hypot(t[0] - cur[m][0], t[1] - cur[m][1]) for m, t in targets.items())
            need = math.ceil(walk / WALK_SPEED * cfg["fps"])
            if e - a < need:
                new_end = a + need
                warns.append(f"beats[{i}]: {act} needs {need / cfg['fps']:.1f}s to walk {walk:.1f} m at {WALK_SPEED} m/s; "
                             f"span extended from {(e - a) / cfg['fps']:.1f}s to {need / cfg['fps']:.1f}s "
                             f"-> give the beat more of the line (span [0, 1]) or use a longer line")
                if new_end > frames - 1:
                    warns.append(f"beats[{i}]: {act} ends after the last frame; add time at the end or start it earlier")
                rec["end"] = new_end
            rec["targets"] = {m: [t[0], t[1]] for m, t in targets.items()}
            for m, t in targets.items():
                cur[m] = tuple(t)
                gone.discard(m)
                if act == "scatter":
                    gone.add(m)
        acts.append(rec)
    return acts


def build_world_keys(cfg, lines):
    times = preset_file("worlds")[cfg["world"]["preset"]]["times"]
    keys = [dict(start=0, end=0, time=cfg["world"]["time"])]
    todo = [(shotmod.beat_frames(lines[b["line"] - 1], b.get("span", [0, 1])), b) for b in cfg["beats"] if "world" in b]
    for (a, e), b in sorted(todo, key=lambda t: t[0]):
        keys.append(dict(start=a, end=e, time=times[b["world"]["time"]]))
    return keys


def build_props(lines, beats):
    props = {}
    sc = [(shotmod.beat_frames(lines[b["line"] - 1], b.get("span", [0, 1])), b) for b in beats if "target" in b]
    for (a, e), b in sorted(sc, key=lambda x: x[0][0]):
        s0, s1 = b["scale"]
        keys = props.setdefault(b["target"], [[0, s0]])
        if keys[-1][1] != s0 and keys[-1][0] < a - 1:
            keys.append([a - 1, keys[-1][1]])  # hold the old value until the jump
        if keys[-1][0] < a:
            keys.append([a, s0])
        keys.append([e, s1])
    return [dict(target=t, keys=k) for t, k in props.items()]


def cam_pos(s, xs):
    """Approximate camera position per shot type (world metres), only used by the footprint audit."""
    cx = sum(xs.values()) / len(xs) if xs else 0.0
    if s.get("pos"):
        return s["pos"][:2]
    if s["type"] == "overhead":
        return (cx - 4.0, -6.0)  # matches the engine overhead camera
    on = xs.get(s["on"], cx) if s["on"] else cx
    if s["type"] == "wide":
        return (cx, -7.5)
    if s["type"] in ("two", "outro"):
        return (cx, -4.2 - (2.2 if s["type"] == "outro" else 0))
    if s["type"] in ("cu", "react"):
        return (on + 0.4, -1.8)
    if s["type"] == "ots":
        lx = xs.get(s["listener"], on)
        return (lx + (lx - on) * 0.5, -1.2)
    lx = xs.get(s["listener"], cx)
    return (lx, -1.0)


def audit(scene, cfg, tl):
    warns, lay, xs = [], scene["world"]["layout"], {c["id"]: c["x"] for c in scene["cast"]}
    boxes = [("house", h["x"], h["y"], h["w"], h["d"]) for h in lay["houses"]]
    for side, lm in lay["landmarks"].items():
        scale = max([k[1] for p in scene["props"] if p["target"] == f"landmark.{side}" for k in p["keys"]] or [1.0])
        boxes.append((f"landmark.{side}", lm["x"], lm["y"], lm["d"] * scale, lm["w"] * scale))  # rotated 90 degrees
    crowd, cacts = scene.get("crowd", []), scene.get("crowd_actions", [])
    spots = [(m["id"], "home", m["x"], m["y"]) for m in crowd]
    spots += [(m, "gather target", *t) for a in cacts if a["action"] == "gather" for m, t in a["targets"].items()]  # scatter exits are off screen
    for mid, what, x, y in spots:
        for name, bx, by, bw, bd in boxes:
            if abs(x - bx) <= bw / 2 and abs(y - by) <= bd / 2:
                warns.append(f"extra {mid}: {what} ({x:.1f}, {y:.1f}) is inside {name} -> move it with world.crowd.seed or spread")
    flat = [s for s in scene["shots"] if s["type"] != "set" and s.get("set", "street") == "street"]  # street footprints only apply to street shots
    for s in flat:
        x, y = cam_pos(s, xs)
        for name, bx, by, bw, bd in boxes:
            if abs(x - bx) <= bw / 2 and abs(y - by) <= bd / 2:
                warns.append(f"{s['id']}: camera at ({x:.1f}, {y:.1f}) is inside {name} -> add a shot override with pos/look")
    fps = scene["render"]["fps"]
    for s in flat:  # an extra standing between the camera and the subject of a close-up
        if s["type"] == "cu" and s["on"] in xs and crowd:
            cam, tgt = cam_pos(s, xs), (xs[s["on"]], 0.0)
            for mid, (x, y) in crowd_positions(crowd, cacts, (s["start"] + s["end"]) // 2).items():
                dx, dy = tgt[0] - cam[0], tgt[1] - cam[1]
                t = max(0.0, min(1.0, ((x - cam[0]) * dx + (y - cam[1]) * dy) / (dx * dx + dy * dy)))
                if math.hypot(x - cam[0] - t * dx, y - cam[1] - t * dy) < 0.35:
                    warns.append(f"{s['id']}: extra {mid} stands between the camera and {s['on']} -> re-seed world.crowd or move the cast")
    for g in scene["gestures"]:
        if g["gesture"] in ("raise_arm", "wave"):
            for s in scene["shots"]:
                if s["type"] == "cu" and s["on"] == g["who"] and s["start"] <= g["end"] and s["end"] >= g["start"]:
                    warns.append(f"{s['id']}: {g['gesture']} by {g['who']} overlaps their close-up (hand may cross the face) -> check the still")
    for s in scene["shots"]:
        if s["type"] in ("cu", "ots", "two") and not s.get("cast", True):
            warns.append(f"{s['id']}: nobody is in set {s['set']} at the middle of this {s['type']} shot, so the engine falls back to the set's establish cam "
                         f"-> move the cut, or place a cast member there (blocking) before it")
    for ln in tl["lines"]:
        if (ln["end"] - ln["start"]) / fps < 1.0:
            warns.append(f"line {ln['index']} is only {(ln['end'] - ln['start']) / fps:.2f}s long")
    return warns


def build_scene(cfg, tl, draft=False, warns=None):
    """Scene dict; planning notices (clamped movement spans, crowd that did not fit...) are appended to `warns` when given."""
    warns = [] if warns is None else warns
    fps, frames = cfg["fps"], tl["frames"]
    cfg = dict(cfg, beats=[shotmod.words_to_span(b, tl["lines"], fps) for b in cfg["beats"]])
    p = cfg["paths"]
    quality = "draft" if draft else cfg["render"]["quality"]
    prof = cfg["profiles"][quality]
    layout = make_layout(cfg)
    cast = place_cast(cfg)
    xs = {c["id"]: c["x"] for c in cast}
    lines = tl["lines"]
    beats = cfg["beats"]
    gestures, faces = [], []
    for b in beats:
        if "gesture" in b or "face" in b:
            a, e = shotmod.beat_frames(lines[b["line"] - 1], b.get("span", [0, 1]))
            if "gesture" in b:
                gestures.append(dict(who=b["who"], gesture=b["gesture"], start=a, end=e, ramp=12))
            else:
                faces.append(dict(who=b["who"], start=a, end=e, **{"brow": 0.0, "eyes": 1.0, "smile": 0.0, **b["face"]}, ramp=8))
    v3 = uses_sets(cfg["sets"], cfg["blocking"], cfg["shots"], cfg["lines"])
    tr = None
    if v3:
        sets = {"street": "street", **{st["id"]: st["use"] for st in cfg["sets"]}}
        tr, errs = blocking_track(cfg["blocking"], [c["id"] for c in cast], sets, library.scan()[0], lines, fps, preroll=cfg["style"]["shots"]["preroll"],
                                  inst={st["id"]: st.get("params") for st in cfg["sets"]})
        if errs:
            raise CliError("blocking is invalid:\n  " + "\n  ".join(errs) + f"\n-> fix with: stickman set {q(str(cfg['root']))} <path>=<value>")
    crowd_n = cfg["crowd"]["count"]
    v2 = bool(cfg["narrator"] or crowd_n or any("crowd" in b or "world" in b for b in beats))
    crowd = place_crowd(cfg, cast, warns) if crowd_n else []
    cacts = build_crowd_actions(cfg, cast, crowd, lines, frames, warns) if v2 else []
    if not cast and not crowd_n:
        warns.append("empty street: no cast and no crowd -> add cast members, or: stickman set <dir> world.crowd.count=12")
    try:
        if cfg["shots"] == "auto":
            shots = shotmod.plan_auto(lines, xs, beats, cfg["shot_rules"], fps, frames,
                                      focus=[ln.get("focus") for ln in cfg["lines"]], seed=cfg["seed"], crowd=bool(crowd), style=cfg["style"]["shots"])
        else:
            shots = shotmod.plan_explicit(cfg["shots"], lines, xs, cfg["shot_rules"], fps, frames, cfg["style"]["shots"])
        if v3:
            shots = shotmod.plan_sets(shots, tr, cfg["shots"] == "auto", round(cfg["shot_rules"]["min_len"] * fps), frames, round(cfg["shot_rules"]["outro"] * fps),
                                      lines=lines, warns=warns)
    except ValueError as e:
        raise CliError(f"{e} -> fix the cue: stickman set {q(str(cfg['root']))} 'shots[N].at=<cue>'  (or use auto shots: stickman set {q(str(cfg['root']))} shots=auto)")
    try:
        camera.resolve(shots, fps, [c["id"] for c in cast], cfg["style"], warns)
    except ValueError as e:
        raise CliError(f"{e} -> fix with: stickman set {q(str(cfg['root']))} '<shots[N] path>=<value>'")
    scene = dict(
        version=1, seed=cfg["seed"],
        render=dict(width=prof["width"], height=prof["height"], fps=fps, frames=frames, samples=prof["samples"],
                    dof=prof["dof"], quality=quality, frames_dir=str(p["frames"]), stills_dir=str(p["stills"]),
                    blend=str(p["build"] / "scene.blend")),
        world=dict(preset=cfg["world"]["preset"], time=cfg["world"]["time"], palette=cfg["world"]["palette"],
                   landmarks=cfg["world"]["landmarks"], layout=layout),
        cast=cast, env=tl["env"], lines=lines, gestures=gestures, faces=faces,
        props=build_props(lines, beats), shots=shots)
    for s in shots:  # crowd shots look at the crowd's centroid at their middle frame
        if s["type"] == "crowd" and not s.get("pos"):
            at = [p for p in crowd_positions(crowd, cacts, (s["start"] + s["end"]) // 2).values() if abs(p[0]) <= 13.5]  # the engine hides extras beyond 13.5 m
            mx, my = (sum(p[0] for p in at) / len(at), sum(p[1] for p in at) / len(at)) if at else (cast_centre(cast), 3.0)
            near = [c.get("y", 0.0) for c in cast if c.get("y", 0.0) < my and abs(c["x"] - mx) < 4.0]
            cy = min([my - 9] + [y - 6.5 for y in near])  # stay 6.5 m behind any cast member in front of the crowd, or they fill the frame bottom
            s.update(pos=[round(mx, 2), round(cy, 2), 4.5], look=[round(mx, 2), round(my, 2), 0.9], pos_end=[round(mx + 1.5, 2), round(cy, 2), 4.5])
    if v3:  # SPEC 10.3: set k sits at x = 1000 k, far enough that no camera sees another set
        scene.update(sets=[dict(id="street", use="street", origin=[0, 0, 0], params=dict(layout=layout, landmarks=cfg["world"]["landmarks"]))]
                     + [dict(id=st["id"], use=st["use"], origin=[1000 * (k + 1), 0, 0], params=st["params"]) for k, st in enumerate(cfg["sets"])],
                     blocking=tr.entries, visibility={c: ks for c in tr.ids if (ks := tr.scale_keys(c))})
    acting = {k: v for k, v in cfg["style"]["acting"].items() if v != STYLE_DEFAULTS["acting"][k]}
    if cfg["schema"] == 2:  # schema 2 carries every resolved value: the engine applies the (inert) defaults the file was checked against
        acting = dict(cfg["style"]["acting"])
    if acting:  # schema 1: only what differs from the engine's built-in defaults, so scenes without a style block are unchanged
        scene["style"] = dict(acting=acting)
    if (cam := camera.scene_style(cfg, shots)):  # only what the file uses: scenes without camera fields stay byte-identical
        scene.setdefault("style", {}).update(cam)
    if cfg["style"]["character"]["design"] != "classic":  # same rule: the classic design adds nothing to scene.json
        scene.setdefault("style", {})["character"] = dict(cfg["style"]["character"])
    if v2:
        scene.update(crowd=crowd, crowd_actions=cacts, world_keys=build_world_keys(cfg, lines))
        if cfg["narrator"]:
            scene["narrator"] = dict(name=cfg["narrator"]["name"])
    if cfg.get("segments"):  # SPEC 11.8: only when declared, so scenes without segments stay byte-identical
        try:
            ranges = segment_ranges(cfg["segments"], lines, fps, frames, cfg["style"]["shots"]["preroll"])
        except ValueError as e:
            raise CliError(f"{e} -> fix the cue: stickman set {q(str(cfg['root']))} 'segments[N].at=<cue>'")
        scene["segments"] = [dict(id=i, start=a, end=e, entry_state=segmentmod.entry_state(scene, a, e, tr, lambda f: crowd_positions(crowd, cacts, f)))
                             for i, a, e in ranges]
    return scene


def run(cfg, tl, draft=False):
    """Write scene.json + captions.ass; return (scene, warnings)."""
    warns = []
    scene = build_scene(cfg, tl, draft, warns)
    p = cfg["paths"]
    p["build"].mkdir(parents=True, exist_ok=True)
    ass, cap_warn = captions.build(cfg, tl)
    p["ass"].write_text(ass, encoding="utf-8")
    p["scene"].write_text(json.dumps(scene), encoding="utf-8")
    return scene, warns + audit(scene, cfg, tl) + cap_warn


def shot_table(scene):
    fps = scene["render"]["fps"]
    sets = "sets" in scene
    rows = [f"{'id':<19}{'type':<14}{'on':<8}" + (f"{'set':<12}" if sets else "") + f"{'start s':>8}{'len s':>7}"]
    for s in scene["shots"]:
        rows.append(f"{s['id']:<19}{s['type']:<14}{(s['on'] or '-'):<8}" + (f"{s['set']:<12}" if sets else "") + f"{s['start'] / fps:>8.2f}{(s['end'] - s['start'] + 1) / fps:>7.2f}")
    return "\n".join(rows)
