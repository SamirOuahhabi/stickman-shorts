"""Dev tool, not part of the default suite (needs Blender and ffmpeg): checks the segment cache keys (SPEC 11.8) against what the engine really
evaluates.

For N seeded random edits of every edit type the schema has, it asks: for every segment whose cache key did NOT change, are the engine's
evaluated-state digests (engine mode `digest`: world matrices, the camera the timeline markers select, lights, animated materials, text,
static geometry and material content; no rendering) of the sampled frames of that segment identical to the baseline's? Any difference is a
hole in the key. Edits that must change nothing (cards, caption style, grade: mux-only) must leave every key and every digest unchanged.
The opposite direction (key changed, digests identical) is reported as a statistic: over-invalidation.

Sampled frames: every STEP-th frame, plus the first and last frame of every segment and every blocking and visibility cut frame +-1, of both
the baseline and the edited scene. The baseline is digested at every frame once.

    python3 tests/fuzz_cache.py [--fixture episode|small] [--edits 60] [--seed 1] [--step 4] [--dur-scale 1] [--only a,b]
                                [--work DIR] [--drop-hole turns|crowd|mid]

`--work` defaults to a fresh temporary directory (large: clips, scenes, digests). `--dur-scale 4` makes the lines 4 times longer, which
isolates segments from each other's 2 s key window (needed to exercise the "shot middle" rule).

`--drop-hole` re-creates a known pre-fix hole in the key logic to show the digest catches it:
  turns: the video length leaks into the extras' head-turn stream (runs an engine copy with the turn stream undone),
  crowd: crowd history is hashed only inside the +-2 s window,
  mid:   shots whose middle frame lies outside the window are not followed there.
"""
import argparse
import collections
import copy
import json
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
from helpers import make_clip  # noqa: E402
from stickman_shorts import audio, config, plan, segments  # noqa: E402
from stickman_shorts.config import CliError  # noqa: E402

ENGINE = HERE.parent / "blender" / "engine.py"
FIXTURES = dict(episode=HERE / "fixtures/fuzz/episode.json", small=HERE / "fixtures/fuzz/small.json")
BASE_DURS = [3.0, 3.5, 3.0, 3.5, 3.0, 3.0]  # seconds of speech per line


# ---------------------------------------------------------------- the pipeline for one variant

def build(work, name, raw, durs):
    """write the episode and its clips, run prep and plan; -> (scene, scene path, cfg)"""
    root = work / name
    (root / "audio").mkdir(parents=True, exist_ok=True)
    (root / "episode.json").write_text(json.dumps(raw), encoding="utf-8")
    for i, d in enumerate(durs, 1):
        clip = root / "audio" / f"{i:02d}.wav"
        if not clip.exists() or getattr(build, "durs", {}).get((name, i)) != d:
            make_clip(clip, tone=d, lead=0.3, tail=0.3, freq=200 + 30 * i)
            build.durs = {**getattr(build, "durs", {}), (name, i): d}
    cfg = config.resolve(root)
    tl = audio.prep(cfg)
    scene, _ = plan.run(cfg, tl, draft=True)
    return scene, cfg["paths"]["scene"], cfg


def cut_frames(scene):
    """the first and last frame of every segment and every blocking and visibility cut +-1: where state changes abruptly"""
    n = scene["render"]["frames"]
    fs = set()
    for s in segments.of(scene):
        fs |= {s["start"], s["end"]}
    for b in scene.get("blocking", []):
        fs |= {b["frame"] + d for d in (-1, 0, 1)}
    for s in scene["shots"]:  # camera cuts
        fs |= {s[k] + d for k in ("start", "end") for d in (-1, 0, 1)}
    for ks in (scene.get("visibility") or {}).values():
        fs |= {k[0] + d for k in ks for d in (-1, 0, 1)}
    return {f for f in fs if 0 <= f < n}


def digest(scene_path, frames, out):
    """frames: sorted list of frame numbers; written as one spec: A-B 1 for a dense run, else the extra-frames form"""
    lo, hi = frames[0], frames[-1]
    dense = frames == list(range(lo, hi + 1))
    cmd = ["blender", "-b", "--factory-startup", "-P", str(ENGINE), "--", str(scene_path), "digest", f"{lo}-{hi}", "1" if dense else str(10 ** 9), str(out)]
    if not dense:
        cmd.append(",".join(map(str, frames)))
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode or not Path(out).exists():
        sys.exit(f"digest failed:\n{r.stdout[-1500:]}\n{r.stderr[-500:]}")
    return json.loads(Path(out).read_text())


