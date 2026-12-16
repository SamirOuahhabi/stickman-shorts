"""Camera moves, handheld, transitions, framing by intent and composition rules (SPEC 11.9): the tables the validator, `caps` and the planner
share, the shot-field validation and the plan-time resolution of cue offsets and transition windows into frames. Pure functions, stdlib only;
nothing here knows Blender (the engine solves the framing on the built scene)."""
import re

MOVE_TYPES = ("push", "pull", "pan", "tilt", "orbit", "dolly", "follow")
EASES = ("linear", "in", "out", "in_out")
TRANSITIONS = ("cut", "dissolve", "dip", "wipe")
WIPE_DIRECTIONS = ("left", "right", "up", "down")  # the side the incoming shot enters from
FRAME_SIZES = ("wide", "medium", "close", "extreme_close")
FRAME_SIDES = ("left", "center", "right")
FRAME_ANGLES = ("eye", "low", "high")
SHOT_FIELDS = ("move", "handheld", "frame", "roll", "transition", "fade_in", "fade_out")  # the optional camera fields of an explicit shot
MOVE_KEYS = ("type", "amount", "ease", "from", "to", "subject")
HANDHELD_KEYS = ("amount", "frequency")
FRAME_KEYS = ("subjects", "size", "headroom", "lead", "side", "lens", "angle", "from", "subject_share")
TRANSITION_KEYS = ("type", "dur", "color", "direction")
FADE_KEYS = ("dur", "color")
MOVE_UNITS = dict(push="metres", pull="metres", dolly="metres", pan="degrees", tilt="degrees", orbit="degrees", follow=None)
MOVE_LIMITS = dict(push=(0, 50), pull=(0, 50), dolly=(-50, 50), pan=(-180, 180), tilt=(-80, 80), orbit=(-360, 360))
DEFAULT_EASE = "in_out"
SHOT_RULES = dict(subject_floor=0.0, level_horizon=False, extras_radius=0.0, separation=0.0, crowd_mute=0.0)  # added to shot_rules; every default is inert
SHOT_RULE_RANGES = dict(subject_floor=(0, 1), extras_radius=(0, 12), separation=(0, 1), crowd_mute=(0, 1))
SIZE_OF_TYPE = dict(wide="wide", two="wide", outro="wide", ots="medium", cu="close", react="close")  # frame size a typed shot is measured against (subject_floor)
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
PERCENT = re.compile(r"^\d+(\.\d+)?%$")
PART = re.compile(r"^([a-z0-9][a-z0-9_]{0,47})\.([A-Za-z0-9_]+)$")

# every look choice of the framing solver, and the transition and handheld defaults: `style.frame`, `style.transition`, `style.handheld`
STYLE_CAMERA = dict(
    frame=dict(share=dict(wide=0.40, medium=0.60, close=0.55, extreme_close=0.50),  # height of the framed region / frame height
               region=dict(wide=1.0, medium=0.60, close=0.40, extreme_close=0.26),  # top share of a character's height that is framed
               headroom=dict(wide=0.25, medium=0.12, close=0.12, extreme_close=0.10),  # frame height above the top of the subject / frame height
               lens=dict(wide=32, medium=40, close=55, extreme_close=75),
               side=dict(left=0.33, center=0.5, right=0.67),  # frame x of the subject's centre
               angle=dict(eye=0, low=-14, high=18),  # degrees of camera elevation above (+) or below (-) the head, seen from the subject
               nudge=dict(yaw=40, step=8, lift=0.6),  # occlusion search: max degrees of yaw, yaw step, max metres of lift
               distance=dict(min=0.6, max=40),  # metres the solver may place the camera from the subject
               facing_limit=50,  # degrees: the camera never sits further round than this from the camera side (-Y) before an occlusion nudge, which may add `nudge.yaw`
               margin=0.04),  # share of the frame the framed region keeps clear on the left, right and top
    transition=dict(dur=0.5, color="#000000", direction="left"),
    handheld=dict(frequency=0.8, position=0.01, ramp=0.5),  # Hz; metres of drift per degree of `amount`; seconds to fade the shake in
)
SIZE_TABLES = ("share", "region", "headroom", "lens")


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def part_listed(listed, part):
    """is `part` one of the part names an asset.json lists (`<n>` in a listed name stands for digits)?"""
    return any(re.fullmatch("".join(r"\d+" if tok == "<n>" else re.escape(tok) for tok in re.split(r"(<n>)", name)), part) for name in listed)


