"""Load, validate and resolve episode.json (merge presets and defaults, resolve paths)."""
import copy
import json
import re
import shlex
from pathlib import Path

from . import __version__, camera, library

REPO = Path(__file__).resolve().parent.parent
PRESETS = REPO / "presets"

FORMATS = {"vertical": (1080, 1920), "horizontal": (1920, 1080), "square": (1080, 1080)}
TIMES = ("afternoon", "golden", "dusk", "overcast")
KINDS = ("hospital", "civic", "tower", "school", "shop", "bank", "factory")
KIND_COLORS = {"hospital": "#3f78c8", "civic": "#c3c6cf", "tower": "#5d8fb8", "school": "#b5654a", "shop": "#e0a040", "bank": "#d8c27a", "factory": "#a65a48"}
GESTURES = ("raise_arm", "point", "shrug", "hand_on_heart", "cross_arms", "wave", "laugh", "nod")
SHOT_TYPES = ("wide", "two", "ots", "cu", "react", "landmark", "landmark_wide", "outro", "crowd", "overhead", "set")
STREET_ONLY = ("landmark", "landmark_wide", "crowd", "overhead")  # shot types only the street set supports
POSES = ("stand", "sit")
BLOCK_KEYS = ("at", "place", "walk", "pose", "effect", "on", "dur", "params")
AMBIENCE = ("park", "street", "none")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
NARRATOR = "narrator"  # reserved id: the off-screen narrator
CROWD_ACTIONS = ("cheer", "shrug", "nod", "laugh", "point", "look", "freeze", "gather", "scatter", "return")
CARD_STYLES = ("stamp", "banner", "corner", "counter")
KEYS = dict(world=("preset", "time", "landmarks", "palette", "crowd", "sets"), grade=("preset",), cast=("name", "preset", "look", "voice", "x", "turn", "acting"),
            voice=("voice_id", "label", "model"), line=("who", "text", "gap_after", "audio", "focus", "display", "pause_after", "id"),
            beat=("line", "span", "words", "gesture", "face", "target", "scale", "who", "crowd", "share", "toward", "world"),
            narrator=("name", "voice"), crowd=("count", "spread", "looks", "seed"),
            card=("at", "text", "style", "dur", "pos", "from", "to", "prefix", "suffix", "decimals"),
            shot=("at", "type", "on", "target", "lens", "fstop", "set", "cam", "push", *camera.SHOT_FIELDS), landmark=("kind", "label", "color"))
q = shlex.quote  # for paths inside suggested commands

DEFAULT_LOOK = dict(top="hoodie", top_color="#d9503f", accent=None, bottom="pants", bottom_color="#2c3346",
                    shoes="#f1ede6", hat="none", hat_color="#f1e9d6", hair="none", scarf=None, glasses=False,
                    build=1.0, height=1.0, face_scale=1.45)
LOOK_ENUMS = dict(top=("hoodie", "coat", "jacket", "tee", "shirt"), bottom=("pants", "shorts", "skirt"),
                  hat=("none", "cap", "beanie", "headband", "beret"), hair=("none", "bun", "ponytail", "spiky"),
                  beard=("none", "short", "strap"), headphones_on=("neck", "ears"), pattern=("none", "splash"))
SKIN_TONES = ("#fbe9d2", "#f1d0ac", "#d9a879", "#b97c52", "#8d5a3b", "#5e3b28")  # the bean extras' skin colours (plan draws one per extra, from its own seeded stream)
OPTIONAL_LOOK = ("hair_color", "skin_color")  # bean only, no default (not in DEFAULT_LOOK: a classic scene.json must not gain keys); null = the design's own
EXTRA_LOOK = ("beard", "headphones", "headphones_on", "undershirt", "pattern", "pattern_colors")  # optional in the same way (only in scene.json when set); beard: bean only, the rest both designs
NULL_COLORS = ("scarf", "accent", "headphones", "undershirt", *OPTIONAL_LOOK)  # colours that may be null
LOOK_COLORS = ("top_color", "accent", "bottom_color", "shoes", "hat_color", "headphones", "undershirt", *OPTIONAL_LOOK)
LOOK_RANGES = dict(build=(0.85, 1.2), height=(0.9, 1.1), face_scale=(1.0, 1.8))
DEFAULTS = dict(
    fps=24, seed=3, format="vertical", shots="auto",
    shot_rules=dict(max_len=5.0, min_len=1.6, establishing=1.6, outro=1.4, reactions=True, **camera.SHOT_RULES),
    captions=dict(style="pop", max_words=4, max_chars=20, uppercase=True, title=True, colors={}),
    audio=dict(lead=0.6, gap=0.35, tail=1.2, ambience="park", ambience_db=-34, music=None, music_db=-20, duck=True, lufs=-14),
    grade=dict(preset="warm-film"), render=dict(quality="final", samples=24),
)
# Every taste choice the engine makes by itself, with today's value. episode.json `style` overrides any of these (deep merge).
STYLE_DEFAULTS = dict(
    shots=dict(preroll=0.12, opener="wide", explicit_opener=True, two_every=3, speaker_first="ots", react_cap=2.2, landmark_beats=True,
               outro=True, broll=["crowd", "wide", "overhead", "two"]),
    captions=dict(font="Liberation Sans", margin_bottom=dict(vertical=600, horizontal=150, square=200), title_dur=3.2, title_case="upper",
                  title_split=True, title_accent="#ffd040",
                  card_anchors=dict(stamp=dict(top=0.12, center=0.38, bottom=0.56), banner=dict(top=0.14, center=0.36, bottom=0.56),
                                    corner=dict(top=0.03, center=0.36, bottom=0.56), counter=dict(top=0.12, center=0.38, bottom=0.56))),
    thumb=dict(at=None),
    acting=dict(talk_arms=1.0, talk_body=1.0, listen_nod=1.0, blink_interval=[2.4, 5.0]),
    audio=dict(duck_threshold=0.03, duck_ratio=8, true_peak=-1.0),
    **camera.STYLE_CAMERA,
    character=dict(design="classic", face="round", extras_mute=0.5),
)
CHARACTER_DESIGNS = ("classic", "bean")
CHARACTER_FACES = ("round", "dot", "soft", "pill")  # bean design only; the classic design ignores it
BROLL_TYPES = ("crowd", "wide", "overhead", "two")
STYLE_ENUMS = {("shots", "opener"): ("wide", "overhead", "two"), ("shots", "speaker_first"): ("ots", "cu"), ("captions", "title_case"): ("upper", "as-is"),
               ("character", "design"): CHARACTER_DESIGNS, ("character", "face"): CHARACTER_FACES}
# (min, max or None, min is exclusive) of every numeric style parameter
STYLE_RANGES = {("shots", "preroll"): (0, 2, False), ("shots", "react_cap"): (0, None, True), ("captions", "title_dur"): (0, None, False),
                ("acting", "talk_arms"): (0, None, False), ("acting", "talk_body"): (0, None, False), ("acting", "listen_nod"): (0, None, False),
                ("audio", "duck_threshold"): (0, 1, True), ("audio", "duck_ratio"): (1, 20, False), ("audio", "true_peak"): (-9, 0, False),
                ("character", "extras_mute"): (0, 1, False)}
CAST_COLORS = ("#ffffff", "#ffe27a", "#9fe8ff", "#ffb3c7", "#b9f2a1", "#ffc48a")
MAX_CAST = 6
TOP_KEYS = ("title", "slug", "format", "fps", "seed", "world", "narrator", "cast", "lines", "beats", "cards", "shots", "shot_rules",
            "captions", "audio", "grade", "render", "blocking", "style", "segments", "engine", "assets", "output", "graphics")
SCHEMAS = (1, 2)  # schema 1 = no `engine` block; schema 2 = SPEC section 11
SCHEMA2_KEYS = ("engine", "assets", "output")
ENGINE_KEYS = ("schema", "requires", "seed")
SCHEMA2_STYLE = dict(acting=dict(talk_arms=0.0, talk_body=0.0, listen_nod=0.0))  # inert acting: nothing moves unless the file asks
ACTING_KEYS = ("talk_arms", "talk_body", "listen_nod", "blink_interval")
PROFILES = ("final", "draft", "animatic", "still")
PROFILE_FIELDS = dict(width="int", height="int", fps="int", samples="int", dof="bool")
SHOT_NEEDS_ON = ("ots", "cu", "react")
SHOT_NEEDS_TARGET = ("landmark", "landmark_wide")
FACE_RANGES = dict(brow=(-1, 1), eyes=(0.6, 1.4), smile=(-1, 1))
# face keys only the bean design has (the classic face ignores them: `validate` warns). l / r = the character's own left / right.
BEAN_FACE_RANGES = dict(gaze_x=(-1, 1), gaze_y=(-1, 1), brow_l=(-1, 1), brow_r=(-1, 1), tilt_l=(-1, 1), tilt_r=(-1, 1), lid=(0, 1), lid_l=(0, 1), lid_r=(0, 1),
                        mouth_open=(0, 1), mouth_round=(0, 1), mouth_smile=(-1, 1), mouth_skew=(-1, 1), shut=(0, 1), shut_l=(0, 1), shut_r=(0, 1), happy=(0, 1))
BLOCK_KINDS = ("place", "walk", "pose", "effect")
FOCUS_KINDS = ("town", "crowd", "landmark.left", "landmark.right")  # plus a cast id and set:<set id>[.<cam>]
CUE_SYNTAXES = ("12.5", "line:3", "line:3+40%", "line:3+1.5s")  # seconds | before line 3 (style.shots.preroll) | % into the line | seconds into the line
CARD_POSITIONS = ("top", "center", "bottom")
TRANSITIONS = camera.TRANSITIONS
CROWD_SPREADS = ("street", "sidewalks", "around")
SEGMENT_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
LINE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
VERSION = re.compile(r"^\d+\.\d+(\.\d+)?\Z")