def close(x, y, tol=2e-3):
    if isinstance(x, list) and isinstance(y, list):
        return len(x) == len(y) and all(close(i, j, tol) for i, j in zip(x, y))
    if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool):
        return abs(x - y) <= tol
    return x == y


def real_diff(path0, path, frames, work):
    """the digests round to 4 decimals, so a value that moved by 1e-7 can straddle a rounding step: for the frames that differ, compare the
    objects' evaluated state with a tolerance (2 mm / 0.002) and keep only the frames that differ by more; -> those frames"""
    import os
    os.environ["STICKMAN_DIGEST_OBJECTS"] = "1"
    try:
        digest(path0, frames, work / "cmp_base.json")
        digest(path, frames, work / "cmp_edit.json")
    finally:
        del os.environ["STICKMAN_DIGEST_OBJECTS"]
    b, e = (json.loads(Path(work / f"cmp_{n}.json.parts").read_text()) for n in ("base", "edit"))
    real = []
    for f in frames:
        x, y = b[str(f)], e[str(f)]
        if any(x[k] != y[k] for k in "clws") or set(x["objects"]) != set(y["objects"]) or \
                any(not close(x["objects"][o][1:], y["objects"][o][1:]) for o in x["objects"]):
            real.append(f)
    return real


# ---------------------------------------------------------------- the edits (every edit type of the schema)

def bump_cue(cue, r):
    m = re.fullmatch(r"line:(\d+)(?:\+(\d+)%)?", cue) if isinstance(cue, str) else None
    if m:
        return f"line:{m.group(1)}+{r.choice([5, 15, 30, 45, 60, 80])}%"
    return round((cue if isinstance(cue, (int, float)) else 1.0) + r.choice([-0.6, -0.3, 0.3, 0.8]), 2)


def cast_ids(raw):
    return list(raw["cast"])


def edit_line_length(raw, durs, r):
    i = r.randrange(len(durs))
    durs[i] = round(max(1.5, durs[i] + r.choice([-1.0, -0.5, 0.5, 1.0, 2.0])), 2)
    return f"line {i + 1} length -> {durs[i]} s"


def edit_line_text(raw, durs, r):
    i = r.randrange(len(raw["lines"]))
    raw["lines"][i]["text"] += " Extra."
    return f"line {i + 1} text"


def edit_speaker(raw, durs, r):
    ids = cast_ids(raw)
    i = r.choice([k for k, ln in enumerate(raw["lines"]) if ln["who"] in ids])
    others = [c for c in ids + (["narrator"] if raw.get("narrator") else []) if c != raw["lines"][i]["who"]]
    raw["lines"][i]["who"] = r.choice(others)
    return f"line {i + 1} speaker -> {raw['lines'][i]['who']}"


def edit_shot_add(raw, durs, r):
    typ = r.choice(["wide", "two", "cu", "ots", "crowd", "overhead", "landmark_wide"])
    shot = dict(at=bump_cue(f"line:{r.randint(1, 6)}", r) if r.random() < 0.7 else round(r.uniform(1, 18), 2), type=typ)
    if typ in ("cu", "ots"):
        shot["on"] = r.choice(cast_ids(raw))
    if typ == "landmark_wide":
        shot["target"] = r.choice(["landmark.left", "landmark.right"])
    raw["shots"].append(shot)
    return f"add shot {shot}"


def edit_shot_remove(raw, durs, r):
    if len(raw["shots"]) < 3:
        return None
    i = r.randrange(1, len(raw["shots"]))
    return f"remove shot {raw['shots'].pop(i)}"


def edit_shot_retime(raw, durs, r):
    i = r.randrange(1, len(raw["shots"]))
    raw["shots"][i]["at"] = bump_cue(raw["shots"][i]["at"], r)
    return f"retime shot {i} -> {raw['shots'][i]['at']}"


def edit_shot_params(raw, durs, r):
    i = r.randrange(len(raw["shots"]))
    sh = raw["shots"][i]
    k = r.choice(["lens", "fstop", "push", "cam"])
    if k == "cam" and sh.get("type") == "set":
        sh["cam"] = r.choice(["establish", "booth", "side", "window"])
    else:
        k = k if k != "cam" else "lens"
        sh[k] = r.choice([28, 35, 60]) if k == "lens" else r.choice([1.4, 4.0, 8.0]) if k == "fstop" else r.choice([-0.5, 0.5, 1.5])
    return f"shot {i} {k}"