def subject_ok(v, cast_ids, set_ids, parts_of=None):
    """a cast id, `<set id>.<part>` (a part the set's library asset names; when its asset.json lists `parts` the name must be one of them) or
    `landmark.left|right` (the street's end landmarks)"""
    if not isinstance(v, str):
        return False
    m = PART.match(v)
    if v in cast_ids or v in ("landmark.left", "landmark.right"):
        return True
    listed = parts_of(m.group(1)) if m and m.group(1) in set_ids and parts_of else None
    return bool(m and m.group(1) in set_ids and (listed is None or part_listed(listed, m.group(2))))


def _time_ok(v):
    return _num(v) and v >= 0 or isinstance(v, str) and bool(PERCENT.match(v)) and float(v[:-1]) <= 100


def _unknown(p, d, valid, add):
    for k in d:
        if k not in valid:
            add(f"{p}.{k}", f"unknown field (valid: {', '.join(valid)})")


def check_shot(p, s, add, cast_ids, set_ids, parts_of=None, cams_of=None):
    """validation errors of the camera fields of one explicit shot (`add(path, message)`)"""
    ok_subject = lambda v: subject_ok(v, cast_ids, set_ids, parts_of)
    subj_msg = "must be a cast id, \"<set id>.<part>\" or landmark.left / landmark.right"

    def subj_why(v):
        """subj_msg, plus the parts the set has when the value names a known set"""
        m = PART.match(v) if isinstance(v, str) else None
        have = parts_of(m.group(1)) if m and m.group(1) in set_ids and parts_of else None
        return subj_msg + (f" (set {m.group(1)} parts: {', '.join(have) or 'none'})" if have is not None else "")
    mv = s.get("move")
    if "move" in s:
        if not isinstance(mv, dict):
            add(f"{p}.move", f"must be an object {{type, amount, ease, from, to, subject}}; types: {', '.join(MOVE_TYPES)}")
        else:
            _unknown(f"{p}.move", mv, MOVE_KEYS, add)
            t = mv.get("type")
            if t not in MOVE_TYPES:
                add(f"{p}.move.type", f"must be one of {', '.join(MOVE_TYPES)}")
            elif t == "follow":
                if "amount" in mv:
                    add(f"{p}.move.amount", "follow has no amount (the camera travels as far as the subject does)")
            elif "amount" not in mv:
                add(f"{p}.move.amount", f"required for {t} ({MOVE_UNITS[t]})")
            else:
                lo, hi = MOVE_LIMITS[t]
                if not (_num(mv["amount"]) and lo <= mv["amount"] <= hi and mv["amount"] != 0):
                    add(f"{p}.move.amount", f"must be a non-zero number of {MOVE_UNITS[t]} from {lo} to {hi}")
            if "ease" in mv and mv["ease"] not in EASES:
                add(f"{p}.move.ease", f"must be one of {', '.join(EASES)}")
            for k in ("from", "to"):
                if k in mv and not _time_ok(mv[k]):
                    add(f"{p}.move.{k}", "must be seconds into the shot (a number >= 0) or a share of the shot like \"40%\"")
            if "subject" in mv and not ok_subject(mv["subject"]):
                add(f"{p}.move.subject", subj_why(mv["subject"]))
            if "subject" in mv and t not in ("follow", "orbit"):
                add(f"{p}.move.subject", "only follow and orbit use a subject")
    hh = s.get("handheld")
    if "handheld" in s:
        if not isinstance(hh, dict):
            add(f"{p}.handheld", "must be an object {amount, frequency}")
        else:
            _unknown(f"{p}.handheld", hh, HANDHELD_KEYS, add)
            if not (_num(hh.get("amount")) and 0 <= hh["amount"] <= 5):
                add(f"{p}.handheld.amount", "required number of degrees of shake, 0 to 5 (0 = none)")
            if "frequency" in hh and not (_num(hh["frequency"]) and 0.05 <= hh["frequency"] <= 8):
                add(f"{p}.handheld.frequency", "must be a number of Hz from 0.05 to 8")
    if "roll" in s and not (_num(s["roll"]) and -45 <= s["roll"] <= 45):
        add(f"{p}.roll", "must be a number of degrees from -45 to 45 (0 = level horizon)")
    fr = s.get("frame")
    if "frame" in s:
        if not isinstance(fr, dict):
            add(f"{p}.frame", "must be an object {subjects, size, headroom, lead, side, lens, angle, from}")
        else:
            _unknown(f"{p}.frame", fr, FRAME_KEYS, add)
            if fr.get("size") not in FRAME_SIZES:
                add(f"{p}.frame.size", f"required, one of {', '.join(FRAME_SIZES)}")
            sj = fr.get("subjects")
            if "subjects" in fr and not (isinstance(sj, list) and sj and len(set(map(str, sj))) == len(sj)):
                add(f"{p}.frame.subjects", "must be a non-empty list of distinct " + subj_msg[8:])
            else:
                for i, v in enumerate(sj or ()):
                    if not ok_subject(v):
                        add(f"{p}.frame.subjects[{i}]", subj_why(v))
            for k, lo, hi in (("headroom", 0, 0.6), ("subject_share", 0.02, 1.0), ("lead", 0, 0.4)):
                if k in fr and not (_num(fr[k]) and lo <= fr[k] <= hi):
                    add(f"{p}.frame.{k}", f"must be a number from {lo} to {hi} (a share of the frame)")
            if "lens" in fr and not (_num(fr["lens"]) and 8 <= fr["lens"] <= 400):
                add(f"{p}.frame.lens", "must be a focal length in mm, 8 to 400")
            if "side" in fr and fr["side"] not in FRAME_SIDES:
                add(f"{p}.frame.side", f"must be one of {', '.join(FRAME_SIDES)}")
            if "angle" in fr and fr["angle"] not in FRAME_ANGLES:
                add(f"{p}.frame.angle", f"must be one of {', '.join(FRAME_ANGLES)}")
            if "from" in fr and not (fr["from"] == "facing" or isinstance(fr["from"], str) and re.fullmatch(r"[a-z0-9_]+", fr["from"])):
                add(f"{p}.frame.from", "must be \"facing\" or the name of a cam of the shot's set")
            elif fr.get("from", "facing") != "facing" and cams_of and fr["from"] not in cams_of(s.get("set")):
                add(f"{p}.frame.from", f"unknown cam {fr['from']!r} (cams: {', '.join(sorted(cams_of(s.get('set'))))})")
    if "transition" in s:
        tr = s["transition"]
        spec = dict(type=tr) if isinstance(tr, str) else tr
        if not isinstance(spec, dict):
            add(f"{p}.transition", f"must be one of {', '.join(TRANSITIONS)} or an object {{type, dur, color, direction}}")
        else:
            _unknown(f"{p}.transition", spec, TRANSITION_KEYS, add)
            if spec.get("type") not in TRANSITIONS:
                add(f"{p}.transition.type", f"must be one of {', '.join(TRANSITIONS)}")
            if "dur" in spec and not (_num(spec["dur"]) and 0 < spec["dur"] <= 5):
                add(f"{p}.transition.dur", "must be a number of seconds > 0 and <= 5")
            if "color" in spec and (spec.get("type") != "dip" or not (isinstance(spec["color"], str) and HEX.match(spec["color"]))):
                add(f"{p}.transition.color", "only for dip, #rrggbb")
            if "direction" in spec and (spec.get("type") != "wipe" or spec["direction"] not in WIPE_DIRECTIONS):
                add(f"{p}.transition.direction", f"only for wipe, one of {', '.join(WIPE_DIRECTIONS)}")
    for k in ("fade_in", "fade_out"):
        if k in s:
            spec = dict(dur=s[k]) if _num(s[k]) else s[k]
            if not isinstance(spec, dict):
                add(f"{p}.{k}", "must be a number of seconds or an object {dur, color}")
                continue
            _unknown(f"{p}.{k}", spec, FADE_KEYS, add)
            if not (_num(spec.get("dur")) and 0 < spec["dur"] <= 5):
                add(f"{p}.{k}.dur", "required number of seconds > 0 and <= 5")
            if "color" in spec and not (isinstance(spec["color"], str) and HEX.match(spec["color"])):
                add(f"{p}.{k}.color", "must be #rrggbb")


