"""Load, validate and resolve episode.json (merge presets and defaults, resolve paths)."""
import copy
import json
import re
import shlex
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PRESETS = REPO / "presets"

FORMATS = {"vertical": (1080, 1920), "horizontal": (1920, 1080), "square": (1080, 1080)}
TIMES = ("afternoon", "golden", "dusk", "overcast")
KINDS = ("hospital", "civic", "tower", "school", "shop")
KIND_COLORS = {"hospital": "#3f78c8", "civic": "#c3c6cf", "tower": "#5d8fb8", "school": "#b5654a", "shop": "#e0a040"}
GESTURES = ("raise_arm", "point", "shrug", "hand_on_heart", "cross_arms", "wave", "laugh", "nod")
SHOT_TYPES = ("wide", "two", "ots", "cu", "react", "landmark", "landmark_wide", "outro")
AMBIENCE = ("park", "street", "none")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
KEYS = dict(world=("preset", "time", "landmarks", "palette"), grade=("preset",), cast=("name", "preset", "look", "voice", "x", "turn"),
            voice=("voice_id", "label", "model"), line=("who", "text", "gap_after", "audio"),
            beat=("line", "span", "gesture", "face", "target", "scale", "who"),
            shot=("at", "type", "on", "target", "lens", "fstop"), landmark=("kind", "label", "color"))
q = shlex.quote  # for paths inside suggested commands

DEFAULT_LOOK = dict(top="hoodie", top_color="#d9503f", accent=None, bottom="pants", bottom_color="#2c3346",
                    shoes="#f1ede6", hat="none", hat_color="#f1e9d6", hair="none", scarf=None, glasses=False,
                    build=1.0, height=1.0, face_scale=1.45)
LOOK_ENUMS = dict(top=("hoodie", "coat", "jacket", "tee"), bottom=("pants", "shorts", "skirt"),
                  hat=("none", "cap", "beanie", "headband", "beret"), hair=("none", "bun", "ponytail"))
LOOK_COLORS = ("top_color", "accent", "bottom_color", "shoes", "hat_color")
LOOK_RANGES = dict(build=(0.85, 1.2), height=(0.9, 1.1), face_scale=(1.0, 1.8))
DEFAULTS = dict(
    fps=24, seed=3, format="vertical", shots="auto",
    shot_rules=dict(max_len=5.0, min_len=1.6, establishing=1.6, outro=1.4, reactions=True),
    captions=dict(style="pop", max_words=4, max_chars=20, uppercase=True, title=True, colors={}),
    audio=dict(lead=0.6, gap=0.35, tail=1.2, ambience="park", ambience_db=-34, music=None, music_db=-20, duck=True, lufs=-14),
    grade=dict(preset="warm-film"), render=dict(quality="final", samples=24),
)
CAST_COLORS = ("#ffffff", "#ffe27a", "#9fe8ff")
TOP_KEYS = ("title", "slug", "format", "fps", "seed", "world", "cast", "lines", "beats", "shots", "shot_rules",
            "captions", "audio", "grade", "render")


class CliError(Exception):
    """code 2 = config/validation problem, 1 = runtime failure."""

    def __init__(self, msg, code=2):
        super().__init__(msg)
        self.code = code


def preset_file(name):
    return json.loads((PRESETS / f"{name}.json").read_text(encoding="utf-8"))


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:64].strip("-") or "episode"


def episode_path(root):
    return Path(root) / "episode.json"