def edit_style_shots(raw, durs, r):
    st = raw.setdefault("style", {}).setdefault("shots", {})
    k = r.choice(["preroll", "opener", "react_cap"])
    st[k] = r.choice([0.0, 0.3, 0.6]) if k == "preroll" else r.choice(["two", "overhead"]) if k == "opener" else r.choice([1.0, 3.0])
    return f"style.shots.{k}"


def edit_blocking(raw, durs, r):
    i = r.randrange(len(raw["blocking"]))
    b = raw["blocking"][i]
    what = r.choice(["dur", "at", "mark"])
    if what == "dur" and "dur" in b:
        b["dur"] = round(b["dur"] + r.choice([-0.4, 0.5, 1.0]), 2)
    elif what == "mark" and "place" in b:
        cid = next(iter(b["place"]))
        if isinstance(b["place"][cid], str) and "." in b["place"][cid]:
            st = b["place"][cid].split(".")[0]
            marks = dict(hall=["booth_front", "booth_side", "entry_a"], gate=["window", "seat_a"], street=["home"], cabin=["seat_window"]).get(st, [])
            if marks:
                b["place"][cid] = f"{st}.{r.choice(marks)}"
    else:
        b["at"] = bump_cue(b["at"], r)
    return f"blocking[{i}] {what}"


def edit_blocking_add(raw, durs, r):
    cid = r.choice(cast_ids(raw))
    raw["blocking"].append(dict(at=bump_cue(f"line:{r.randint(4, 6)}", r), walk={cid: "street.home"}, dur=1.0))
    return f"add walk for {cid}"


def edit_blocking_remove(raw, durs, r):
    if len(raw["blocking"]) < 2:
        return None
    return f"remove blocking {raw['blocking'].pop(r.randrange(len(raw['blocking'])))}"


def edit_place_null(raw, durs, r):
    cid = r.choice(cast_ids(raw))
    raw["blocking"].append(dict(at=bump_cue(f"line:{r.randint(2, 5)}", r), place={cid: None}))
    return f"hide {cid}"


def edit_pose(raw, durs, r):
    cid = r.choice(cast_ids(raw))
    raw["blocking"].append(dict(at=bump_cue(f"line:{r.randint(2, 6)}", r), pose={cid: r.choice(["sit", "stand"])}))
    return f"pose {cid}"


def edit_effect(raw, durs, r):
    es = [b for b in raw["blocking"] if "effect" in b]
    if not es:
        return None
    b = r.choice(es)
    c = r.choice(["retime", "kind", "remove", "on", "dur"])
    if c == "retime":
        b["at"] = bump_cue(b["at"], r)
    elif c == "kind":
        b["effect"] = r.choice([e for e in ("teleport_out", "teleport_in", "teleport_scan") if e != b["effect"]])
    elif c == "remove":
        raw["blocking"].remove(b)
    elif c == "on":
        others = [x for x in cast_ids(raw) if x != b["on"]]
        if not others:
            return None
        b["on"] = r.choice(others)
    else:
        b["dur"] = round(b["dur"] + r.choice([-0.3, 0.4, 0.9]), 2)
    return f"effect {c}"


def edit_mid_walk(raw, durs, r):
    """ann steps aside and back around the middle of the `two` shot in the hall (line 2 to 3+40%); the shot is framed from where she stands there,
    but she is back on her mark before the next segment's window, so only the mid-frame logic of the key can see it (use --dur-scale 4)"""
    if "hall" not in raw["world"]["sets"] or not any(s.get("type") == "two" and s.get("set") == "hall" for s in raw["shots"]):
        return None
    d = r.choice([1.0, 1.6, 2.0])
    raw["blocking"] += [dict(at="line:2+60%", walk=dict(ann="hall.booth_side"), dur=d), dict(at="line:2+80%", walk=dict(ann="hall.booth_inside"), dur=0.4)]
    return f"step aside and back across the middle of a set shot (dur {d})"