# ---- audio timeline, word timing, caption options (SPEC 12). Everything here is inert until an episode uses it.
KEYS["line"] += ("gain", "alignment", "emphasis")
DEFAULTS["audio"].update(sfx=[], beds=[])
DEFAULTS["captions"]["word_highlight"] = False
STYLE_DEFAULTS["captions"].update(
    emphasis_color="#ffd84a", emphasis_scale=100, highlight_color="#ffd84a",
    break_before=["and", "but", "or", "so", "because", "that", "which", "while", "when", "if", "then", "yet", "although",
                  "of", "in", "on", "at", "to", "for", "with", "from", "by", "about", "into", "over", "under", "after", "before", "through", "between", "without"])
STYLE_DEFAULTS["audio"].update(duck_depth=10, duck_attack=0.02, duck_release=0.3, onset_threshold=-50)
STYLE_RANGES.update({("captions", "emphasis_scale"): (50, 200, False), ("audio", "duck_depth"): (0, 60, False), ("audio", "duck_attack"): (0, 2, False),
                     ("audio", "duck_release"): (0, 5, False), ("audio", "onset_threshold"): (-90, -10, False)})
CUE_SYNTAXES += ("line:3@word:5", "line:3@word:5+0.2s")  # seconds | ... | start of the 5th aligned word of line 3 (+ seconds after it)
MUSIC_KEYS = ("file", "at", "until", "offset", "fade_in", "fade_out", "loop", "gain", "duck")
SFX_KEYS = ("file", "at", "gain", "pan", "offset")
BED_KEYS = ("file", "ambience", "at", "until", "segment", "gain", "fade_in", "fade_out")
BED_AMBIENCE = tuple(a for a in AMBIENCE if a != "none")  # built-in beds
ALIGN_KEYS = ("w", "s", "e")
ALIGN_TOLERANCE = 0.05  # seconds a word may start before the previous word ends
WORD_CUE = re.compile(r"line:\d+@word:\d+(\+\d+(\.\d+)?s)?")
ANY_WORDS = [{"s": 0, "e": 0}] * 1000  # stand-in alignment for cues checked without a line list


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


def _deep_merge(base, over):
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = _deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def validate_style(st):
    """Errors for the optional top-level `style` block (every key optional; see STYLE_DEFAULTS)."""
    if st is None:
        return []
    if not isinstance(st, dict):
        return ["style: must be an object"]
    errs = []
    add = lambda path, msg: errs.append(f"style.{path}: {msg}")
    for g, v in st.items():
        if g == "graphics":  # the graphics tokens are checked by graphics.validate
            continue
        if g not in STYLE_DEFAULTS:
            errs.append(f"style.{g}: unknown field (valid: {', '.join(STYLE_DEFAULTS)})")
        elif not isinstance(v, dict):
            add(g, "must be an object")
    isint = lambda v: isinstance(v, int) and not isinstance(v, bool)
    def num(g, k, lo, hi=None, strict=False):
        v = st[g][k]
        if not (_num(v) and (v > lo if strict else v >= lo) and (hi is None or v <= hi)):
            add(f"{g}.{k}", f"must be a number {'>' if strict else '>='} {lo}" + (f" and <= {hi}" if hi is not None else ""))

    enum = lambda g, k, opts: add(f"{g}.{k}", f"must be one of {', '.join(opts)}") if st[g][k] not in opts else None
    boolean = lambda g, k: add(f"{g}.{k}", "must be true or false") if not isinstance(st[g][k], bool) else None
    for g in STYLE_DEFAULTS:
        if not isinstance(st.get(g), dict):
            continue
        if g in camera.STYLE_CAMERA:
            camera.validate_style_group(g, st[g], add)
            continue
        for k in st[g]:
            if k not in STYLE_DEFAULTS[g]:
                add(f"{g}.{k}", f"unknown field (valid: {', '.join(STYLE_DEFAULTS[g])})")
                continue
            v = st[g][k]
            if (g, k) == ("shots", "preroll"):
                num(g, k, *STYLE_RANGES[g, k])
            elif (g, k) == ("shots", "opener"):
                enum(g, k, STYLE_ENUMS[g, k])
            elif (g, k) == ("shots", "two_every"):
                if not (isint(v) and v >= 0):
                    add(f"{g}.{k}", "must be an integer >= 0 (0 = never)")
            elif (g, k) == ("shots", "speaker_first"):
                enum(g, k, STYLE_ENUMS[g, k])
            elif (g, k) == ("shots", "react_cap"):
                num(g, k, *STYLE_RANGES[g, k])
            elif (g, k) in (("shots", "explicit_opener"), ("shots", "landmark_beats"), ("shots", "outro"), ("captions", "title_split")):
                boolean(g, k)
            elif (g, k) == ("shots", "broll"):
                if not (isinstance(v, list) and v and all(t in BROLL_TYPES for t in v) and len(set(v)) == len(v) and ("wide" in v or "overhead" in v)):
                    add(f"{g}.{k}", f"must be a list of distinct types from {', '.join(BROLL_TYPES)} that includes wide or overhead")
            elif (g, k) == ("captions", "font"):
                if not (isinstance(v, str) and v.strip()):
                    add(f"{g}.{k}", "must be a non-empty font family name")
            elif (g, k) == ("captions", "margin_bottom"):
                if not isinstance(v, dict):
                    add(f"{g}.{k}", "must be an object of format -> pixels")
                else:
                    for f, m in v.items():
                        if f not in FORMATS:
                            add(f"{g}.{k}.{f}", f"unknown format (valid: {', '.join(FORMATS)})")
                        elif not (_num(m) and m >= 0):
                            add(f"{g}.{k}.{f}", "must be a number >= 0")
            elif (g, k) == ("captions", "title_dur"):
                num(g, k, *STYLE_RANGES[g, k])
            elif (g, k) == ("captions", "title_case"):
                enum(g, k, STYLE_ENUMS[g, k])
            elif (g, k) == ("captions", "title_accent"):
                if not (v is None or isinstance(v, str) and HEX.match(v)):
                    add(f"{g}.{k}", "must be #rrggbb or null (no accent)")
            elif (g, k) == ("captions", "card_anchors"):
                if not isinstance(v, dict):
                    add(f"{g}.{k}", "must be an object of card style -> {top, center, bottom} fractions of the height")
                else:
                    for cs, row in v.items():
                        if cs not in CARD_STYLES or not isinstance(row, dict):
                            add(f"{g}.{k}.{cs}", f"must be one of {', '.join(CARD_STYLES)}, each an object {{top, center, bottom}}")
                            continue
                        for pos, y in row.items():
                            if pos not in ("top", "center", "bottom"):
                                add(f"{g}.{k}.{cs}.{pos}", "unknown field (valid: top, center, bottom)")
                            elif not (_num(y) and 0 <= y <= 1):
                                add(f"{g}.{k}.{cs}.{pos}", "must be a number 0 to 1")
            elif (g, k) == ("thumb", "at"):
                if v is not None:
                    try:
                        parse_cue(v, [{"start": 0, "end": 1, "words": ANY_WORDS}] * 1000, 24)
                    except (ValueError, TypeError, IndexError) as e:
                        add(f"{g}.{k}", f"bad cue {v!r}: {e} (or null for the automatic frame)")
            elif g == "acting" and k != "blink_interval":
                num(g, k, *STYLE_RANGES[g, k])
            elif (g, k) == ("acting", "blink_interval"):
                if not (v is None or isinstance(v, list) and len(v) == 2 and all(_num(x) for x in v) and 0 < v[0] <= v[1]):
                    add(f"{g}.{k}", "must be [min, max] seconds between blinks (0 < min <= max), or null for no blinking")
            elif (g, k) in (("character", "design"), ("character", "face")):
                enum(g, k, STYLE_ENUMS[g, k])
            elif (g, k) == ("character", "extras_mute"):
                lo, hi, _ = STYLE_RANGES[g, k]
                if not (_num(v) and lo <= v <= hi):
                    add(f"{g}.{k}", f"must be a number from {lo} to {hi} (0 = the extras keep their colours)")
            elif (g, k) == ("audio", "duck_threshold"):
                num(g, k, *STYLE_RANGES[g, k])
            elif (g, k) == ("audio", "duck_ratio"):
                num(g, k, *STYLE_RANGES[g, k])
            elif (g, k) == ("audio", "true_peak"):
                lo, hi, _ = STYLE_RANGES[g, k]
                if not (_num(v) and lo <= v <= hi):
                    add(f"{g}.{k}", f"must be a number from {lo} to {hi} (dBTP)")
    return errs + validate_style_sound(st)


def schema_of(raw):
    """1 without an `engine` block, else 2 (a malformed block is reported by validate_contract)."""
    return 2 if isinstance(raw, dict) and "engine" in raw else 1


def parse_version(v):
    """'4.0' / '4.0.1' -> (4, 0, 1); None when it is not a version"""
    return tuple(int(x) for x in (v + ".0").split(".")[:3]) if isinstance(v, str) and VERSION.match(v) else None