def check_rules(sr, add):
    """range checks of the new shot_rules (types are checked with the other shot_rules)"""
    for k, (lo, hi) in SHOT_RULE_RANGES.items():
        if k in sr and _num(sr[k]) and not lo <= sr[k] <= hi:
            add(f"shot_rules.{k}", f"must be a number from {lo} to {hi} (0 = off)")


def validate_style_group(g, v, add):
    """errors of style.frame / style.transition / style.handheld (`add(path, msg)` with the path relative to `style`)"""
    base = STYLE_CAMERA[g]
    for k in v:
        if k not in base:
            add(f"{g}.{k}", f"unknown field (valid: {', '.join(base)})")
            continue
        x, d = v[k], base[k]
        p = f"{g}.{k}"
        if isinstance(d, dict):
            if not isinstance(x, dict):
                add(p, f"must be an object of {', '.join(d)} -> number")
                continue
            for kk, xx in x.items():
                if kk not in d:
                    add(f"{p}.{kk}", f"unknown field (valid: {', '.join(d)})")
                elif not (_num(xx) and _style_range(g, k, kk, xx)):
                    add(f"{p}.{kk}", f"must be a number {_style_range_text(g, k, kk)}")
        elif isinstance(d, str) and d.startswith("#"):
            if not (isinstance(x, str) and HEX.match(x)):
                add(p, "must be #rrggbb")
        elif isinstance(d, str):
            if x not in WIPE_DIRECTIONS:
                add(p, f"must be one of {', '.join(WIPE_DIRECTIONS)}")
        elif not (_num(x) and _style_range(g, k, None, x)):
            add(p, f"must be a number {_style_range_text(g, k, None)}")