def edit_gesture(raw, durs, r):
    gs = [b for b in raw["beats"] if "gesture" in b]
    c = r.choice(["kind", "span", "add", "remove"])
    if c == "add" or not gs:
        raw["beats"].append(dict(line=r.randint(1, 6), who=r.choice(cast_ids(raw)), gesture=r.choice(["nod", "wave", "laugh", "cross_arms"]), span=[0.1, 0.5]))
    elif c == "remove":
        raw["beats"].remove(r.choice(gs))
    elif c == "kind":
        r.choice(gs)["gesture"] = r.choice(["nod", "wave", "laugh", "point", "hand_on_heart"])
    else:
        r.choice(gs)["span"] = [0.05, r.choice([0.3, 0.9])]
    return f"gesture {c}"


def edit_face(raw, durs, r):
    fs = [b for b in raw["beats"] if "face" in b]
    c = r.choice(["change", "add"])
    face = dict(brow=r.choice([-0.6, 0.0, 0.8]), eyes=r.choice([0.8, 1.0, 1.3]), smile=r.choice([-0.5, 0.4, 0.9]))
    if c == "add" or not fs:
        raw["beats"].append(dict(line=r.randint(1, 6), who=r.choice(cast_ids(raw)), face=face, span=[0.1, 0.7]))
    else:
        r.choice(fs)["face"] = face
    return f"face {c}"


def edit_character(raw, durs, r):
    """style.character: the design, the extras' colour muting, and a cast member's hair or skin colour (bean only)"""
    c = r.choice(["design", "mute", "hair"])
    ch = raw.setdefault("style", {}).setdefault("character", {})
    if c == "design":
        ch["design"] = r.choice(["classic", "bean"])
    elif c == "mute":
        ch["extras_mute"] = r.choice([0.0, 0.3, 0.8])
    else:
        raw["cast"][r.choice(cast_ids(raw))].setdefault("look", {})[r.choice(["hair_color", "skin_color"])] = r.choice(["#3b2a22", "#c9a23c", "#8d5a3b", None])
    return f"character {c}"


def edit_face_bean(raw, durs, r):
    """the bean-only face keys in a beat (on the bean design the face moves; on classic the keys are ignored), sometimes with the design switched on"""
    if r.random() < 0.5:
        raw.setdefault("style", {}).setdefault("character", {})["design"] = "bean"
    keys = dict(gaze_x=r.choice([-1, 0.5]), gaze_y=r.choice([-0.5, 0.8]), brow_l=r.choice([-0.6, 0.9]), tilt_r=r.choice([-0.7, 0.7]), lid=r.choice([0.2, 0.6]),
                lid_r=r.choice([0.0, 1.0]), shut_l=r.choice([0.0, 1.0]), happy=r.choice([0.0, 1.0]), mouth_open=r.choice([0.3, 1.0]), mouth_round=r.choice([0.0, 0.8]), mouth_smile=r.choice([-0.8, 0.8]), mouth_skew=r.choice([-0.7, 0.7]))
    face = {k: keys[k] for k in r.sample(sorted(keys), r.randint(1, 4))}
    fs = [b for b in raw["beats"] if "face" in b]
    if fs and r.random() < 0.5:
        r.choice(fs)["face"] = face
        return "face keys change"
    raw["beats"].append(dict(line=r.randint(1, 6), who=r.choice(cast_ids(raw)), face=face, span=[0.1, 0.7]))
    return "face keys add"


def edit_narrator_beat(raw, durs, r):
    nl = [i + 1 for i, ln in enumerate(raw["lines"]) if ln["who"] == "narrator"]
    if not nl:
        return None
    line, kind = r.choice(nl), r.choice(["gesture", "face", "world", "scale"])
    b = dict(line=line, span=[0.1, 0.8])
    if kind == "gesture":
        b.update(who=r.choice(cast_ids(raw)), gesture=r.choice(["nod", "wave", "laugh"]))
    elif kind == "face":
        b.update(who=r.choice(cast_ids(raw)), face=dict(brow=0.5, eyes=1.2, smile=0.6))
    elif kind == "world":
        b.update(world=dict(time=r.choice(["dusk", "overcast"])), span=[0.0, 1.0])
    else:
        b.update(target=r.choice(["landmark.left", "landmark.right"]), scale=[1.0, 1.7])
    raw["beats"].append(b)
    return f"narrator-line beat {kind} on line {line}"


