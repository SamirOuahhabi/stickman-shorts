"""Render segments (SPEC 11.8): entry state, cache keys, per-segment records and the skip/resume decision.
Pure functions of the scene dict, so the same scene.json always gives the same keys."""
import datetime
import hashlib
import json
import os
from pathlib import Path

from . import acting, camera, library, manifest
from .config import PRESETS, REPO

AUTO_WALK_S = 30.0  # a walk without dur ends when the engine has measured it: for the key it counts as running this long
MARGIN_S = 2.0  # seconds of neighbouring timed entries hashed on each side of a segment (anticipation, settle, easing, the +-10 frame talk window)
BLINK = 4  # frames of one blink
GLOBAL = ("version", "seed", "world", "cast", "sets", "style", "crowd")  # fields that shape every frame (not "narrator": the engine never builds it)
RENDER = ("width", "height", "fps", "samples", "dof")  # scene["render"] minus frame count, directories and "quality" (the engine never reads it)


def of(scene):
    """the scene's segments; one implicit segment over the whole video when none are declared"""
    return scene.get("segments") or [dict(id="all", start=0, end=scene["render"]["frames"] - 1)]


def _lin(keys, f):
    """value at frame f of piecewise-linear [[frame, value]] keys (held outside)"""
    ks = sorted(keys)
    if f <= ks[0][0]:
        return ks[0][1]
    for (f0, s0), (f1, s1) in zip(ks, ks[1:]):
        if f <= f1:
            return round(s0 + (s1 - s0) * (f - f0) / (f1 - f0), 4) if f1 > f0 else s1
    return ks[-1][1]


def state_at(scene, f, track=None, crowd_at=None):
    """what the engine's stateful parts hold at frame f: per cast member (set, position as a blocking mark, facing, pose, visible, held gesture),
    the time of day, prop scales, the extras' positions and idle-clock freezes, the active shot. `track` is the blocking Track (None: no blocking),
    `crowd_at(f)` -> {id: (x, y)}."""
    blk = sorted(scene.get("blocking", []), key=lambda b: b["frame"])
    cast = {}
    for c in scene["cast"]:
        cid, mark, prev, walking = c["id"], "street.home", None, False
        for b in blk:
            if b["frame"] > f:
                break
            for kind in ("place", "walk"):
                ref = (b.get(kind) or {}).get(cid)
                if ref:  # a null place hides them where they stand
                    prev, mark, walking = mark, ".".join(ref), kind == "walk" and f < b.get("end", f + 1)
        g = [x for x in scene.get("gestures", []) if x["who"] == cid and x["start"] <= f <= x["end"]]
        home = mark == "street.home"
        cast[cid] = dict(set=track.set_at(cid, f) if track else "street", visible=bool(track.visible_at(cid, f)) if track else True,
                         pose=track.pose_at(cid, f) if track else "stand",
                         position=dict(mark=mark, **({"from": prev} if walking else {}), **({"x": c["x"]} if home else {})),
                         facing_deg=c.get("facing_deg") if home else None,  # any other mark sets its own facing
                         gesture=max(g, key=lambda x: x["start"])["gesture"] if g else None)
    wk = sorted(scene.get("world_keys") or [], key=lambda k: k["start"])
    i = max((n for n, k in enumerate(wk) if k["start"] <= f), default=None)
    world = None if i is None else dict(time=wk[i]["time"], **({"from": wk[i - 1]["time"]} if i and f < wk[i]["end"] else {}))
    props = {p["target"]: _lin(p["keys"], f) for p in scene.get("props", []) if p.get("keys")}
    crowd = {k: [round(v[0], 3), round(v[1], 3)] for k, v in (crowd_at(f) if crowd_at else {}).items()}
    freezes = [[a["start"], min(a["end"], f)] for a in scene.get("crowd_actions", []) if a["action"] == "freeze" and a["start"] < f]
    shot = next((dict(id=s["id"], type=s["type"], set=s.get("set"), cam=s.get("cam")) for s in scene["shots"] if s["start"] <= f <= s["end"]), None)
    return dict(frame=f, cast=cast, time_of_day=world, props=props, crowd=crowd, crowd_freezes=freezes, shot=shot)