_RANGES = {("frame", "share"): (0.02, 1.0), ("frame", "region"): (0.05, 1.0), ("frame", "headroom"): (0, 0.6), ("frame", "lens"): (8, 400),
           ("frame", "side"): (0.05, 0.95), ("frame", "angle"): (-60, 60), ("frame", "nudge", "yaw"): (0, 90), ("frame", "nudge", "step"): (1, 45),
           ("frame", "nudge", "lift"): (0, 3), ("frame", "distance", "min"): (0.1, 5), ("frame", "distance", "max"): (5, 400),
           ("frame", "facing_limit", None): (0, 89), ("frame", "margin", None): (0, 0.3), ("transition", "dur", None): (0.04, 5), ("handheld", "frequency", None): (0.05, 8),
           ("handheld", "position", None): (0, 0.2), ("handheld", "ramp", None): (0, 5)}


def _range_of(g, k, kk):
    return _RANGES.get((g, k, kk)) or _RANGES.get((g, k)) or (None, None)


def _style_range(g, k, kk, x):
    lo, hi = _range_of(g, k, kk)
    return lo is None or lo <= x <= hi


def _style_range_text(g, k, kk):
    lo, hi = _range_of(g, k, kk)
    return "" if lo is None else f"from {lo} to {hi}"


# ---------------------------------------------------------------- plan-time resolution
def _offset(v, n, fps):
    """a cue offset inside a shot of n frames -> frame offset: seconds (a number) or a share of the shot (\"40%\")"""
    return round(float(v[:-1]) / 100 * n) if isinstance(v, str) else round(v * fps)