def load_raw(root):
    p = episode_path(root)
    if not p.exists():
        raise CliError(f"{p} not found -> run: stickman new {q(str(root))}")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise CliError(f"{p}: invalid JSON ({e}) -> fix the file, or edit with: stickman set {q(str(root))} <path>=<value>")


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate(raw):
    """Return a list of 'field.path: message' strings (empty = valid)."""
    errs = []
    add = lambda path, msg: errs.append(f"{path}: {msg}")
    if not isinstance(raw, dict):
        return ["(root): episode.json must be an object"]
    chars, worlds, styles = preset_file("characters"), preset_file("worlds"), preset_file("styles")
    for k in raw:
        if k not in TOP_KEYS:
            add(k, f"unknown field (valid: {', '.join(TOP_KEYS)})")
    if not isinstance(raw.get("title"), str) or not raw["title"].strip():
        add("title", "required non-empty string")
    if raw.get("format", "vertical") not in FORMATS:
        add("format", f"must be one of {', '.join(FORMATS)}")
    fps = raw.get("fps", 24)
    if not isinstance(fps, int) or isinstance(fps, bool) or not 12 <= fps <= 60 or 24000 % fps:
        add("fps", "must be an integer from 12 to 60 that divides 24000 (e.g. 24, 25, 30, 60)")
    if raw.get("slug") is not None and not (isinstance(raw["slug"], str) and SLUG.match(raw["slug"])):
        add("slug", "must match [a-z0-9][a-z0-9_-]{0,63} (lowercase letters, digits, - and _)")
    if not isinstance(raw.get("seed", 3), int):
        add("seed", "must be an integer")
    for sect in ("shot_rules", "captions", "audio", "grade", "render", "world"):
        if sect in raw and not isinstance(raw[sect], dict):
            add(sect, "must be an object")
    for sect in ("shot_rules", "captions", "audio", "render"):
        for k, v in raw.get(sect, {}).items() if isinstance(raw.get(sect), dict) else ():
            if k not in DEFAULTS[sect]:
                add(f"{sect}.{k}", f"unknown field (valid: {', '.join(DEFAULTS[sect])})")
            elif isinstance(DEFAULTS[sect][k], bool) and not isinstance(v, bool):
                add(f"{sect}.{k}", "must be true or false")
            elif _num(DEFAULTS[sect][k]) and not _num(v):
                add(f"{sect}.{k}", "must be a number")
    sr, au, rd, cp = (raw.get(k) if isinstance(raw.get(k), dict) else {} for k in ("shot_rules", "audio", "render", "captions"))
    pos = lambda d, k: _num(d.get(k)) and d[k] > 0
    for k in ("min_len", "max_len"):
        if k in sr and _num(sr[k]) and sr[k] <= 0:
            add(f"shot_rules.{k}", "must be > 0")
    for k in ("establishing", "outro"):
        if k in sr and _num(sr[k]) and sr[k] < (0.1 if k == "outro" else 0):
            add(f"shot_rules.{k}", "must be >= 0.1" if k == "outro" else "must be >= 0")
    eff = {k: sr.get(k, DEFAULTS["shot_rules"][k]) for k in ("min_len", "max_len")}
    if all(_num(v) and v > 0 for v in eff.values()) and eff["min_len"] > eff["max_len"]:
        add("shot_rules.min_len", "must be <= max_len")
    if "samples" in rd and not (isinstance(rd["samples"], int) and not isinstance(rd["samples"], bool) and rd["samples"] >= 1):
        add("render.samples", "must be an integer >= 1")
    for k in ("lead", "gap", "tail"):
        if k in au and _num(au[k]) and au[k] < 0:
            add(f"audio.{k}", "must be >= 0")
    for k in ("max_words", "max_chars"):
        if k in cp and not (isinstance(cp[k], int) and not isinstance(cp[k], bool) and cp[k] >= 1):
            add(f"captions.{k}", "must be an integer >= 1")
    amb = raw.get("audio", {}).get("ambience", "park") if isinstance(raw.get("audio"), dict) else "park"
    if amb not in AMBIENCE:
        add("audio.ambience", f"must be one of {', '.join(AMBIENCE)}")
    if isinstance(raw.get("captions"), dict):
        cs = raw["captions"].get("style", "pop")
        if cs not in styles["captions"]:
            add("captions.style", f"unknown style \"{cs}\" (valid: {', '.join(styles['captions'])})")
        cols = raw["captions"].get("colors", {})
        if not isinstance(cols, dict):
            add("captions.colors", "must be an object of cast id -> #rrggbb")
        else:
            for cid, v in cols.items():
                if not (isinstance(v, str) and HEX.match(v)):
                    add(f"captions.colors.{cid}", "must be #rrggbb")
                elif isinstance(raw.get("cast"), dict) and cid not in raw["cast"]:
                    add(f"captions.colors.{cid}", f"unknown cast id \"{cid}\"")
    for k in (raw.get("grade") if isinstance(raw.get("grade"), dict) else {}):
        if k not in KEYS["grade"]:
            add(f"grade.{k}", "unknown field (valid: preset)")
    if isinstance(raw.get("grade"), dict) and raw["grade"].get("preset", "warm-film") not in styles["grades"]:
        add("grade.preset", f"unknown grade (valid: {', '.join(styles['grades'])})")
    if isinstance(raw.get("render"), dict) and raw["render"].get("quality", "final") not in ("final", "draft"):
        add("render.quality", "must be final or draft")

    w = raw.get("world", {}) if isinstance(raw.get("world"), dict) else {}
    wp = w.get("preset", "suburb")
    if wp not in worlds:
        add("world.preset", f"unknown world \"{wp}\" (valid: {', '.join(worlds)})")
    elif w.get("time", "afternoon") not in worlds[wp]["times"]:
        add("world.time", f"unknown time \"{w.get('time')}\" (valid: {', '.join(worlds[wp]['times'])})")
    for k in w:
        if k not in KEYS["world"]:
            add(f"world.{k}", f"unknown field (valid: {', '.join(KEYS['world'])})")
    if isinstance(w.get("palette", {}), dict) and wp in worlds:
        for k, v in w.get("palette", {}).items():
            ok = HEX.match(v) if isinstance(v, str) else isinstance(v, list) and v and all(isinstance(c, str) and HEX.match(c) for c in v)
            if k not in worlds[wp]["palette"]:
                add(f"world.palette.{k}", f"unknown field (valid: {', '.join(worlds[wp]['palette'])})")
            elif not ok or isinstance(v, list) != isinstance(worlds[wp]["palette"][k], list):
                add(f"world.palette.{k}", "must be #rrggbb" + (" (or a list of them)" if isinstance(worlds[wp]["palette"][k], list) else ""))
    elif "palette" in w:
        add("world.palette", "must be an object")
    for side, lm in (w.get("landmarks") or {}).items():
        if side not in ("left", "right") or not isinstance(lm, dict):
            add(f"world.landmarks.{side}", "must be left or right, each an object {kind, label}")
            continue
        for k in lm:
            if k not in KEYS["landmark"]:
                add(f"world.landmarks.{side}.{k}", f"unknown field (valid: {', '.join(KEYS['landmark'])})")
        if lm.get("kind") not in KINDS:
            add(f"world.landmarks.{side}.kind", f"must be one of {', '.join(KINDS)}")
        if not isinstance(lm.get("label", ""), str):
            add(f"world.landmarks.{side}.label", "must be a string")
        if "color" in lm and not (isinstance(lm["color"], str) and HEX.match(lm["color"])):
            add(f"world.landmarks.{side}.color", "must be #rrggbb")

    cast = raw.get("cast")
    ids = []
    if not isinstance(cast, dict) or not 1 <= len(cast) <= 3:
        add("cast", "required object with 1 to 3 characters")
    else:
        ids = list(cast)
        for cid, c in cast.items():
            p = f"cast.{cid}"
            if not isinstance(c, dict):
                add(p, "must be an object")
                continue
            for k in c:
                if k not in KEYS["cast"]:
                    add(f"{p}.{k}", f"unknown field (valid: {', '.join(KEYS['cast'])})")
            if c.get("preset", next(iter(chars))) not in chars:
                add(f"{p}.preset", f"unknown preset \"{c.get('preset')}\" -> run: stickman presets characters")
            for k in ("x", "turn"):
                if k in c and not _num(c[k]):
                    add(f"{p}.{k}", "must be a number")
            look = c.get("look", {})
            if not isinstance(look, dict):
                add(f"{p}.look", "must be an object")
                look = {}
            for k, v in look.items():
                if k not in DEFAULT_LOOK:
                    add(f"{p}.look.{k}", f"unknown field (valid: {', '.join(DEFAULT_LOOK)})")
                elif k in LOOK_ENUMS and v not in LOOK_ENUMS[k]:
                    add(f"{p}.look.{k}", f"must be one of {', '.join(LOOK_ENUMS[k])}")
                elif (k in LOOK_COLORS or k == "scarf") and not (isinstance(v, str) and HEX.match(v)) and not (k in ("scarf", "accent") and v is None):
                    add(f"{p}.look.{k}", "must be #rrggbb" + (" or null" if k in ("scarf", "accent") else ""))
                elif k == "glasses" and not isinstance(v, bool):
                    add(f"{p}.look.{k}", "must be true or false")
                elif k in LOOK_RANGES and not (_num(v) and LOOK_RANGES[k][0] <= v <= LOOK_RANGES[k][1]):
                    add(f"{p}.look.{k}", f"must be a number {LOOK_RANGES[k][0]} to {LOOK_RANGES[k][1]}")
            v = c.get("voice")
            if v is not None and not (isinstance(v, dict) and isinstance(v.get("voice_id"), str) and v["voice_id"]):
                add(f"{p}.voice", "must be an object with a voice_id string")
            elif isinstance(v, dict):
                for k in v:
                    if k not in KEYS["voice"]:
                        add(f"{p}.voice.{k}", f"unknown field (valid: {', '.join(KEYS['voice'])})")

    lines = raw.get("lines")
    nl = 0
    if not isinstance(lines, list) or not lines:
        add("lines", "required non-empty list")
    else:
        nl = len(lines)
        for i, ln in enumerate(lines):
            p = f"lines[{i}]"
            if not isinstance(ln, dict):
                add(p, "must be an object {who, text}")
                continue
            if ln.get("who") not in ids:
                add(f"{p}.who", f"unknown cast id \"{ln.get('who')}\" (line {i + 1}; cast: {', '.join(ids)})")
            if not isinstance(ln.get("text"), str) or not re.sub(r"\[[^\]]*\]", "", ln["text"]).strip():
                add(f"{p}.text", "required string with spoken words (not only [directions])")
            if "gap_after" in ln and not (_num(ln["gap_after"]) and ln["gap_after"] >= 0):
                add(f"{p}.gap_after", "must be a number >= 0")
            for k in ln:
                if k not in KEYS["line"]:
                    add(f"{p}.{k}", f"unknown field (valid: {', '.join(KEYS['line'])})")
            if "audio" in ln and not (isinstance(ln["audio"], str) and ln["audio"] and not Path(ln["audio"]).is_absolute()
                                      and ".." not in Path(ln["audio"]).parts):
                add(f"{p}.audio", "must be a relative path inside the episode folder (no .. or absolute paths)")

    beats = raw.get("beats", [])
    if not isinstance(beats, list):
        add("beats", "must be a list")
        beats = []
    for i, b in enumerate(beats):
        p = f"beats[{i}]"
        if not isinstance(b, dict):
            add(p, "must be an object")
            continue
        if not isinstance(b.get("line"), int) or not 1 <= b["line"] <= max(nl, 1):
            add(f"{p}.line", f"must be a line number 1 to {nl}")
        sp = b.get("span", [0, 1])
        if not (isinstance(sp, list) and len(sp) == 2 and all(_num(x) for x in sp) and 0 <= sp[0] < sp[1] <= 1):
            add(f"{p}.span", "must be [from, to] with 0 <= from < to <= 1")
        for k in b:
            if k not in KEYS["beat"]:
                add(f"{p}.{k}", f"unknown field (valid: {', '.join(KEYS['beat'])})")
        acts = [k for k in ("gesture", "face", "target") if k in b]
        if len(acts) != 1:
            add(p, "needs exactly one of gesture, face, target")
            continue
        if acts[0] in ("gesture", "face") and b.get("who") not in ids:
            add(f"{p}.who", f"unknown cast id \"{b.get('who')}\"")
        if acts[0] == "gesture" and b["gesture"] not in GESTURES:
            add(f"{p}.gesture", f"must be one of {', '.join(GESTURES)}")
        if acts[0] == "face":
            f = b["face"]
            rng = dict(brow=(-1, 1), eyes=(0.6, 1.4), smile=(-1, 1))
            if not isinstance(f, dict) or not f:
                add(f"{p}.face", "must be an object with brow, eyes and/or smile")
            else:
                for k, v in f.items():
                    if k not in rng or not (_num(v) and rng[k][0] <= v <= rng[k][1]):
                        add(f"{p}.face.{k}", "unknown field" if k not in rng else f"must be a number {rng[k][0]} to {rng[k][1]}")
        if acts[0] == "target":
            if b["target"] not in ("landmark.left", "landmark.right"):
                add(f"{p}.target", "must be landmark.left or landmark.right")
            sc = b.get("scale")
            if not (isinstance(sc, list) and len(sc) == 2 and all(_num(x) and x > 0 for x in sc)):
                add(f"{p}.scale", "required [from, to] of positive numbers")

    shots = raw.get("shots", "auto")
    if shots != "auto":
        if not isinstance(shots, list) or not shots:
            add("shots", "must be \"auto\" or a non-empty list")
        else:
            for i, s in enumerate(shots):
                p = f"shots[{i}]"
                if not isinstance(s, dict):
                    add(p, "must be an object")
                    continue
                for k in s:
                    if k not in KEYS["shot"]:
                        add(f"{p}.{k}", f"unknown field (valid: {', '.join(KEYS['shot'])})")
                for k in ("lens", "fstop"):
                    if s.get(k) is not None and not (_num(s[k]) and s[k] > 0):
                        add(f"{p}.{k}", "must be a number > 0")
                if s.get("type") not in SHOT_TYPES:
                    add(f"{p}.type", f"must be one of {', '.join(SHOT_TYPES)}")
                if s.get("type") in ("ots", "cu", "react") and s.get("on") not in ids:
                    add(f"{p}.on", f"required cast id for {s['type']} shots ({', '.join(ids)})")
                if s.get("type") in ("landmark", "landmark_wide") and s.get("target") not in ("landmark.left", "landmark.right"):
                    add(f"{p}.target", "required landmark.left or landmark.right")
                if "on" in s and s["on"] is not None and s["on"] not in ids:
                    add(f"{p}.on", f"unknown cast id \"{s['on']}\"")
                try:
                    parse_cue(s.get("at"), [{"start": 0, "end": 1}] * nl, 24)
                except (ValueError, TypeError, IndexError) as e:
                    add(f"{p}.at", f"bad cue {s.get('at')!r}: {e}")
    return errs