def edit_crowd_beat(raw, durs, r):
    cs = [b for b in raw["beats"] if "crowd" in b]
    if not cs:
        return None
    c = r.choice(["action", "share", "toward", "line", "add", "remove"])
    ids = cast_ids(raw)
    if c == "add":
        raw["beats"].append(dict(line=r.randint(1, 6), crowd=r.choice(["cheer", "look", "freeze", "gather", "nod", "shrug", "laugh", "point"]),
                                 toward=r.choice(ids), share=r.choice([0.3, 0.6, 1.0]), span=[0.1, 0.8]))
    elif c == "remove":
        raw["beats"].remove(r.choice(cs))
    else:
        b = r.choice(cs)
        if c == "action":
            b["crowd"] = r.choice(["cheer", "look", "freeze", "gather", "nod", "shrug"])
            b.setdefault("toward", ids[0])
        elif c == "share":
            b["share"] = r.choice([0.2, 0.5, 0.8, 1.0])
        elif c == "toward":
            b["toward"] = r.choice(ids)
        else:
            b["line"] = r.randint(1, 6)
    return f"crowd beat {c}"


def edit_props(raw, durs, r):
    ps = [b for b in raw["beats"] if "target" in b]
    if ps and r.random() < 0.7:
        r.choice(ps)["scale"] = [0.6, r.choice([1.2, 2.0, 0.8])]
    else:
        raw["beats"].append(dict(line=r.randint(1, 6), target=r.choice(["landmark.left", "landmark.right"]), scale=[1.0, 1.5], span=[0.1, 0.8]))
    return "props scale beat"


def edit_world_beat(raw, durs, r):
    ws = [b for b in raw["beats"] if "world" in b]
    if ws and r.random() < 0.6:
        r.choice(ws)["world"]["time"] = r.choice(["golden", "overcast", "dusk"])
    else:
        raw["beats"].append(dict(line=r.randint(1, 6), world=dict(time=r.choice(["golden", "overcast"])), span=[0.0, 1.0]))
    return "world time beat"


def edit_world_global(raw, durs, r):
    c = r.choice(["time", "landmark", "palette"])
    if c == "time":
        raw["world"]["time"] = r.choice(["golden", "dusk", "overcast"])
    elif c == "landmark":
        raw["world"]["landmarks"] = dict(left=dict(kind=r.choice(["shop", "school", "bank"]), label="X"))
    else:
        raw["world"]["palette"] = dict(grass="#4f8f4a")
    return f"world {c}"


def edit_set_params(raw, durs, r):
    name = r.choice(list(raw["world"]["sets"]))
    st = raw["world"]["sets"][name]
    if st["use"] == "teleporter_hall":
        st.setdefault("params", {})[r.choice(["label", "backdrop"])] = r.choice(["PORT", "civic", "tower", "school"])
        if st["params"].get("backdrop") == "PORT" or st["params"].get("label") in ("civic", "tower", "school"):
            return None
    elif st["use"] == "airport_gate":
        st.setdefault("params", {})["board_rows"] = r.choice(["A  1H  GO|B  2H  WAIT", "X  9H  LATE"])
    else:
        return None
    return f"set {name} params"


def edit_crowd_global(raw, durs, r):
    if "crowd" not in raw["world"]:
        return None
    if r.random() < 0.5:
        raw["world"]["crowd"]["count"] = r.choice([4, 6, 10])
    else:
        raw["world"]["crowd"]["seed"] = r.randint(6, 40)
    return "crowd count/seed"


def edit_preset(raw, durs, r):
    cid = r.choice(cast_ids(raw))
    raw["cast"][cid]["preset"] = r.choice(["red-coat-bun", "teal-hoodie", "olive-bomber-cap"])
    return f"cast preset {cid}"


def edit_look_x(raw, durs, r):
    cid = r.choice(cast_ids(raw))
    c = r.choice(["x", "turn", "look"])
    if c == "look":
        raw["cast"][cid]["look"] = dict(top_color=r.choice(["#aa3333", "#3355aa"]))
    else:
        raw["cast"][cid][c] = r.choice([-1.2, 0.2]) if c == "x" else r.choice([10, 45])
    return f"cast {c}"


def edit_style(raw, durs, r):
    raw.setdefault("style", {}).setdefault("acting", {})[r.choice(["talk_arms", "talk_body", "listen_nod"])] = r.choice([0.0, 0.5, 1.5])
    return "style.acting"


def edit_acting(raw, durs, r):
    raw["cast"][r.choice(cast_ids(raw))].setdefault("acting", {})["blink_interval"] = r.choice([[1.0, 2.0], [3.0, 6.0]])
    return "cast acting blink_interval"