def resolve(shots, fps, cast_ids, style, warns):
    """Turn the raw camera fields the planner copied onto explicit shots (cue offsets in seconds or percent, transition seconds) into the scene.json
    form: absolute frames, defaults filled in. Transition and fade windows are clamped so none overlaps another or leaves its shot: the incoming
    shot's first frames and the outgoing shot's last frames are all that is used. Raises ValueError("<shot id>.<path>: message") on bad cue offsets.
    Fields that are absent stay absent: a shot without camera fields is untouched."""
    for s in shots:
        n = s["end"] - s["start"] + 1
        mv = s.get("move")
        if mv:
            a = _offset(mv.get("from", 0), n, fps)
            b = _offset(mv["to"], n, fps) if "to" in mv else n - 1
            if not 0 <= a < b <= n - 1:
                raise ValueError(f"{s['id']}.move: from/to must lie inside the shot ({n / fps:.2f} s) and from < to")
            s["move"] = dict(type=mv["type"], ease=mv.get("ease", DEFAULT_EASE), start=s["start"] + a, end=s["start"] + b,
                             **({"amount": mv["amount"]} if "amount" in mv else {}), **({"subject": mv["subject"]} if "subject" in mv else {}))
        if s.get("handheld"):
            hs = style["handheld"]  # the shot carries everything the shake needs, so it is not a global value
            s["handheld"] = dict(amount=s["handheld"]["amount"], frequency=s["handheld"].get("frequency", hs["frequency"]), position=hs["position"], ramp=hs["ramp"])
            if s["handheld"]["amount"] == 0:
                del s["handheld"]
        elif "handheld" in s:
            del s["handheld"]
        fr = s.get("frame")
        if fr:
            subs = fr.get("subjects") or ([s["on"]] if s.get("on") else list(cast_ids))
            if not subs:
                raise ValueError(f"{s['id']}.frame.subjects: the shot has no `on` and the cast is empty -> name the subjects")
            s["frame"] = dict(fr, subjects=subs, style=style["frame"])  # the shot carries its tables: only framed shots see a change of them
    # transition windows: [cut - h1, cut + h2) around the first frame of the incoming shot, h1 + h2 = dur frames
    prev_h2 = 0  # frames at the start of the previous shot that its own incoming window uses
    for i, s in enumerate(shots):
        n = s["end"] - s["start"] + 1
        tr = s.pop("transition", None)
        spec = dict(type=tr) if isinstance(tr, str) else tr
        if spec and spec["type"] != "cut":
            if i == 0:
                raise ValueError(f"{s['id']}.transition: the first shot has nothing to come from -> use fade_in")
            d = max(2, round(spec.get("dur", style["transition"]["dur"]) * fps))
            room1, room2 = shots[i - 1]["end"] - shots[i - 1]["start"] + 1 - prev_h2, n
            d2 = min(d, 2 * room1 + 1, 2 * room2)
            if d2 < 2:
                warns.append(f"{s['id']}: transition dropped (no room: the shots around it are too short) -> lengthen the shots or shorten the transition")
                prev_h2 = 0
            else:
                if d2 < d:
                    warns.append(f"{s['id']}: transition shortened from {d / fps:.2f} s to {d2 / fps:.2f} s to fit the shots around it")
                s["transition"] = dict(type=spec["type"], dur=d2, **({"color": spec.get("color", style["transition"]["color"])} if spec["type"] == "dip" else {}),
                                       **({"direction": spec.get("direction", style["transition"]["direction"])} if spec["type"] == "wipe" else {}))
                prev_h2 = d2 - d2 // 2
        else:
            prev_h2 = 0
        fi = s.pop("fade_in", None)
        if fi is not None:
            if i != 0:
                raise ValueError(f"{s['id']}.fade_in: only the first shot can fade in -> move it to the first shot (or use a transition)")
            spec = dict(dur=fi) if _num(fi) else fi
            d = min(max(2, round(spec["dur"] * fps)), n)
            s["fade_in"] = dict(dur=d, color=spec.get("color", style["transition"]["color"]))
            prev_h2 = d
        s["_fade_out"] = s.pop("fade_out", None)
    for i, s in enumerate(shots):
        fo = s.pop("_fade_out")
        if fo is None:
            continue
        if i != len(shots) - 1:
            raise ValueError(f"{s['id']}.fade_out: only the last shot can fade out -> move it to the last shot")
        n = s["end"] - s["start"] + 1
        spec = dict(dur=fo) if _num(fo) else fo
        used = s["transition"]["dur"] - s["transition"]["dur"] // 2 if "transition" in s else s["fade_in"]["dur"] if "fade_in" in s else 0  # frames its own incoming window takes
        d = min(max(2, round(spec["dur"] * fps)), n - used)
        if d < 2:
            warns.append(f"{s['id']}: fade_out dropped (the last shot is too short for it)")
        else:
            s["fade_out"] = dict(dur=d, color=spec.get("color", style["transition"]["color"]))
    return shots


def windows(scene):
    """the mux-time blend windows of a scene: [{kind, frame, h1, h2, spec}], `frame` = first frame of the incoming shot (or 0 / the first frame of the
    fade), h1 frames before it and h2 from it on belong to the window. Total frames never change."""
    out = []
    for s in scene["shots"]:
        if "transition" in s:
            d = s["transition"]["dur"]
            out.append(dict(kind="transition", frame=s["start"], h1=d // 2, h2=d - d // 2, spec=s["transition"]))
        if "fade_in" in s:
            out.append(dict(kind="fade_in", frame=0, h1=0, h2=s["fade_in"]["dur"], spec=s["fade_in"]))
        if "fade_out" in s:
            n = scene["render"]["frames"]
            out.append(dict(kind="fade_out", frame=n - s["fade_out"]["dur"], h1=0, h2=s["fade_out"]["dur"], spec=s["fade_out"]))
    return out


MUX_ONLY = ("transition", "fade_in", "fade_out")  # shot fields that change no frame of the render: the segment cache key leaves them out


def scene_style(cfg, shots):
    """the style values the engine needs for camera work, written to scene.json `style` only when something uses them: `frame` (the framing tables, for the subject floor; a frame
    shot carries its own copy), `rules` for the shot_rules that differ from their inert default"""
    rules = {k: cfg["shot_rules"][k] for k in ("subject_floor", "level_horizon", "separation") if cfg["shot_rules"][k] != SHOT_RULES[k]}
    out = {}
    if rules.get("subject_floor"):
        out["frame"] = cfg["style"]["frame"]
    if rules:
        out["rules"] = rules
    return out