def default_profiles(fmt, fps, samples):
    """Output profiles derived from the format and render settings (SPEC 11): what today's final/draft do, plus animatic and still."""
    w, h = FORMATS[fmt]
    half = dict(width=w // 2 // 2 * 2, height=h // 2 // 2 * 2, fps=fps, dof=False)
    return dict(final=dict(width=w, height=h, fps=fps, samples=samples, dof=True), draft=dict(half, samples=8),
                animatic=dict(half, samples=4), still=dict(width=w, height=h, fps=fps, samples=samples, dof=True))


def validate_contract(raw):
    """Errors for the schema-2 blocks: engine, assets, output (SPEC 11)."""
    errs = []
    add = lambda path, msg: errs.append(f"{path}: {msg}")
    isint = lambda v: isinstance(v, int) and not isinstance(v, bool)
    if schema_of(raw) == 1:
        for k in SCHEMA2_KEYS:
            if k in raw:
                add(k, "needs schema 2 -> add the engine block: stickman set <dir> 'engine={\"schema\":2,\"requires\":\"" + __version__ + "\"}'")
        return errs
    eng = raw["engine"]
    if not isinstance(eng, dict):
        return [f"engine: must be an object {{schema, requires, seed}} -> e.g. \"engine\": {{\"schema\": 2, \"requires\": \"{__version__}\", \"seed\": 3}}"]
    for k in eng:
        if k not in ENGINE_KEYS:
            add(f"engine.{k}", f"unknown field (valid: {', '.join(ENGINE_KEYS)})")
    if eng.get("schema") != 2:
        add("engine.schema", f"must be 2 (this engine reads schemas {', '.join(map(str, SCHEMAS))}; schema 1 files have no engine block) -> set engine.schema to 2")
    if "requires" in eng:
        want = parse_version(eng["requires"])
        if want is None:
            add("engine.requires", "must be a version like \"4.0.0\"")
        elif want > parse_version(__version__):
            add("engine.requires", f"the episode needs engine {eng['requires']} but this engine is {__version__} -> update the stickman-shorts checkout (git pull), "
                                   "or lower engine.requires if the file uses nothing newer")
    if "seed" in eng:
        if not isint(eng["seed"]):
            add("engine.seed", "must be an integer")
        elif "seed" in raw and raw["seed"] != eng["seed"]:
            add("seed", f"differs from engine.seed ({eng['seed']}) -> remove the top-level seed, or make both equal")
    if "assets" in raw:
        pins = raw["assets"]
        if not isinstance(pins, dict):
            add("assets", "must be an object of library asset id -> version (integer)")
        else:
            idx = library.scan()[0]
            for aid, ver in pins.items():
                if not isint(ver) or ver < 1:
                    add(f"assets.{aid}", "must be an integer version >= 1")
                elif aid not in idx:
                    add(f"assets.{aid}", f"unknown library asset -> run: stickman library list")
                elif idx[aid]["meta"]["version"] != ver:
                    add(f"assets.{aid}", f"pinned version {ver} but the library has version {idx[aid]['meta']['version']} of {aid} -> "
                                         f"re-check the asset and set the pin to {idx[aid]['meta']['version']} (or restore version {ver} in the library)")
    if "output" in raw:
        out = raw["output"]
        if not isinstance(out, dict) or set(out) - {"profiles"}:
            add("output", "must be an object {profiles: {final, draft, animatic, still}}")
        elif "profiles" in out:
            errs += _profile_errs(raw, out["profiles"])
    return errs


def _profile_errs(raw, profs):
    errs = []
    add = lambda path, msg: errs.append(f"output.profiles{path}: {msg}")
    isint = lambda v: isinstance(v, int) and not isinstance(v, bool)
    if not isinstance(profs, dict):
        return [f"output.profiles: must be an object of profile name -> {{{', '.join(PROFILE_FIELDS)}}}"]
    fmt, fps = raw.get("format", "vertical"), raw.get("fps", 24)
    rd = raw.get("render") if isinstance(raw.get("render"), dict) else {}
    if fmt not in FORMATS or not isint(fps):
        return errs  # reported by the top-level checks
    base = default_profiles(fmt, fps, rd.get("samples", DEFAULTS["render"]["samples"]) if isint(rd.get("samples")) else DEFAULTS["render"]["samples"])
    for name, pr in profs.items():
        p = f".{name}"
        if name not in PROFILES:
            add(p, f"unknown profile (valid: {', '.join(PROFILES)})")
            continue
        if not isinstance(pr, dict):
            add(p, f"must be an object {{{', '.join(PROFILE_FIELDS)}}}")
            continue
        for k, v in pr.items():
            if k not in PROFILE_FIELDS:
                add(f"{p}.{k}", f"unknown field (valid: {', '.join(PROFILE_FIELDS)})")
            elif k in ("width", "height") and not (isint(v) and v >= 16 and v % 2 == 0):
                add(f"{p}.{k}", "must be an even integer >= 16 (video needs even sizes)")
            elif k == "fps" and not (isint(v) and 12 <= v <= 60 and 24000 % v == 0):
                add(f"{p}.{k}", "must be an integer from 12 to 60 that divides 24000")
            elif k == "samples" and not (isint(v) and v >= 1):
                add(f"{p}.{k}", "must be an integer >= 1")
            elif k == "dof" and not isinstance(v, bool):
                add(f"{p}.{k}", "must be true or false")
        if errs and any(e.startswith(f"output.profiles{p}") for e in errs):
            continue
        m = {**base[name], **pr}
        if name in ("final", "draft") and m["fps"] != fps:
            add(f"{p}.fps", f"must equal the episode fps ({fps}): frames come from the audio timeline -> remove it, or change the top-level fps")
        fw, fh = FORMATS[fmt]
        if m["width"] * fh != m["height"] * fw:
            add(p, f"{m['width']}x{m['height']} does not keep the {fmt} aspect ({fw}:{fh}); captions and cards are laid out for it -> use e.g. {fw // 2}x{fh // 2}")
    return errs


def warnings(raw):
    """Non-fatal findings for `stickman validate` ('field.path: message' strings): things that work but weaken the contract."""
    out = []
    if isinstance(raw, dict) and raw.get("graphics"):
        from . import graphics
        out += graphics.browser_warning(raw)
    if not isinstance(raw, dict):
        return out
    st = raw.get("style") if isinstance(raw.get("style"), dict) else {}
    ch = st.get("character")
    if (ch.get("design", "classic") if isinstance(ch, dict) else "classic") == "classic":
        for i, b in enumerate(raw.get("beats") if isinstance(raw.get("beats"), list) else []):
            for k in (b.get("face") if isinstance(b, dict) and isinstance(b.get("face"), dict) else {}):
                if k in BEAN_FACE_RANGES:
                    out.append(f"beats[{i}].face.{k}: ignored by the classic design -> set style.character.design to bean to use it (stickman set <dir> style.character.design=bean)")
        casts = raw.get("cast") if isinstance(raw.get("cast"), dict) else {}
        for cid, c in casts.items():
            lk = c.get("look") if isinstance(c, dict) and isinstance(c.get("look"), dict) else {}
            for k in (*OPTIONAL_LOOK, "beard"):
                if lk.get(k) not in (None, "none"):
                    out.append(f"cast.{cid}.look.{k}: ignored by the classic design -> set style.character.design to bean to use it (stickman set <dir> style.character.design=bean)")
    if schema_of(raw) != 2:
        return out
    pins = raw.get("assets") if isinstance(raw.get("assets"), dict) else {}
    w = raw.get("world") if isinstance(raw.get("world"), dict) else {}
    used = {"street": "world (the street is always built)"}
    for sid, s in (w.get("sets") if isinstance(w.get("sets"), dict) else {}).items():
        if isinstance(s, dict) and isinstance(s.get("use"), str):
            used.setdefault(s["use"], f"world.sets.{sid}")
    for i, b in enumerate(raw.get("blocking") if isinstance(raw.get("blocking"), list) else []):
        if isinstance(b, dict) and isinstance(b.get("effect"), str):
            used.setdefault(b["effect"], f"blocking[{i}]")
    lms = {"left": "hospital", "right": "civic", **{s: lm.get("kind") for s, lm in (w.get("landmarks") or {}).items() if isinstance(lm, dict)}}
    for side, kind in lms.items():
        if kind in KINDS:
            used.setdefault(f"landmark_{kind}", f"world.landmarks.{side}")
    out += [f"assets.{aid}: {where} uses {aid} but its version is not pinned -> add \"{aid}\": <version> to assets (see: stickman caps --json)"
            for aid, where in used.items() if aid not in pins]
    if isinstance(raw.get("blocking"), list) and any(isinstance(b, dict) and isinstance(b.get("at"), (int, float)) for b in raw["blocking"]):
        out.append("blocking: numeric cues skip the order-dependent checks here; plan re-checks them against the real timeline")
    return out


def validate(raw):
    """Return a list of 'field.path: message' strings (empty = valid)."""
    errs = []
    add = lambda path, msg: errs.append(f"{path}: {msg}")

    def check_voice(p, v):
        if not (isinstance(v, dict) and isinstance(v.get("voice_id"), str) and v["voice_id"]):
            add(p, "must be an object with a voice_id string")
        else:
            for k in v:
                if k not in KEYS["voice"]:
                    add(f"{p}.{k}", f"unknown field (valid: {', '.join(KEYS['voice'])})")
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
    camera.check_rules(sr, add)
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
    if "word_highlight" in cp and not isinstance(cp["word_highlight"], bool):
        add("captions.word_highlight", "must be true or false")
    errs += validate_style(raw.get("style"))
    errs += validate_contract(raw)
    errs += validate_sound(raw)
    amb = raw.get("audio", {}).get("ambience", "park") if isinstance(raw.get("audio"), dict) else "park"
    if amb not in AMBIENCE:
        add("audio.ambience", f"must be one of {', '.join(AMBIENCE)}")
    nar = raw.get("narrator")
    has_nar = isinstance(nar, dict)
    if "narrator" in raw and not has_nar:
        add("narrator", "must be an object {name, voice}")
    elif has_nar:
        for k in nar:
            if k not in KEYS["narrator"]:
                add(f"narrator.{k}", f"unknown field (valid: {', '.join(KEYS['narrator'])})")
        if not isinstance(nar.get("name", ""), str):
            add("narrator.name", "must be a string")
        if nar.get("voice") is not None:
            check_voice("narrator.voice", nar["voice"])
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
                elif isinstance(raw.get("cast"), dict) and cid not in raw["cast"] and not (has_nar and cid == NARRATOR):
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
    cr = w.get("crowd", {})
    if not isinstance(cr, dict):
        add("world.crowd", "must be an object {count, spread, looks, seed}")
    else:
        for k in cr:
            if k not in KEYS["crowd"]:
                add(f"world.crowd.{k}", f"unknown field (valid: {', '.join(KEYS['crowd'])})")
        if "count" in cr and not (isinstance(cr["count"], int) and not isinstance(cr["count"], bool) and 0 <= cr["count"] <= 30):
            add("world.crowd.count", "must be an integer 0 to 30")
        if cr.get("spread", "street") not in CROWD_SPREADS:
            add("world.crowd.spread", "must be street, sidewalks or around")
        lk = cr.get("looks", "mixed")
        for pid in ([lk] if isinstance(lk, str) else lk if isinstance(lk, list) and lk else [None]):
            if pid != "mixed" and pid not in chars:
                add("world.crowd.looks", f"must be \"mixed\", a preset id, or a non-empty list of preset ids -> run: stickman presets characters")
                break
        if "seed" in cr and not (isinstance(cr["seed"], int) and not isinstance(cr["seed"], bool)):
            add("world.crowd.seed", "must be an integer")

    ws = w.get("sets", {})
    idx = library.scan()[0] if uses_sets(ws, raw.get("blocking"), raw.get("shots"), raw.get("lines") if isinstance(raw.get("lines"), list) else None) else {}
    sets, inst = {"street": "street"}, {}  # set id -> library set id; set id -> its params as given (marks, cams and parts may depend on them)
    cams = lambda st: library.listed(idx.get(sets[st], {}), "cams", inst.get(st))
    if not isinstance(ws, dict):
        add("world.sets", "must be an object of set id -> {use, params}")
    else:
        for sid, s in ws.items():
            p = f"world.sets.{sid}"
            if not library.SLUG.fullmatch(sid):
                add(p, "set id must be a slug [a-z0-9][a-z0-9_]{0,47}")
            elif sid == "street":
                add(p, "\"street\" is reserved: it always exists (the v2 street, built from world.preset/landmarks/crowd)")
            if not isinstance(s, dict):
                add(p, "must be an object {use, params}")
                continue
            for k in s:
                if k not in ("use", "params"):
                    add(f"{p}.{k}", "unknown field (valid: use, params)")
            info = idx.get(s.get("use")) if isinstance(s.get("use"), str) else None
            if s.get("use") == "street":
                add(f"{p}.use", "the street cannot be used for another id (it is always set \"street\")")
            elif not info or info["kind"] != "set":
                add(f"{p}.use", f"unknown library set {s.get('use')!r} (sets: {', '.join(k for k, v in idx.items() if v['kind'] == 'set' and k != 'street')}) -> run: stickman library list --kind set")
            elif not isinstance(s.get("params", {}), dict):
                add(f"{p}.params", "must be an object")
            else:
                for m in library.resolve_params(info["meta"], s.get("params"))[1]:
                    add(f"{p}.params", m)
                if library.SLUG.fullmatch(sid) and sid != "street":
                    sets[sid], inst[sid] = s["use"], s.get("params")

    def check_setcam(p, st, cam, what):
        if not isinstance(st, str) or not (cam is None or isinstance(cam, str)):
            add(p, "set and cam must be strings")
        elif st not in sets:
            add(p, f"unknown set {st!r} (sets: {', '.join(sets)})")
        elif cam is not None and cam not in cams(st):
            add(p, f"unknown cam {cam!r} for {what} (set {st} cams: {', '.join(cams(st))})" + hidden(idx.get(sets[st], {}), "cams", cam))

    cast = raw.get("cast", {} if has_nar else None)
    ids = []
    lo = 0 if has_nar else 1
    if not isinstance(cast, dict) or not lo <= len(cast) <= MAX_CAST:
        add("cast", f"required object with {lo} to {MAX_CAST} characters" + ("" if has_nar else " (0 is allowed when a narrator is set)"))
    else:
        ids = list(cast)
        for cid in cast:
            if re.fullmatch(r"x\d\d", cid):
                add(f"cast.{cid}", "ids like x01 are reserved for crowd extras -> rename the cast member")
        if NARRATOR in cast:
            add(f"cast.{NARRATOR}", "\"narrator\" is a reserved id -> rename the cast member, or use the top-level narrator field")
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
                if k not in DEFAULT_LOOK and k not in OPTIONAL_LOOK and k not in EXTRA_LOOK:
                    add(f"{p}.look.{k}", f"unknown field (valid: {', '.join([*DEFAULT_LOOK, *OPTIONAL_LOOK, *EXTRA_LOOK])})")
                elif k in LOOK_ENUMS and v not in LOOK_ENUMS[k]:
                    add(f"{p}.look.{k}", f"must be one of {', '.join(LOOK_ENUMS[k])}")
                elif (k in LOOK_COLORS or k == "scarf") and not (isinstance(v, str) and HEX.match(v)) and not (k in NULL_COLORS and v is None):
                    add(f"{p}.look.{k}", "must be #rrggbb" + (" or null" if k in NULL_COLORS else ""))
                elif k == "pattern_colors" and v is not None and not (isinstance(v, list) and 1 <= len(v) <= 8 and all(isinstance(c, str) and HEX.match(c) for c in v)):
                    add(f"{p}.look.{k}", "must be a list of 1 to 8 #rrggbb colours, or null")
                elif k == "glasses" and not isinstance(v, bool):
                    add(f"{p}.look.{k}", "must be true or false")
                elif k in LOOK_RANGES and not (_num(v) and LOOK_RANGES[k][0] <= v <= LOOK_RANGES[k][1]):
                    add(f"{p}.look.{k}", f"must be a number {LOOK_RANGES[k][0]} to {LOOK_RANGES[k][1]}")
            if c.get("voice") is not None:
                check_voice(f"{p}.voice", c["voice"])
            if "acting" in c:
                errs += [e.replace("style.acting", f"{p}.acting", 1) for e in validate_style({"acting": c["acting"]})] if isinstance(c["acting"], dict) \
                    else [f"{p}.acting: must be an object (valid: {', '.join(ACTING_KEYS)})"]

    lines = raw.get("lines")
    nl = 0
    if not isinstance(lines, list) or not lines:
        add("lines", "required non-empty list")
    else:
        nl = len(lines)
        eff = [ln["id"] if isinstance(ln, dict) and isinstance(ln.get("id"), str) else f"L{i + 1:02d}" for i, ln in enumerate(lines)]  # explicit or default id
        first, dup = {}, {}  # dup: later line index -> earlier line with the same effective id
        for i, e in enumerate(eff):
            if e in first:
                dup[i] = first[e]
            else:
                first[e] = i
        for i, ln in enumerate(lines):
            p = f"lines[{i}]"
            if not isinstance(ln, dict):
                add(p, "must be an object {who, text}")
                continue
            if ln.get("who") not in ids and not (has_nar and ln.get("who") == NARRATOR):
                add(f"{p}.who", f"unknown cast id \"{ln.get('who')}\" (line {i + 1}; cast: {', '.join([i for i in ids if i != NARRATOR] + ([NARRATOR] if has_nar else []))})"
                    + ("" if has_nar or ln.get("who") != NARRATOR else " -> add a narrator first: stickman set <dir> 'narrator={\"name\":\"Narrator\"}'"))
            if "focus" in ln:
                f = ln["focus"]
                if ln.get("who") != NARRATOR:
                    add(f"{p}.focus", "only narrator lines can have a focus")
                elif isinstance(f, str) and f.startswith("set:"):
                    st, _, cam = f[4:].partition(".")
                    check_setcam(f"{p}.focus", st, cam or None, "this focus")
                elif f not in (*ids, *FOCUS_KINDS):
                    add(f"{p}.focus", f"must be a cast id, crowd, town, landmark.left, landmark.right or set:<set id>[.<cam>] (cast: {', '.join(ids) or 'none'})")
            if not isinstance(ln.get("text"), str) or not re.sub(r"\[[^\]]*\]", "", ln["text"]).strip():
                add(f"{p}.text", "required string with spoken words (not only [directions])")
            if "gap_after" in ln and not (_num(ln["gap_after"]) and ln["gap_after"] >= 0):
                add(f"{p}.gap_after", "must be a number >= 0")
            if "pause_after" in ln and not (_num(ln["pause_after"]) and ln["pause_after"] >= 0):
                add(f"{p}.pause_after", "must be a number >= 0 (seconds of silence after the line)")
            elif "pause_after" in ln and "gap_after" in ln:
                add(f"{p}.pause_after", "gap_after says the same thing -> keep only pause_after")
            if "display" in ln and not (isinstance(ln["display"], str) and re.search(r"\w", ln["display"])):
                add(f"{p}.display", "must be a string with words (the caption text; the spoken text stays in text)")
            if "id" in ln:
                if not (isinstance(ln["id"], str) and LINE_ID.match(ln["id"])):
                    add(f"{p}.id", "must match [A-Za-z0-9][A-Za-z0-9_-]{0,31}")
            if i in dup:
                add(f"{p}.id", f"line id \"{eff[i]}\" is also line {dup[i] + 1}'s ({'explicit' if isinstance(lines[dup[i]], dict) and 'id' in lines[dup[i]] else 'default, by position'}) "
                                                    f"-> rename one with lines[N].id")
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
        if "words" in b:  # the same window by spoken words: needs the line's alignment
            wk = b["words"]
            al = cue_lines(raw)[b["line"] - 1].get("words") if isinstance(b.get("line"), int) and 1 <= b["line"] <= nl else None
            if "span" in b:
                add(f"{p}.words", "give span or words, not both")
            elif not (isinstance(wk, list) and len(wk) in (1, 2) and all(isinstance(x, int) and not isinstance(x, bool) and x >= 1 for x in wk) and wk[0] <= wk[-1]):
                add(f"{p}.words", "must be [from] or [from, to]: word numbers of the line counted from 1, from <= to")
            elif not (isinstance(b.get("line"), int) and 1 <= b["line"] <= nl):
                pass  # beats[n].line already says the line is wrong
            elif al is None:
                add(f"{p}.words", f"line {b['line']} has no alignment -> add lines[{b['line'] - 1}].alignment, or use span")
            elif wk[-1] > len(al):
                add(f"{p}.words", f"line {b['line']} has {len(al)} aligned words, there is no word {wk[-1]}")
        for k in b:
            if k not in KEYS["beat"]:
                add(f"{p}.{k}", f"unknown field (valid: {', '.join(KEYS['beat'])})")
        acts = [k for k in ("gesture", "face", "target", "crowd", "world") if k in b]
        if len(acts) != 1:
            add(p, "needs exactly one of gesture, face, target, crowd, world")
            continue
        if acts[0] != "crowd":
            for k in ("share", "toward"):
                if k in b:
                    add(f"{p}.{k}", "only valid on crowd beats")
        if acts[0] == "crowd":
            if b["crowd"] not in CROWD_ACTIONS:
                add(f"{p}.crowd", f"must be one of {', '.join(CROWD_ACTIONS)}")
            if "share" in b and not (_num(b["share"]) and 0 <= b["share"] <= 1):
                add(f"{p}.share", "must be a number 0 to 1")
            if "toward" in b and b["toward"] not in ids:
                add(f"{p}.toward", f"unknown cast id \"{b['toward']}\" (cast: {', '.join(ids) or 'none'})")
            elif b["crowd"] in ("point", "look") and "toward" not in b:
                add(f"{p}.toward", f"required cast id for {b['crowd']}")
            continue
        if acts[0] == "world":
            wb, times = b["world"], worlds.get(wp, {}).get("times", {})
            if not (isinstance(wb, dict) and set(wb) == {"time"}):
                add(f"{p}.world", "must be an object {\"time\": <time preset>}")
            elif wb["time"] not in times:
                add(f"{p}.world.time", f"unknown time \"{wb['time']}\" (valid: {', '.join(times)})")
            continue
        if acts[0] in ("gesture", "face") and b.get("who") not in ids:
            add(f"{p}.who", f"unknown cast id \"{b.get('who')}\"")
        if acts[0] == "gesture" and b["gesture"] not in GESTURES:
            add(f"{p}.gesture", f"must be one of {', '.join(GESTURES)}")
        if acts[0] == "face":
            f = b["face"]
            rng = {**FACE_RANGES, **BEAN_FACE_RANGES}
            if not isinstance(f, dict) or not f:
                add(f"{p}.face", "must be an object with brow, eyes, smile and/or the bean keys (" + ", ".join(BEAN_FACE_RANGES) + ")")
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

    cards = raw.get("cards", [])
    if not isinstance(cards, list):
        add("cards", "must be a list")
        cards = []
    spans = []
    for i, cd in enumerate(cards):
        p = f"cards[{i}]"
        if not isinstance(cd, dict):
            add(p, "must be an object {at, text, style}")
            continue
        for k in cd:
            if k not in KEYS["card"]:
                add(f"{p}.{k}", f"unknown field (valid: {', '.join(KEYS['card'])})")
        st = cd.get("style")
        if st not in CARD_STYLES:
            add(f"{p}.style", f"must be one of {', '.join(CARD_STYLES)}")
        if st != "counter" and not (isinstance(cd.get("text"), str) and cd["text"].strip()):
            add(f"{p}.text", "required non-empty string")
        if st == "counter":
            for k in ("from", "to"):
                if not _num(cd.get(k)):
                    add(f"{p}.{k}", "required number for counter cards")
            for k in ("prefix", "suffix"):
                if not isinstance(cd.get(k, ""), str):
                    add(f"{p}.{k}", "must be a string")
            if "decimals" in cd and not (isinstance(cd["decimals"], int) and not isinstance(cd["decimals"], bool) and 0 <= cd["decimals"] <= 4):
                add(f"{p}.decimals", "must be an integer 0 to 4")
        elif st in CARD_STYLES:
            for k in ("from", "to", "prefix", "suffix", "decimals"):
                if k in cd:
                    add(f"{p}.{k}", "only valid on counter cards")
        if "dur" in cd and not (_num(cd["dur"]) and cd["dur"] > 0):
            add(f"{p}.dur", "must be a number > 0")
        if "pos" in cd and cd["pos"] not in CARD_POSITIONS:
            add(f"{p}.pos", "must be top, center or bottom")
        try:
            at = parse_cue(cd.get("at"), cue_lines(raw), 24)
        except (ValueError, TypeError, IndexError) as e:
            add(f"{p}.at", f"bad cue {cd.get('at')!r}: {e}")
            continue
        if st in CARD_STYLES and isinstance(cd.get("at"), (int, float)) and _num(cd.get("dur", 1)):  # cues on lines need the timeline: checked at plan time
            spans.append((i, st, cd["at"], cd["at"] + cd.get("dur", preset_file("styles")["cards"][st]["dur"])))
    for n, (i, st, a, e) in enumerate(spans):
        for j, st2, a2, e2 in spans[:n]:
            if "corner" not in (st, st2) and a < e2 and a2 < e:
                add(f"cards[{i}].at", f"overlaps cards[{j}] in time (only a corner card may overlap another card) -> move one with: stickman set <dir> 'cards[{i}].at=<cue>'")

    shots = raw.get("shots", "auto")
    if shots == "auto" and schema_of(raw) == 2:
        add("shots", "schema 2 needs an explicit list of shots, not \"auto\" (or missing) -> write one entry per cut, e.g. "
                     "[{\"at\": 0, \"type\": \"wide\"}, {\"at\": \"line:1\", \"type\": \"cu\", \"on\": \"<cast id>\"}]; types: " + ", ".join(SHOT_TYPES))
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
                if s.get("type") in SHOT_NEEDS_ON and s.get("on") not in ids:
                    add(f"{p}.on", f"required cast id for {s['type']} shots ({', '.join(ids)})")
                if s.get("type") in SHOT_NEEDS_TARGET and s.get("target") not in ("landmark.left", "landmark.right"):
                    add(f"{p}.target", "required landmark.left or landmark.right")
                if "on" in s and s["on"] is not None and s["on"] not in ids:
                    add(f"{p}.on", f"unknown cast id \"{s['on']}\"")
                typ = s.get("type")
                camera.check_shot(p, s, add, ids, sets, lambda st: library.listed(idx.get(sets[st], {}), "parts", inst.get(st)) if "parts" in idx.get(sets[st], {}).get("meta", {}) else None,
                                  lambda st: set(cams(st)) if st in sets else {c for k in sets for c in cams(k)})
                if typ == "set" and "set" not in s:
                    add(f"{p}.set", "required for set shots")
                if "set" in s:
                    check_setcam(f"{p}.set", s["set"], s.get("cam") if typ == "set" else None, "this shot")
                    if typ in STREET_ONLY and isinstance(s["set"], str) and s["set"] in sets and s["set"] != "street":
                        add(f"{p}.type", f"{typ} shots are street-only but set is \"{s['set']}\" -> use type set (or another shot type)")
                if "cam" in s and typ != "set":
                    add(f"{p}.cam", "only valid on type set shots")
                if "push" in s and (typ != "set" or not _num(s["push"])):
                    add(f"{p}.push", "must be a number, only valid on type set shots")
                try:
                    parse_cue(s.get("at"), cue_lines(raw), 24)
                except (ValueError, TypeError, IndexError) as e:
                    add(f"{p}.at", f"bad cue {s.get('at')!r}: {e}")

    segs = raw.get("segments")
    if segs is not None:
        if not isinstance(segs, list) or not segs:
            add("segments", "must be a non-empty list of {id, at} -> e.g. [{\"id\": \"s01\", \"at\": 0}, {\"id\": \"s02\", \"at\": \"line:8\"}]")
        else:
            seen, ok = set(), True
            for i, s in enumerate(segs):
                p = f"segments[{i}]"
                if not isinstance(s, dict):
                    add(p, "must be an object {id, at}")
                    ok = False
                    continue
                for k in s:
                    if k not in ("id", "at"):
                        add(f"{p}.{k}", "unknown field (valid: id, at)")
                if not (isinstance(s.get("id"), str) and SEGMENT_ID.match(s["id"])):
                    add(f"{p}.id", "required slug [a-z0-9][a-z0-9_-]{0,31} (lowercase letters, digits, - and _)")
                    ok = False
                elif s["id"] in seen:
                    add(f"{p}.id", f"\"{s['id']}\" is used twice -> segment ids must be unique")
                    ok = False
                else:
                    seen.add(s["id"])
                try:
                    parse_cue(s.get("at"), cue_lines(raw), 24)
                except (ValueError, TypeError, IndexError) as e:
                    add(f"{p}.at", f"bad cue {s.get('at')!r}: {e}")
                    ok = False
            if ok and not (_num(segs[0]["at"]) and segs[0]["at"] == 0):
                add("segments[0].at", "the first segment must start at 0 -> set it to 0")
            elif ok and all(not _num(s["at"]) for s in segs[1:]):  # cue order across lines needs only line numbers; mixed seconds are checked at plan time
                try:
                    segment_ranges(segs, cue_lines(raw, spaced=True), 24, 1000 * (nl + 2))
                except ValueError as e:
                    add(*str(e).split(": ", 1))

    blk = raw.get("blocking")
    if blk is not None:
        if not isinstance(blk, list):
            add("blocking", "must be a list of {at, place|walk|pose|effect}")
        else:
            numeric = any(isinstance(b, dict) and _num(b.get("at")) for b in blk)  # cue order across lines and seconds needs the real timeline
            fake = cue_lines(raw, spaced=True)
            sh = raw["style"].get("shots") if isinstance(raw.get("style"), dict) else None
            pre = sh.get("preroll") if isinstance(sh, dict) else None
            errs += blocking_track(blk, ids, sets, idx, fake, 24, strict=not numeric, preroll=pre if _num(pre) else STYLE_DEFAULTS["shots"]["preroll"], inst=inst)[1]
    if "graphics" in raw or isinstance(raw.get("style"), dict) and "graphics" in raw["style"]:  # SPEC 13: the graphics layer
        from . import graphics
        errs += graphics.validate(raw)
    return errs


def segment_ranges(segs, lines, fps, frames, preroll=STYLE_DEFAULTS["shots"]["preroll"]):
    """`segments` ([{id, at}], SPEC 11.8) -> [(id, start, end)] frame ranges that tile 0..frames-1. ValueError names the problem."""
    starts = []
    for i, s in enumerate(segs):
        try:
            starts.append(max(parse_cue(s["at"], lines, fps, preroll), 0))
        except (ValueError, TypeError, IndexError) as e:
            raise ValueError(f"segments[{i}].at: bad cue {s['at']!r}: {e}")
    for i in range(1, len(starts)):
        if starts[i] <= starts[i - 1]:
            raise ValueError(f"segments[{i}].at: starts at frame {starts[i]}, not after segments[{i - 1}] (frame {starts[i - 1]}) -> list segments in time order")
    if starts and starts[-1] >= frames:
        raise ValueError(f"segments[{len(starts) - 1}].at: starts at frame {starts[-1]}, past the last frame ({frames - 1}) -> use an earlier cue")
    return [(s["id"], a, (starts[i + 1] - 1 if i + 1 < len(starts) else frames - 1)) for i, (s, a) in enumerate(zip(segs, starts))]


def parse_cue(cue, lines, fps, preroll=STYLE_DEFAULTS["shots"]["preroll"]):
    """Cue -> frame number (see SPEC section 2 `shots`). A bare "line:N" lands `preroll` seconds before the line starts."""
    if isinstance(cue, (int, float)) and not isinstance(cue, bool):
        return round(cue * fps)
    w = re.fullmatch(r"line:(\d+)@word:(\d+)(?:\+(\d+(?:\.\d+)?)s)?", cue if isinstance(cue, str) else "")
    if w:  # start of the K-th aligned word (+ seconds); `words` are absolute seconds on the timeline (audio.prep)
        n, k = int(w.group(1)), int(w.group(2))
        if not 1 <= n <= len(lines):
            raise IndexError(f"line {n} does not exist")
        words = lines[n - 1].get("words")
        if not words:
            raise ValueError(f"line {n} has no alignment -> add lines[{n - 1}].alignment: [{{\"w\": \"word\", \"s\": 0.0, \"e\": 0.3}}, ...]")
        if not 1 <= k <= len(words):
            raise IndexError(f"line {n} has {len(words)} aligned words, there is no word {k}")
        return round((words[k - 1]["s"] + float(w.group(3) or 0)) * fps)
    m = re.fullmatch(r"line:(\d+)(?:\+(\d+(?:\.\d+)?)(%|s))?", cue if isinstance(cue, str) else "")
    if not m:
        raise ValueError("use \"line:N\", \"line:N+40%\", \"line:N+1.5s\", \"line:N@word:K\", \"line:N@word:K+0.2s\" or seconds")
    n = int(m.group(1))
    if not 1 <= n <= len(lines):
        raise IndexError(f"line {n} does not exist")
    ln = lines[n - 1]
    if not m.group(2):
        return ln["start"] - round(preroll * fps)
    amt = float(m.group(2))
    return ln["start"] + (round(amt / 100 * (ln["end"] - ln["start"])) if m.group(3) == "%" else round(amt * fps))


def norm_word(w):
    """a caption or emphasis word as compared: no punctuation, case-folded"""
    return re.sub(r"\W", "", w).casefold()


def _alignment_errs(path, al):
    """Errors for one line's `alignment` (SPEC 12.2): [{w, s, e}] with starts in order, e >= s, a word never starting well before the previous one ends."""
    if not isinstance(al, list) or not al:
        return [f"{path}: must be a non-empty list of {{w, s, e}} (word, start and end in seconds, relative to the line's audio file)"]
    errs, prev_s, prev_e = [], 0, 0
    for j, a in enumerate(al):
        p = f"{path}[{j}]"
        if not isinstance(a, dict) or set(a) != set(ALIGN_KEYS):
            errs.append(f"{p}: must be an object with exactly w, s, e")
        elif not (isinstance(a["w"], str) and a["w"].strip()):
            errs.append(f"{p}.w: must be a non-empty string")
        elif not (_num(a["s"]) and _num(a["e"]) and a["s"] >= 0):
            errs.append(f"{p}: s and e must be numbers of seconds, s >= 0")
        elif a["e"] < a["s"]:
            errs.append(f"{p}.e: ends ({a['e']}) before it starts ({a['s']})")
        elif a["s"] < prev_s:
            errs.append(f"{p}.s: starts at {a['s']}, before the previous word (starts at {prev_s}) -> words must be in time order")
        elif a["s"] < prev_e - ALIGN_TOLERANCE:
            errs.append(f"{p}.s: starts at {a['s']}, more than {ALIGN_TOLERANCE} s before the previous word ends ({prev_e}) -> words must not overlap")
        else:
            prev_s, prev_e = a["s"], a["e"]
            continue
        break  # later words are judged against this one: report the first problem only
    return errs


def cue_lines(raw, spaced=False):
    """Stand-in timeline lines for checking cues before there is a timeline: fixed frames (spaced: 1000 frames apart so cue order can be
    checked), plus the words of every valid alignment as seconds on that stand-in timeline (fps 24)."""
    out = []
    for i, ln in enumerate(raw["lines"] if isinstance(raw.get("lines"), list) else []):
        base = 1000 * (i + 1) if spaced else 0
        d = {"start": base, "end": base + (900 if spaced else 1)}
        al = ln.get("alignment") if isinstance(ln, dict) else None
        if al is not None and not _alignment_errs("", al):
            d["words"] = [{"w": a["w"], "s": base / 24 + a["s"], "e": base / 24 + a["e"]} for a in al]
        out.append(d)
    return out


def _rel_file(p, v):
    """error text when `v` is not a relative path inside the episode folder, else None"""
    if not (isinstance(v, str) and v and not Path(v).is_absolute() and ".." not in Path(v).parts):
        return f"{p}: must be a relative path inside the episode folder (no .. or absolute paths)"


def validate_sound(raw):
    """Errors for lines[].gain / alignment / emphasis and for audio.music cues, audio.sfx and audio.beds (SPEC 12)."""
    errs = []
    add = lambda path, msg: errs.append(f"{path}: {msg}")
    lines = raw.get("lines") if isinstance(raw.get("lines"), list) else []
    for i, ln in enumerate(lines):
        if not isinstance(ln, dict):
            continue
        p = f"lines[{i}]"
        if "gain" in ln and not (_num(ln["gain"]) and -60 <= ln["gain"] <= 24):
            add(f"{p}.gain", "must be a number of dB from -60 to 24 (0 = unchanged)")
        if "alignment" in ln:
            errs += _alignment_errs(f"{p}.alignment", ln["alignment"])
        if "emphasis" in ln:
            em = ln["emphasis"]
            words = {norm_word(w) for w in re.sub(r"\[[^\]]*\]", "", ln["display"] if isinstance(ln.get("display"), str) else ln["text"] if isinstance(ln.get("text"), str) else "").split()}
            if not (isinstance(em, list) and em and all(isinstance(w, str) and norm_word(w) for w in em)):
                add(f"{p}.emphasis", "must be a non-empty list of words of the caption text")
            else:
                for j, w in enumerate(em):
                    if norm_word(w) not in words:
                        add(f"{p}.emphasis[{j}]", f"\"{w}\" is not a word of the caption text (display, else text) of this line")
    au = raw.get("audio") if isinstance(raw.get("audio"), dict) else {}
    cl = cue_lines(raw)
    thumb = (raw["style"].get("thumb") or {}).get("at") if isinstance(raw.get("style"), dict) and isinstance(raw["style"].get("thumb"), dict) else None
    if isinstance(thumb, str) and WORD_CUE.fullmatch(thumb):  # validate_style cannot see the lines: a word cue is checked against them here
        try:
            parse_cue(thumb, cl, 24)
        except (ValueError, TypeError, IndexError) as e:
            add("style.thumb.at", f"bad cue {thumb!r}: {e}")
    segs = [s.get("id") for s in raw["segments"] if isinstance(s, dict)] if isinstance(raw.get("segments"), list) else []

    def cue(p, v):
        if _num(v) and v < 0:
            add(p, "must be >= 0 seconds, or a cue")
            return
        try:
            parse_cue(v, cl, 24)
        except (ValueError, TypeError, IndexError) as e:
            add(p, f"bad cue {v!r}: {e}")

    def number(p, v, lo, hi, what):
        if not (_num(v) and lo <= v <= (hi if hi is not None else v)):
            add(p, f"must be a number {what}")

    def cues(key, allowed):
        v = au.get(key)
        if v is None:
            return []
        if not isinstance(v, list):
            add(f"audio.{key}", "must be a list of cues" + (" (or one file name)" if key == "music" else ""))
            return []
        ok = []
        for i, c in enumerate(v):
            p = f"audio.{key}[{i}]"
            if not isinstance(c, dict):
                add(p, "must be an object")
                continue
            ok.append((p, c))
            for k in c:
                if k not in allowed:
                    add(f"{p}.{k}", f"unknown field (valid: {', '.join(allowed)})")
            if "gain" in c:
                number(f"{p}.gain", c["gain"], -120, 24, "of dB from -120 to 24")
            for k in ("offset", "fade_in", "fade_out"):
                if k in c:
                    number(f"{p}.{k}", c[k], 0, None, ">= 0 (seconds)")
            if "loop" in c and not isinstance(c["loop"], bool):
                add(f"{p}.loop", "must be true or false")
            if "duck" in c:
                number(f"{p}.duck", c["duck"], 0, 60, "of dB from 0 to 60 (0 = no ducking)")
            if "pan" in c:
                number(f"{p}.pan", c["pan"], -1, 1, "from -1 (left) to 1 (right)")
            if "file" in c or key != "beds":
                e = _rel_file(f"{p}.file", c.get("file"))
                if e:
                    errs.append(e)
            if "until" in c and "at" in c and (_num(c["at"]), _num(c["until"])) == (True, True) and c["until"] <= c["at"]:
                add(f"{p}.until", "must be later than at")
            for k in ("at", "until"):
                if k in c:
                    cue(f"{p}.{k}", c[k])
            if key != "beds" and "at" not in c:
                add(f"{p}.at", "required (seconds or a cue such as line:3)")
        return ok

    if isinstance(au.get("music"), (list, type(None), str)):
        if isinstance(au.get("music"), list):
            cues("music", MUSIC_KEYS)
    else:
        add("audio.music", "must be null, one file name, or a list of cues")
    cues("sfx", SFX_KEYS)
    for p, c in cues("beds", BED_KEYS):
        if ("file" in c) == ("ambience" in c):
            add(p, f"needs exactly one of file or ambience ({', '.join(BED_AMBIENCE)})")
        elif "ambience" in c and c["ambience"] not in BED_AMBIENCE:
            add(f"{p}.ambience", f"must be one of {', '.join(BED_AMBIENCE)}")
        if "segment" in c:
            if "at" in c or "until" in c:
                add(f"{p}.segment", "replaces at and until: give a segment, or at/until, not both")
            if c["segment"] not in segs:
                add(f"{p}.segment", f"unknown segment {c['segment']!r} (declared segments: {', '.join(map(str, segs)) or 'none'}) -> declare it in the top-level segments")
    return errs


def validate_style_sound(st):
    """Errors for the style.captions and style.audio keys that SPEC 12 adds."""
    errs = []
    cap, au = st.get("captions"), st.get("audio")
    if isinstance(cap, dict):
        for k in ("emphasis_color", "highlight_color"):
            if k in cap and not (isinstance(cap[k], str) and HEX.match(cap[k])):
                errs.append(f"style.captions.{k}: must be #rrggbb")
        if "break_before" in cap and not (isinstance(cap["break_before"], list) and all(isinstance(w, str) and norm_word(w) for w in cap["break_before"])):
            errs.append("style.captions.break_before: must be a list of words a caption line may break before")
    for g, d in (("captions", cap), ("audio", au)):
        if not isinstance(d, dict):
            continue
        for k, v in d.items():
            if (g, k) in STYLE_RANGES and (g, k) in (("captions", "emphasis_scale"), ("audio", "duck_depth"), ("audio", "duck_attack"),
                                                   ("audio", "duck_release"), ("audio", "onset_threshold")):
                lo, hi, _ = STYLE_RANGES[g, k]
                if not (_num(v) and lo <= v <= hi) and not ((g, k) == ("audio", "onset_threshold") and v is None):
                    errs.append(f"style.{g}.{k}: must be a number from {lo} to {hi}" + (" or null (no trimming)" if k == "onset_threshold" else ""))
    return errs


def sound_file_errors(raw, root):
    """Errors for sound files named in audio.music cues, sfx and beds that are missing, or whose real path (symlinks resolved) is outside the
    episode folder (SPEC 12.1). The single-file audio.music string keeps its old rules: existing episodes may point anywhere."""
    au = raw.get("audio") if isinstance(raw.get("audio"), dict) else {}
    base, errs = Path(root).resolve(), []

    def inside(p):
        return p.resolve().is_relative_to(base)
    for key in ("music", "sfx", "beds"):
        for i, c in enumerate(au.get(key) if isinstance(au.get(key), list) else []):
            f = c.get("file") if isinstance(c, dict) else None
            if not isinstance(f, str):
                continue
            if not (base / f).is_file():
                errs.append(f"audio.{key}[{i}].file: {f} not found in {root} -> put the file there, or: stickman set <dir> 'audio.{key}[{i}].file=<path>'")
            elif not inside(base / f):
                errs.append(f"audio.{key}[{i}].file: {f} resolves outside the episode folder (a symlink?) -> copy the file into the folder")
    return errs


def sound_warnings(raw):
    """Warnings ('path: message -> fix') for lines whose alignment has another number of words than the spoken text"""
    out = []
    for i, ln in enumerate(raw.get("lines") if isinstance(raw.get("lines"), list) else []):
        if isinstance(ln, dict) and isinstance(ln.get("text"), str) and isinstance(ln.get("alignment"), list) and not _alignment_errs("", ln["alignment"]):
            n = len([w for w in re.sub(r"\[[^\]]*\]", "", ln["text"]).split() if re.search(r"\w", w)])
            if n != len(ln["alignment"]):
                out.append(f"lines[{i}].alignment: {len(ln['alignment'])} aligned words but the spoken text has {n} -> check that the alignment belongs to this text "
                           f"(word cues count alignment words; captions share the time out when `display` differs)")
    return out


def uses_sets(world_sets, blocking, shots, lines):
    """does the episode use v3 sets (SPEC 10): world.sets, blocking, set/cam on explicit shots or a set: focus on a line"""
    return bool(world_sets or blocking or (isinstance(shots, list) and any(isinstance(s, dict) and (s.get("type") == "set" or "set" in s or "cam" in s) for s in shots))
                or any(isinstance(ln, dict) and str(ln.get("focus", "")).startswith("set:") for ln in lines or ()))


class Track:
    """Cast timeline built from `blocking` (SPEC 10.2): set, visibility and pose of every cast member at any frame."""

    def __init__(self, ids):
        self.ids = list(ids)
        self.loc = {c: [(0, "street")] for c in self.ids}  # (frame, set id | None), later entries win ties
        self.vis = {c: [(0, True)] for c in self.ids}
        self.pose = {c: [(0, "stand")] for c in self.ids}
        self.keys = {c: [] for c in self.ids}  # engine scale keys (frame, visible)
        self.spans = {c: [] for c in self.ids}  # effect spans (start, end): the effect owns the scale channel in [start, end)
        self.entries, self.arrivals = [], []  # scene.json blocking entries; (frame, set) for every place into a different set

    @staticmethod
    def _at(lst, f):
        return ([v for t, v in sorted(lst, key=lambda x: x[0]) if t <= f] or [lst[0][1]])[-1]

    def set_at(self, c, f):
        return self._at(self.loc[c], f)

    def visible_at(self, c, f):
        return self._at(self.vis[c], f)

    def pose_at(self, c, f):
        return self._at(self.pose[c], f)

    def present(self, st, f):
        """cast ids in set `st` and visible at frame f, in cast order"""
        return [c for c in self.ids if self.set_at(c, f) == st and self.visible_at(c, f)]

    def scale_keys(self, c):
        """[[frame, 0|1]] visibility keys outside effect spans (empty = never touched, no keys needed)"""
        by = {0: True}
        for f, v in sorted(self.keys[c], key=lambda k: k[0]):
            if not any(a <= f < b for a, b in self.spans[c]):
                by[f] = v
        out = []
        for f in sorted(by):
            if not out or out[-1][1] != by[f]:
                out.append([f, int(by[f])])
        return out if len(out) > 1 else []


def hidden(info, key, name):
    """the tail of an unknown mark/cam message when the set has it only for other params: ' ("sofa" exists only with dressing = home)'"""
    note = library.hidden_note(info, key, name) if name in (info.get("meta") or {}).get(key, {}) else ""
    return f" ({name!r} exists {note})" if note else ""


def blocking_track(blocking, cast_ids, sets, index, lines, fps, strict=True, preroll=STYLE_DEFAULTS["shots"]["preroll"], inst=None):
    """Validate `blocking` and replay it -> (Track, errors). `sets` maps set id -> library set id (street included), `index` is
    library.scan()[0]. strict=False only checks each entry on its own (cue order needs the real timeline: plan re-runs it strict)."""
    errs, tr = [], Track(cast_ids)
    add = lambda path, msg: errs.append(f"{path}: {msg}")
    marks = lambda st: {**library.listed(index.get(sets[st], {}), "marks", (inst or {}).get(st)), **({"home": "the cast member's own spot"} if st == "street" else {})}

    def ref(p, v, nullable):
        """"<set>.<mark>" -> (set, mark); None for a null place; False (error added) otherwise"""
        if v is None and nullable:
            return None
        st, _, mk = v.partition(".") if isinstance(v, str) else ("", "", "")
        if not mk:
            add(p, "must be \"<set>.<mark>\"" + (" or null (hidden)" if nullable else ""))
        elif st not in sets:
            add(p, f"unknown set \"{st}\" (sets: {', '.join(sets)})")
        elif mk not in marks(st):
            add(p, f"unknown mark \"{mk}\" in set {st} (marks: {', '.join(marks(st))})" + hidden(index.get(sets[st], {}), "marks", mk))
        else:
            return (st, mk)
        return False

    ents = []
    for i, e in enumerate(blocking):
        p = f"blocking[{i}]"
        if not isinstance(e, dict):
            add(p, "must be an object {at, place|walk|pose|effect}")
            continue
        for k in e:
            if k not in BLOCK_KEYS:
                add(f"{p}.{k}", f"unknown field (valid: {', '.join(BLOCK_KEYS)})")
        if not any(k in e for k in BLOCK_KINDS):
            add(p, "needs at least one of place, walk, pose, effect")
        try:
            f = max(parse_cue(e.get("at"), lines, fps, preroll), 0)
        except (ValueError, TypeError, IndexError) as x:
            add(f"{p}.at", f"bad cue {e.get('at')!r}: {x}")
            continue
        ent = dict(i=i, frame=f, place={}, walk={}, pose={})
        for kind in ("place", "walk", "pose"):
            if kind not in e:
                continue
            if not isinstance(e[kind], dict) or not e[kind]:
                add(f"{p}.{kind}", "must be an object of cast id -> " + ("stand|sit" if kind == "pose" else "\"<set>.<mark>\""))
                continue
            for cid, x in e[kind].items():
                w = f"{p}.{kind}.{cid}"
                if cid not in cast_ids:
                    add(w, f"unknown cast id \"{cid}\" (cast: {', '.join(cast_ids)})")
                elif kind == "pose":
                    if x in POSES:
                        ent[kind][cid] = x
                    else:
                        add(w, f"must be {' or '.join(POSES)}")
                elif (r := ref(w, x, kind == "place")) is not False:
                    ent[kind][cid] = r
        timed = "walk" in e or "effect" in e
        if "walk" in e and "effect" in e:
            add(p, "walk and effect each take their own dur: use two entries")
        if "dur" in e and timed and not (_num(e["dur"]) and e["dur"] > 0):
            add(f"{p}.dur", "must be a number > 0 (seconds)")
        elif "effect" in e and "dur" not in e:
            add(f"{p}.dur", "required number > 0 (seconds) with effect")
        elif timed and "dur" in e:  # a walk without dur takes distance / natural speed: the engine knows the distance, so it sets the end
            ent["end"] = f + max(round(e["dur"] * fps), 1)
        elif "dur" in e:
            add(f"{p}.dur", "only valid with walk or effect")
        if "effect" in e:
            info = index.get(e["effect"]) if isinstance(e["effect"], str) else None
            if not info or info["kind"] != "effect":
                add(f"{p}.effect", f"unknown effect {e['effect']!r} (effects: {', '.join(k for k, v in index.items() if v['kind'] == 'effect')}) -> run: stickman library list --kind effect")
            else:
                if e.get("on") not in cast_ids:
                    add(f"{p}.on", f"required cast id for effect (cast: {', '.join(cast_ids)})")
                if not isinstance(e.get("params", {}), dict):
                    add(f"{p}.params", "must be an object")
                else:
                    for m in library.resolve_params(info["meta"], e.get("params"))[1]:
                        add(f"{p}.params", m)
                ent.update(effect=e["effect"], on=e.get("on"), params=e.get("params", {}), reveals=bool(info["meta"].get("reveals")), hides=bool(info["meta"].get("hides")))
        else:
            for k in ("on", "params"):
                if k in e:
                    add(f"{p}.{k}", "only valid with effect")
        # a cast placed or posed at line:1 is the opening picture: on screen from frame 0, not after the lead-in (a hide, walk or effect keeps its cue)
        ent["opening"] = e.get("at") == "line:1" and bool(ent["place"] or ent["pose"]) and not {"walk", "effect"} & e.keys() and None not in ent["place"].values()
        ents.append(ent)
    op = [t["frame"] for t in ents if t["opening"]]
    if op and not errs and op[0] == min(t["frame"] for t in ents):  # not past an entry that comes before line 1 (an earlier explicit state)
        # who keeps the cue: anyone an effect acts on there (a teleport_in must not show them standing there first), and anyone an earlier entry in the list hides or walks there
        kept = {t["on"] for t in ents if "effect" in t and t["frame"] == op[0]}
        for t in [t for t in ents if t["frame"] == op[0]]:
            who = {*t["place"], *t["walk"], *t["pose"]}
            if t["opening"] and not who & kept:
                t["frame"] = 0
            else:
                kept |= who
    if errs or not strict:
        return tr, errs

    for ent in sorted(ents, key=lambda t: (t["frame"], t["i"])):  # cue order, list order on ties
        f, p = ent["frame"], f"blocking[{ent['i']}]"
        reveal_on = ent["on"] if ent.get("reveals") else None
        for cid, r in ent["place"].items():
            if r is not None and tr.set_at(cid, f) != r[0]:
                tr.arrivals.append((f, r[0]))
            shown = r is not None and reveal_on != cid  # a reveals effect in the same entry shows them instead
            tr.loc[cid].append((f, r and r[0]))
            tr.vis[cid].append((f, shown))
            tr.keys[cid].append((f, shown))
        for cid, r in ent["walk"].items():
            if not tr.visible_at(cid, f):
                add(f"{p}.walk.{cid}", f"{cid} is hidden at this cue -> place them somewhere first")
            elif r[0] != tr.set_at(cid, f):
                add(f"{p}.walk.{cid}", f"walk cannot cross sets: {cid} is in {tr.set_at(cid, f)}, {r[0]}.{r[1]} is in {r[0]} -> use place (a cut)")
        for cid, x in ent["pose"].items():
            if tr.visible_at(cid, f):
                tr.pose[cid].append((f, x))
            else:
                add(f"{p}.pose.{cid}", f"{cid} is hidden at this cue -> place them somewhere first")
        if "effect" in ent:
            cid, end = ent["on"], ent["end"]
            vis = tr.visible_at(cid, f)
            if any(a < end and f < b for a, b in tr.spans[cid]):
                add(f"{p}.effect", f"overlaps another effect on {cid} (an effect owns the scale channel in its span)")
            tr.spans[cid].append((f, end))
            if ent["reveals"]:
                if vis:  # hidden just before the effect starts
                    tr.vis[cid].append((max(f - 1, 0), False))
                    tr.keys[cid].append((max(f - 1, 0), False))
                tr.vis[cid].append((end, True))
                tr.keys[cid].append((end, True))
            elif not vis:
                add(f"{p}.effect", f"{cid} is hidden at this cue: only effects that reveal (\"reveals\": true, e.g. teleport_in) work on a hidden character")
            elif ent["hides"]:
                tr.vis[cid].append((end, False))
                tr.keys[cid].append((end, False))
        for kind in ("place", "walk", "pose"):
            if ent[kind]:
                tr.entries.append(dict(frame=f, **{kind: {c: (list(v) if isinstance(v, tuple) else v) for c, v in ent[kind].items()}}, **({"i": ent["i"], **({"end": ent["end"]} if "end" in ent else {})} if kind == "walk" else {})))
        if "effect" in ent:
            tr.entries.append(dict(frame=f, effect=ent["effect"], on=ent["on"], end=ent["end"], params=ent["params"]))
    return tr, errs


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
    errs = validate(raw) or sound_file_errors(raw, root)
    if not errs and (raw.get("graphics") or isinstance(raw.get("style"), dict) and "graphics" in raw["style"]):
        from . import graphics
        errs = graphics.file_errors(raw, root)  # the files the graphics name must exist (needs the folder)
    if errs:
        raise CliError("episode.json is invalid:\n  " + "\n  ".join(errs) +
                       f"\n-> fix with: stickman set {q(str(root))} <path>=<value>  (or edit {q(str(root / 'episode.json'))})")
    c = {k: _merge(DEFAULTS[k], raw.get(k, {})) for k in ("shot_rules", "captions", "audio", "grade", "render")}
    schema = schema_of(raw)
    c["schema"], c["assets"] = schema, raw.get("assets", {})
    c["style"] = _deep_merge(_deep_merge(STYLE_DEFAULTS, SCHEMA2_STYLE if schema == 2 else {}), raw.get("style", {}))
    rs = raw.get("style") if isinstance(raw.get("style"), dict) else {}
    if (rs.get("graphics") or {}).get("look") == "sticker" and "font" not in (rs.get("captions") or {}):  # the sticker look's captions use its bundled font unless the episode names one
        c["style"]["captions"]["font"] = "Fredoka"
    cast_raw = raw.get("cast", {})
    c["captions"]["colors"] = {cid: (raw.get("captions", {}).get("colors", {}).get(cid) or CAST_COLORS[i % len(CAST_COLORS)])
                               for i, cid in enumerate(cast_raw)}
    nar = raw.get("narrator")
    c["narrator"] = dict(name=nar.get("name", "Narrator"), voice=nar.get("voice")) if nar is not None else None
    if nar is not None:
        c["captions"]["colors"][NARRATOR] = raw.get("captions", {}).get("colors", {}).get(NARRATOR) or "#ffffff"
    c.update(root=root, title=raw["title"], slug=raw.get("slug") or slugify(raw["title"]),
             format=raw.get("format", "vertical"), fps=raw.get("fps", 24), seed=(raw.get("engine") or {}).get("seed", raw.get("seed", 3)),
             shots=raw.get("shots", "auto"), beats=raw.get("beats", []), cards=raw.get("cards", []), segments=raw.get("segments"))
    c["width"], c["height"] = FORMATS[c["format"]]
    c["profiles"] = {k: {**v, **raw.get("output", {}).get("profiles", {}).get(k, {})}
                     for k, v in default_profiles(c["format"], c["fps"], c["render"]["samples"]).items()}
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
    ws = w.get("sets", {})
    idx = library.scan()[0] if ws else {}
    c["sets"] = [dict(id=sid, use=s["use"], params=library.resolve_params(idx[s["use"]]["meta"], s.get("params"))[0]) for sid, s in ws.items()]
    c["blocking"] = raw.get("blocking", [])
    c["graphics"] = raw.get("graphics") or []
    cr = w.get("crowd", {})
    c["crowd"] = dict(count=cr.get("count", 0), spread=cr.get("spread", "street"), looks=cr.get("looks", "mixed"),
                      seed=cr.get("seed", c["seed"] + 1))
    c["cast"] = [dict(id=cid, name=ce.get("name", cid.title()), look=resolve_look(ce), voice=ce.get("voice"), preset=ce.get("preset", next(iter(preset_file("characters")))),
                      x=ce.get("x"), turn=ce.get("turn", 30), acting=ce.get("acting") or {}) for cid, ce in cast_raw.items()]
    c["lines"] = [dict(index=i + 1, who=ln["who"], text=ln["text"], audio=ln.get("audio"), gap_after=ln.get("pause_after", ln.get("gap_after")),
                       focus=ln.get("focus"), display=ln.get("display"), id=ln.get("id") or f"L{i + 1:02d}")
                  for i, ln in enumerate(raw["lines"])]
    for cl, rl in zip(c["lines"], raw["lines"]):  # SPEC 12: per-line gain (dB), word alignment, caption emphasis
        cl.update(gain=rl.get("gain"), alignment=rl.get("alignment"), emphasis=rl.get("emphasis"))
    b = root / "build"
    c["paths"] = dict(build=b, audio=root / "audio", manifest=root / "audio" / "manifest.json", wav=b / "dialogue.wav",
                      timeline=b / "timeline.json", scene=b / "scene.json", ass=b / "captions.ass", frames=b / "frames",
                      stills=b / "stills", sheet=b / "sheet.png", log=b / "blender.log", out=root / "out",
                      mp4=root / "out" / f"{c['slug']}.mp4", episode=root / "episode.json")
    return c