def edit_seed(raw, durs, r):
    raw["seed"] = r.randint(5, 50)
    return f"seed {raw['seed']}"


def edit_segments(raw, durs, r):
    raw["segments"][r.randrange(1, len(raw["segments"]))]["at"] = bump_cue(raw["segments"][1]["at"], r)
    return "move a segment start"


def edit_cards(raw, durs, r):
    raw.setdefault("cards", []).append(dict(at=f"line:{r.randint(2, 5)}", style=r.choice(["stamp", "banner", "counter"]), text="CARD", dur=1.5,
                                           **({"from": 0, "to": 9} if False else {})))
    return "add a card"


def edit_captions(raw, durs, r):
    c = r.choice(["style", "grade", "colors"])
    if c == "style":
        raw.setdefault("captions", {})["style"] = r.choice(["clean", "karaoke"])
    elif c == "grade":
        raw["grade"] = dict(preset=r.choice(["clean", "punchy"]))
    else:
        raw.setdefault("captions", {})["colors"] = {cast_ids(raw)[0]: "#ff00ff"}
    return f"captions/grade {c}"


def edit_move(raw, durs, r):
    sh = r.choice(raw["shots"])
    typ = r.choice(["push", "pull", "pan", "tilt", "orbit", "dolly", "follow"])
    amount = dict(push=r.choice([0.5, 1.5]), pull=r.choice([0.5, 1.0]), pan=r.choice([-12, 8]), tilt=r.choice([-5, 6]), orbit=r.choice([-30, 45]), dolly=r.choice([-0.8, 0.6]))
    sh["move"] = dict(type=typ, ease=r.choice(["linear", "in", "out", "in_out"]), **({"amount": amount[typ]} if typ != "follow" else {}),
                      **({"subject": "ann"} if typ in ("follow", "orbit") and r.random() < 0.5 else {}), **({"from": r.choice([0.0, 0.3]), "to": r.choice([1.0, "90%"])} if r.random() < 0.4 else {}))
    return f"move {sh['move']} on {sh['at']}"


def edit_handheld(raw, durs, r):
    sh = r.choice(raw["shots"])
    k = r.choice(["handheld", "roll"])
    sh[k] = dict(amount=r.choice([0.2, 0.5]), frequency=r.choice([0.6, 1.4])) if k == "handheld" else r.choice([-4, 3])
    return f"{k} on {sh['at']}"


def edit_frame(raw, durs, r):
    sh = r.choice(raw["shots"])
    sh["frame"] = dict(subjects=["ann"], size=r.choice(["wide", "medium", "close", "extreme_close"]), side=r.choice(["left", "center", "right"]),
                       **({"headroom": r.choice([0.05, 0.2])} if r.random() < 0.4 else {}), **({"lead": 0.1} if r.random() < 0.3 else {}),
                       **({"angle": r.choice(["low", "high"])} if r.random() < 0.3 else {}))
    return f"frame {sh['frame']} on {sh['at']}"


def edit_camera_rules(raw, durs, r):
    k = r.choice(["subject_floor", "level_horizon", "separation", "extras_radius", "crowd_mute"])
    raw.setdefault("shot_rules", {})[k] = True if k == "level_horizon" else r.choice([0.4, 0.9]) if k != "extras_radius" else r.choice([2.5, 4.0])
    if k == "level_horizon":  # only differs from the default when a shot is rolled
        r.choice(raw["shots"])["roll"] = 3
    return f"shot_rules.{k}"


def edit_frame_style(raw, durs, r):
    sh = r.choice(raw["shots"])
    sh["frame"] = dict(subjects=["ann"], size="medium")
    raw.setdefault("style", {})["frame"] = dict(share=dict(medium=r.choice([0.4, 0.7])), headroom=dict(medium=r.choice([0.05, 0.2])))
    return f"style.frame on {sh['at']}"


def edit_transition(raw, durs, r):
    sh = raw["shots"]
    i = r.randrange(1, len(sh))
    sh[i]["transition"] = r.choice(["dissolve", dict(type="dip", dur=0.3, color="#202020"), dict(type="wipe", dur=0.4, direction=r.choice(["left", "up"]))])
    if r.random() < 0.5:
        sh[0]["fade_in"] = r.choice([0.3, 0.6])
    if r.random() < 0.5:
        sh[-1]["fade_out"] = 0.4
    return "transition/fade (mux-only)"