def parse_cue(cue, lines, fps):
    """Cue -> frame number (see SPEC section 2 `shots`)."""
    if isinstance(cue, (int, float)) and not isinstance(cue, bool):
        return round(cue * fps)
    m = re.fullmatch(r"line:(\d+)(?:\+(\d+(?:\.\d+)?)(%|s))?", cue if isinstance(cue, str) else "")
    if not m:
        raise ValueError("use \"line:N\", \"line:N+40%\", \"line:N+1.5s\" or seconds")
    n = int(m.group(1))
    if not 1 <= n <= len(lines):
        raise IndexError(f"line {n} does not exist")
    ln = lines[n - 1]
    if not m.group(2):
        return ln["start"] - round(0.12 * fps)
    amt = float(m.group(2))
    return ln["start"] + (round(amt / 100 * (ln["end"] - ln["start"])) if m.group(3) == "%" else round(amt * fps))


def _merge(base, over):
    out = copy.deepcopy(base)
    out.update(over)
    return out


def resolve_look(cast_entry):
    chars = preset_file("characters")
    pid = cast_entry.get("preset", next(iter(chars)))
    look = _merge(_merge(DEFAULT_LOOK, chars[pid]["look"]), cast_entry.get("look", {}))
    if not look["accent"]:  # lighter tint of the top colour
        h = look["top_color"]
        look["accent"] = "#" + "".join(f"{round(int(h[i:i + 2], 16) * 0.45 + 255 * 0.55):02x}" for i in (1, 3, 5))
    return look


