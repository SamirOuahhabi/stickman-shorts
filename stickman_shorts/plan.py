"""config + timeline -> build/scene.json (SPEC section 6), captions.ass, shot table and audit warnings."""
import json
import random

from . import captions, shots as shotmod
from .config import CliError, q

# footprint of each landmark kind in its own frame: w across the facade, d deep, h tall (metres, scale 1)
LANDMARK_BOX = {"hospital": (12, 8, 10), "civic": (14, 9, 10.7), "tower": (9, 9, 30), "school": (14, 8, 7), "shop": (10, 6, 4)}
LAMP = (-2.1, 1.0)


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
    xs = [c["x"] if c["x"] is not None else round((i - (n - 1) / 2) * 1.2, 3) for i, c in enumerate(cfg["cast"])]
    centre = sum(xs) / n
    out = []
    for c, x in zip(cfg["cast"], xs):
        face = 0.0 if abs(x - centre) < 1e-6 else (90.0 - c["turn"] if x < centre else -90.0 + c["turn"])
        out.append(dict(id=c["id"], name=c["name"], x=x, facing_deg=face, look=c["look"]))
    return out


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
    cx = sum(xs.values()) / len(xs)
    if s.get("pos"):
        return s["pos"]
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
    for s in scene["shots"]:
        x, y = cam_pos(s, xs)
        for name, bx, by, bw, bd in boxes:
            if abs(x - bx) <= bw / 2 and abs(y - by) <= bd / 2:
                warns.append(f"{s['id']}: camera at ({x:.1f}, {y:.1f}) is inside {name} -> add a shot override with pos/look")
    fps = scene["render"]["fps"]
    for g in scene["gestures"]:
        if g["gesture"] in ("raise_arm", "wave"):
            for s in scene["shots"]:
                if s["type"] == "cu" and s["on"] == g["who"] and s["start"] <= g["end"] and s["end"] >= g["start"]:
                    warns.append(f"{s['id']}: {g['gesture']} by {g['who']} overlaps their close-up (hand may cross the face) -> check the still")
    for ln in tl["lines"]:
        if (ln["end"] - ln["start"]) / fps < 1.0:
            warns.append(f"line {ln['index']} is only {(ln['end'] - ln['start']) / fps:.2f}s long")
    return warns


def build_scene(cfg, tl, draft=False):
    fps, frames = cfg["fps"], tl["frames"]
    p = cfg["paths"]
    quality = "draft" if draft else cfg["render"]["quality"]
    w, h = cfg["width"], cfg["height"]
    if quality == "draft":
        w, h = w // 2 // 2 * 2, h // 2 // 2 * 2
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
    try:
        if cfg["shots"] == "auto":
            shots = shotmod.plan_auto(lines, xs, beats, cfg["shot_rules"], fps, frames)
        else:
            shots = shotmod.plan_explicit(cfg["shots"], lines, xs, cfg["shot_rules"], fps, frames)
    except ValueError as e:
        raise CliError(f"{e} -> fix the cue: stickman set {q(str(cfg['root']))} 'shots[N].at=<cue>'  (or use auto shots: stickman set {q(str(cfg['root']))} shots=auto)")
    scene = dict(
        version=1, seed=cfg["seed"],
        render=dict(width=w, height=h, fps=fps, frames=frames, samples=8 if quality == "draft" else cfg["render"]["samples"],
                    dof=quality != "draft", quality=quality, frames_dir=str(p["frames"]), stills_dir=str(p["stills"]),
                    blend=str(p["build"] / "scene.blend")),
        world=dict(preset=cfg["world"]["preset"], time=cfg["world"]["time"], palette=cfg["world"]["palette"],
                   landmarks=cfg["world"]["landmarks"], layout=layout),
        cast=cast, env=tl["env"], lines=lines, gestures=gestures, faces=faces,
        props=build_props(lines, beats), shots=shots)
    return scene


def run(cfg, tl, draft=False):
    """Write scene.json + captions.ass; return (scene, warnings)."""
    scene = build_scene(cfg, tl, draft)
    p = cfg["paths"]
    p["build"].mkdir(parents=True, exist_ok=True)
    ass, cap_warn = captions.build(cfg, tl)
    p["ass"].write_text(ass, encoding="utf-8")
    p["scene"].write_text(json.dumps(scene), encoding="utf-8")
    return scene, audit(scene, cfg, tl) + cap_warn


def shot_table(scene):
    fps = scene["render"]["fps"]
    rows = [f"{'id':<19}{'type':<14}{'on':<8}{'start s':>8}{'len s':>7}"]
    for s in scene["shots"]:
        rows.append(f"{s['id']:<19}{s['type']:<14}{(s['on'] or '-'):<8}{s['start'] / fps:>8.2f}{(s['end'] - s['start'] + 1) / fps:>7.2f}")
    return "\n".join(rows)