NEUTRAL = {"edit_cards", "edit_captions", "edit_line_text", "edit_transition"}  # mux-only: no key and no digest may change (line text only while no cue or duration moves: checked per edit)
EDITS = [edit_line_length, edit_line_text, edit_speaker, edit_shot_add, edit_shot_remove, edit_shot_retime, edit_shot_params, edit_style_shots, edit_blocking,
         edit_blocking_add, edit_blocking_remove, edit_place_null, edit_pose, edit_effect, edit_mid_walk, edit_gesture, edit_face, edit_narrator_beat,
         edit_crowd_beat, edit_props, edit_world_beat, edit_world_global, edit_set_params, edit_crowd_global, edit_preset, edit_look_x, edit_style,
         edit_acting, edit_seed, edit_segments, edit_cards, edit_captions, edit_move, edit_handheld, edit_frame, edit_camera_rules, edit_frame_style, edit_transition,
         edit_character, edit_face_bean]


# ---------------------------------------------------------------- the check

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", choices=list(FIXTURES), default="episode")
    ap.add_argument("--edits", type=int, default=60)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--step", type=int, default=4, help="digest every STEP-th frame (plus the cut and segment edge frames)")
    ap.add_argument("--dur-scale", type=float, default=1.0, help="scale the speech durations")
    ap.add_argument("--only", help="comma-separated edit function names to restrict to (e.g. edit_blocking,edit_line_length)")
    ap.add_argument("--work", help="work folder (default: a fresh temporary directory)")
    ap.add_argument("--drop-hole", choices=["turns", "crowd", "mid"])
    a = ap.parse_args()
    work = Path(a.work) if a.work else Path(tempfile.mkdtemp(prefix="stickman-fuzz-"))
    work.mkdir(parents=True, exist_ok=True)
    print(f"work folder: {work}", flush=True)
    if a.drop_hole:
        drop_hole(a.drop_hole, work)
    durs0 = [round(d * a.dur_scale, 2) for d in BASE_DURS]
    base_raw = json.loads(FIXTURES[a.fixture].read_text())
    scene0, path0, cfg0 = build(work, "base", base_raw, durs0)
    extra = segments.engine_inputs(cfg0)
    n0 = scene0["render"]["frames"]
    base_keys = segments.keys_of(scene0, extra)
    base_dig = digest(path0, list(range(n0)), work / "base.digest.json")
    base_cuts = cut_frames(scene0)
    base_ranges = {s["id"]: (s["start"], s["end"]) for s in segments.of(scene0)}
    print(f"baseline ({a.fixture}): {n0} frames, every frame digested, segments {[(k, *v) for k, v in base_ranges.items()]}", flush=True)
    r = random.Random(a.seed)
    stats = collections.defaultdict(collections.Counter)
    holes, done, tries = [], 0, 0
    pool = [f for f in EDITS if not a.only or f.__name__ in a.only.split(",")]
    order = pool * (a.edits // len(pool) + 1)
    r.shuffle(order)
    while done < a.edits and tries < a.edits * 6:
        tries += 1
        fn = order[(tries - 1) % len(order)]
        raw, durs = copy.deepcopy(base_raw), list(durs0)
        try:
            desc = fn(raw, durs, r)
        except (IndexError, KeyError, ValueError, TypeError):
            desc = None  # the edit does not apply to this fixture
        if desc is None or config.validate(raw):
            continue
        try:
            scene, path, _ = build(work, "edit", raw, durs)
        except CliError:
            continue
        keys = segments.keys_of(scene, extra)
        n = scene["render"]["frames"]
        sample = sorted({f for f in set(range(0, n, a.step)) | cut_frames(scene) | base_cuts if f < n and f < n0})
        dig = digest(path, sample, work / "edit.digest.json")
        ranges = {s["id"]: (s["start"], s["end"]) for s in segments.of(scene)}
        row = dict(edit=fn.__name__, desc=desc, same_key=[], hole=[], over=[], changed=[], neutral=[])
        # a text edit is neutral only if the audio duration and every cue resolved from it are unchanged: assert that, do not assume it
        timing = lambda sc: (sc["render"]["frames"], [(x["start"], x["end"]) for x in sc["shots"]], [x["frame"] for x in sc.get("blocking", [])],
                             [(x["start"], x["end"]) for x in sc.get("crowd_actions", [])])
        neutral = fn.__name__ in NEUTRAL and (fn.__name__ != "edit_line_text" or timing(scene) == timing(scene0))
        if fn.__name__ in NEUTRAL and not neutral:
            print("  (text edit moved a cue or duration: not treated as neutral)")
        for sid, (lo, hi) in ranges.items():
            if sid not in base_keys or base_ranges[sid] != (lo, hi):
                continue
            frames = [f for f in range(lo, hi + 1) if str(f) in dig and str(f) in base_dig]
            differs = [f for f in frames if dig[str(f)] != base_dig[str(f)]]
            if differs:  # a hash differs: real, or a value straddling a rounding step?
                differs = real_diff(path0, path, differs, work)
            if neutral and (keys[sid] != base_keys[sid] or differs):
                row["neutral"].append((sid, "key" if keys[sid] != base_keys[sid] else "digest"))
            if keys[sid] == base_keys[sid]:
                row["same_key"].append(sid)
                if differs:
                    row["hole"].append((sid, differs[0], len(differs)))
            elif frames:
                row["changed"].append(sid)
                if not differs:
                    row["over"].append(sid)
        done += 1
        c = stats[fn.__name__]
        c["edits"] += 1
        c["same_key_segments"] += len(row["same_key"])
        c["holes"] += len(row["hole"]) + len(row["neutral"])
        c["changed"] += len(row["changed"])
        c["over"] += len(row["over"]) if not neutral else 0
        if row["hole"] or row["neutral"]:
            holes.append(row)
            (work / f"hole_{done:03d}.json").write_text(json.dumps(raw, indent=1))
        print(f"[{done}/{a.edits}] {fn.__name__}: {desc} | same-key segs {row['same_key']} | HOLES {row['hole']} | NEUTRAL-VIOLATIONS {row['neutral']} | "
              f"over-invalidated {row['over']}", flush=True)
    tot = collections.Counter()
    for v in stats.values():
        tot.update(v)
    print("\nper edit type (edits, unchanged-key segments checked, holes, changed-key segments, of which digest identical = over-invalidated):")
    for k, v in sorted(stats.items()):
        print(f"  {k:<22}{v['edits']:>3}{v['same_key_segments']:>5}{v['holes']:>5}{v['changed']:>5}{v['over']:>5}")
    print(f"total: {tot['edits']} edits, {tot['same_key_segments']} unchanged-key segment checks, {tot['holes']} HOLES; "
          f"{tot['changed']} changed-key segments compared, {tot['over']} of them with identical digests (over-invalidation)")
    for row in holes:
        print("HOLE:", row["edit"], row["desc"], row["hole"], row["neutral"])
    return 1 if holes else 0


def drop_hole(name, work):
    """re-create a pre-fix hole: `turns` runs an engine copy whose extras draw head turns from the blink stream again (video length leaks into
    them); `crowd` and `mid` weaken segment_key to what it hashed before the fixes"""
    global ENGINE
    if name == "turns":
        alt = work / "prefix"
        (alt / "blender").mkdir(parents=True, exist_ok=True)
        for link in ("presets", "library", "stickman_shorts"):
            if not (alt / link).exists():
                (alt / link).symlink_to(HERE.parent / link)
        eng = (HERE.parent / "blender/engine.py").read_text().replace('bool(scene.get("segments"))', "False")
        (alt / "blender/engine.py").write_text(eng)
        (alt / "blender/library_rt.py").write_text((HERE.parent / "blender/library_rt.py").read_text())
        ENGINE = alt / "blender/engine.py"
        return
    orig = segments.segment_key

    def weak(scene, seg, extra):
        sc = copy.deepcopy(scene)
        entry = dict(seg.get("entry_state") or {})
        if name == "crowd":  # crowd actions only inside the window, no freeze cuts
            m = round(segments.MARGIN_S * sc["render"]["fps"])
            lo, hi = max(seg["start"] - m, 0), seg["end"] + m
            sc["crowd_actions"] = [e for e in sc.get("crowd_actions", []) if e["start"] <= hi and e["end"] >= lo]
        else:  # mid: shots are not followed to their middle frame
            entry.pop("shot_mids", None)
            sc["shots"] = [dict(s, start=max(s["start"], seg["start"]), end=min(s["end"], seg["end"])) if s["start"] <= seg["end"] and s["end"] >= seg["start"] else s
                           for s in sc["shots"]]
        return orig(sc, dict(seg, entry_state=entry), extra)
    segments.segment_key = weak


if __name__ == "__main__":
    sys.exit(main())