def resolve(root, raw=None):
    """Validated episode -> fully resolved config dict (paths are absolute)."""
    root = Path(root).resolve()
    raw = load_raw(root) if raw is None else raw
    errs = validate(raw)
    if errs:
        raise CliError("episode.json is invalid:\n  " + "\n  ".join(errs) +
                       f"\n-> fix with: stickman set {q(str(root))} <path>=<value>  (or edit {q(str(root / 'episode.json'))})")
    c = {k: _merge(DEFAULTS[k], raw.get(k, {})) for k in ("shot_rules", "captions", "audio", "grade", "render")}
    c["captions"]["colors"] = {cid: (raw.get("captions", {}).get("colors", {}).get(cid) or CAST_COLORS[i % 3])
                               for i, cid in enumerate(raw["cast"])}
    c.update(root=root, title=raw["title"], slug=raw.get("slug") or slugify(raw["title"]),
             format=raw.get("format", "vertical"), fps=raw.get("fps", 24), seed=raw.get("seed", 3),
             shots=raw.get("shots", "auto"), beats=raw.get("beats", []))
    c["width"], c["height"] = FORMATS[c["format"]]
    w = raw.get("world", {})
    wp = preset_file("worlds")[w.get("preset", "suburb")]
    lms = {"left": dict(kind="hospital", label="H"), "right": dict(kind="civic", label="STATE")}
    for side, lm in w.get("landmarks", {}).items():
        lms[side] = dict(lm)
    for lm in lms.values():
        lm.setdefault("color", KIND_COLORS[lm["kind"]])
        lm.setdefault("label", "")
    c["world"] = dict(preset=w.get("preset", "suburb"), time=wp["times"][w.get("time", "afternoon")],
                      palette=_merge(wp["palette"], w.get("palette", {})), landmarks=lms)
    c["cast"] = [dict(id=cid, name=ce.get("name", cid.title()), look=resolve_look(ce), voice=ce.get("voice"),
                      x=ce.get("x"), turn=ce.get("turn", 30)) for cid, ce in raw["cast"].items()]
    c["lines"] = [dict(index=i + 1, who=ln["who"], text=ln["text"], audio=ln.get("audio"), gap_after=ln.get("gap_after"))
                  for i, ln in enumerate(raw["lines"])]
    b = root / "build"
    c["paths"] = dict(build=b, audio=root / "audio", manifest=root / "audio" / "manifest.json", wav=b / "dialogue.wav",
                      timeline=b / "timeline.json", scene=b / "scene.json", ass=b / "captions.ass", frames=b / "frames",
                      stills=b / "stills", sheet=b / "sheet.png", log=b / "blender.log", out=root / "out",
                      mp4=root / "out" / f"{c['slug']}.mp4", episode=root / "episode.json")
    return c