def entry_state(scene, start, end, track=None, crowd_at=None):
    """state at the segment's first frame, plus the state at the middle frame of every shot shown in the segment whose middle lies
    outside it (the camera is framed there)"""
    st = state_at(scene, start, track, crowd_at)
    mids = {s["id"]: state_at(scene, (s["start"] + s["end"]) // 2, track, crowd_at) for s in scene["shots"]
            if s["start"] <= end and s["end"] >= start and not start <= (s["start"] + s["end"]) // 2 <= end}
    return dict(st, **({"shot_mids": mids} if mids else {}))


def _near(keys, lo, hi, ahead=False):
    """[[frame, v]] keys inside lo..hi plus the last one before (the value held or ramped from) and, with `ahead`, the first one after (the ramp's end)"""
    ks = sorted(keys)
    before, after = [k for k in ks if k[0] < lo][-1:], [k for k in ks if k[0] > hi][:1 if ahead else 0]
    return before + [k for k in ks if lo <= k[0] <= hi] + after


def segment_key(scene, seg, extra):
    """sha256 over everything that can change frames seg.start..seg.end: the global fields, the timed entries overlapping the range widened by
    MARGIN_S, the segment's entry state, and `extra` (engine files, library assets, Blender: `engine_inputs`). Edits elsewhere leave it alone."""
    fps = scene["render"]["fps"]
    a, b = seg["start"], seg["end"]
    lo, hi = max(a - round(MARGIN_S * fps), 0), b + round(MARGIN_S * fps)
    hit = lambda s, e: s <= hi and e >= lo
    # shots shown in the segment are framed from the cast and extras at their middle frame, which may lie outside the window
    mids = [(s["start"] + s["end"]) // 2 for s in scene["shots"] if s["start"] <= b and s["end"] >= a and not lo <= (s["start"] + s["end"]) // 2 <= hi]
    mg = round(MARGIN_S * fps)
    near = lambda s, e: hit(s, e) or any(s <= m + mg and e >= m - mg for m in mids) or any(s <= y and e >= x for x, y in dep)
    # a framed shot, a floor-tightened one or a follow/orbit move is solved from where the subjects stand, move and gesture over the WHOLE shot (and at its
    # middle frame), not only inside the window: those shots' whole span counts for every timed entry they depend on
    floor = (scene.get("style") or {}).get("rules", {}).get("subject_floor")
    dep = [(s["start"] - mg, s["end"] + mg) for s in scene["shots"] if s["start"] <= b and s["end"] >= a
           and (s.get("frame") or (s.get("move") or {}).get("type") in ("follow", "orbit") or floor)]
    inw = lambda s, e: hit(s, e) or any(s <= y and e >= x for x, y in dep)
    keys_in = lambda ks, ahead: sorted({tuple(k) for x, y in [(lo, hi)] + dep for k in _near(ks, x, y, ahead)})
    reach = max([hi] + mids)
    top = max([hi] + [y for _, y in dep])
    acts = [e for e in scene.get("crowd_actions", []) if e["start"] <= reach]  # the extras' walk, yaw and idle-clock chain is history: all of it
    freezes = [(e["start"], e["end"]) for e in acts if e["action"] == "freeze"]
    # the idle clock of a frozen extra ticks once per animated frame, and place/pose cuts add frames: hash the cuts inside freeze spans
    cuts = sorted({f for e in scene.get("blocking", []) if "place" in e or "pose" in e for f in (e["frame"] - 1, e["frame"]) if any(x <= f <= y for x, y in freezes)})
    timed = dict(
        shots=[{k: v for k, v in s.items() if k not in camera.MUX_ONLY} for s in scene["shots"] if hit(s["start"], s["end"])],  # transitions and fades are mux-only
        blocking=[e for e in scene.get("blocking", []) if near(e["frame"], e.get("end", e["frame"] + (AUTO_WALK_S * fps if "walk" in e else 0)))],
        crowd_actions=acts, freeze_cuts=cuts,
        gestures=[e for e in scene.get("gestures", []) if inw(e["start"], e.get("end", e["start"]))],
        # faces as the engine holds them; an end past every window cannot show, so where it lies does not count
        faces=[dict(e, end=min(e["end"], top + e.get("ramp", 8))) for c in scene["cast"] for e in acting.held_faces(scene.get("faces", []), c["id"]) if inw(e["start"], e["end"])],
        blink_end=end if b >= (end := acting.blink_end(scene["render"]["frames"], fps)) - BLINK else None,
        # the sun, sky and ambient are keyed at the transitions only and Blender interpolates up to the next key, so the first key after the window counts too
        world_keys=[e for e in scene.get("world_keys", []) if hit(e["start"], e["end"]) or e["start"] == min([k["start"] for k in scene.get("world_keys", []) if k["start"] > hi], default=-1)],
        props=[dict(target=p["target"], keys=_near(p["keys"], lo, hi, True) if not dep else keys_in(p["keys"], True)) for p in scene.get("props", []) if p.get("keys")],
        visibility={c: _near(ks, lo, hi) if not dep else keys_in(ks, False) for c, ks in (scene.get("visibility") or {}).items()},
        env={c: e[lo:hi + 11] for c, e in scene.get("env", {}).items()})
    if dep:
        timed["env_dep"] = {c: [e[max(x, 0):y + 11] for x, y in dep] for c, e in scene.get("env", {}).items()}
    body = dict(globals={k: scene.get(k) for k in GLOBAL}, render={k: scene["render"].get(k) for k in RENDER}, range=[a, b],
                entry=seg.get("entry_state"), timed=timed, extra=extra)
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def engine_inputs(cfg):
    """the non-scene inputs of a key: engine files, library assets the episode uses, Blender version"""
    idx = library.scan()[0]
    font = library.label_font()
    return dict(engine=manifest.tree_sha256(sorted((REPO / "blender").glob("*.py")), REPO / "blender"),
                library_py=manifest.sha256(REPO / "stickman_shorts" / "library.py"),  # the index library_rt imports into Blender
                acting_py=manifest.sha256(REPO / "stickman_shorts" / "acting.py"),  # how long faces hold and when blinks stop
                walk_py=manifest.sha256(REPO / "stickman_shorts" / "walk.py"),  # the gait the engine animates and the limits it is checked against
                presets=manifest.tree_sha256(sorted(PRESETS.glob("*.json")), PRESETS),  # the engine reads characters.json and worlds.json
                font=manifest.sha256(font) if font else None,
                assets={i: manifest.dir_sha256(idx[i]["dir"]) for i in manifest.asset_ids(cfg) if i in idx},
                blender=manifest.first_line(["blender", "--version"]))


def keys_of(scene, extra):
    return {s["id"]: segment_key(scene, s, extra) for s in of(scene)}


def records_dir(cfg):
    return cfg["paths"]["build"] / "segments"


def load_record(d, sid):
    try:
        return json.loads((d / f"{sid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_record(d, seg, key, complete):
    d.mkdir(parents=True, exist_ok=True)
    rec = dict(key=key, frames=[seg["start"], seg["end"]], complete=complete,
               rendered_at=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    tmp = d / f"{seg['id']}.json.tmp"
    tmp.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, d / f"{seg['id']}.json")  # a crash never leaves half a record


def decide(rec, key, bad, force=False):
    """skip / resume / render for one segment. `rec` is the stored record (or None), `bad` the frames of its range that are missing or truncated.
    -> ("render", None): everything, old frames are not trusted | ("resume", bad frames) | ("finalize", []): all frames are fine but the record
    says incomplete (a crash after the last frame) | ("skip", [])"""
    if force or rec is None or rec.get("key") != key:
        return "render", None
    if bad:
        return "resume", sorted(bad)
    return ("skip", []) if rec.get("complete") else ("finalize", [])


def stale_ids(keys, records):
    """segment ids whose record is missing, belongs to another key, or is incomplete (mux and thumb refuse such frames)"""
    return [sid for sid, k in keys.items() if not records.get(sid) or records[sid].get("key") != k or not records[sid].get("complete")]
