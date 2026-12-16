"""Graphics layer (SPEC 13): the `graphics` list of episode.json, its validation, style tokens, anchors, timing and the per-frame STATE of every
element. Pure functions: no browser, no Blender, no ffmpeg here. The renderer (gfx_render.py) only draws the states this module computes."""
import copy
import hashlib
import json
import math
import re
from pathlib import Path

from . import config as C, library

ELEMENTS = {  # type -> allowed fields beyond COMMON, required fields; `items` names what steps and `reveal` build up one by one
    "title": dict(fields=("text", "sub"), req=("text",), items="words"),
    "chapter": dict(fields=("text", "sub", "number"), req=("text",), items="words"),
    "lower_third": dict(fields=("text", "sub"), req=("text",), items="words"),
    "label": dict(fields=("text",), req=("text",), items="words"),
    "callout": dict(fields=("text", "target"), req=("text", "target"), items="words"),
    "arrow": dict(fields=("from", "to"), req=("from", "to"), vector=True),
    "line": dict(fields=("from", "to"), req=("from", "to"), vector=True),
    "box": dict(fields=("text",), req=(), items="words"),
    "circle": dict(fields=("text",), req=(), items="words"),
    "bracket": dict(fields=("from", "to", "text", "side", "depth"), req=("from", "to"), vector=True),
    "highlight": dict(fields=("text",), req=(), items="words"),
    "image": dict(fields=("src", "licence", "alt"), req=("src", "licence")),
    "counter": dict(fields=("text", "count"), req=("count",), items="values"),
    "bar_chart": dict(fields=("data", "max", "format", "value_labels"), req=("data",), items="data"),
    "line_chart": dict(fields=("data", "max", "min", "format", "value_labels"), req=("data",), items="data"),
    "diagram": dict(fields=("nodes", "edges", "layout"), req=("nodes",), items="nodes"),
    "timeline": dict(fields=("events",), req=("events",), items="events"),
}
COMMON = ("id", "type", "at", "until", "anchor", "mode", "in", "out", "steps", "emphasize", "move", "transform", "style", "template", "params", "reveal", "size", "plate")
MODES = ("overlay", "board")
VERBS_IN = ("cut", "fade", "scale", "draw_on", "type_on")
VERBS_OUT = VERBS_IN
TEXT_TYPES = ("title", "chapter", "lower_third", "label", "callout", "highlight", "counter", "box", "circle")  # type_on and underline need text
EMPHASIS = ("pulse", "underline", "color")
REVEALS = ("together", "sequence")
LAYOUTS = ("row", "column", "grid", "ring", "explicit")
SIDES = ("left", "right")
OFFSCREEN = ("hold", "hide")
GRID = {  # cell -> (fx, fy, px, py): the cell point as a fraction of the safe area, and the pivot of the element box placed on it
    "top": (0.5, 0, 0.5, 0), "bottom": (0.5, 1, 0.5, 1), "left": (0, 0.5, 0, 0.5), "right": (1, 0.5, 1, 0.5), "center": (0.5, 0.5, 0.5, 0.5),
    "upper_third": (0.5, 1 / 6, 0.5, 0.5), "lower_third": (0.5, 5 / 6, 0.5, 0.5),
    "top_left": (0, 0, 0, 0), "top_right": (1, 0, 1, 0), "bottom_left": (0, 1, 0, 1), "bottom_right": (1, 1, 1, 1)}
ANCHOR_PARTS = ("head", "head_top", "hand_left", "hand_right")
DEFAULT_PIVOT_3D = (0.5, 1.0)  # a label sits above its 3D anchor
EASES = ("linear", "in_quad", "out_quad", "in_out_quad", "in_cubic", "out_cubic", "in_out_cubic", "out_back")
ROLES = ("title", "label", "body", "number")
ID = C.LINE_ID
TOKENS = dict(
    font=dict(family="sans-serif", files=[]),
    weights=dict(title=700, label=600, body=400, number=700),
    sizes=dict(title=84, label=44, body=38, number=96),
    colors=dict(ink="#000000", paper="#ffffff", accent="#1a56db", muted="#555555", board=None),
    stroke=6, radius=16, shadow=False, plate=True, plate_contrast=4.5,
    ease="in_out_cubic", dur_in=0.4, dur_out=0.3, dur_step=0.35, min_size=0.6,
    safe_area=dict(left=5, right=5, top=5, bottom=5), offscreen="hide", captions_on_top=True, browser=None)
GLOBAL_ONLY = ("browser", "captions_on_top", "safe_area")  # not allowed in an item's own `style`
DEFAULT_SIZE = dict(box=(40, 12), circle=(30, 30), highlight=(40, 8), image=(40, 20), bar_chart=(80, 30), line_chart=(80, 30), diagram=(88, 40), timeline=(88, 22))


class GraphicsError(ValueError):
    pass


# ---------------------------------------------------------------- easing
def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def ease(name, u):
    """easing functions of the progress u in 0..1 (clamped); all map 0 -> 0 and 1 -> 1"""
    u = clamp(u)
    if name == "linear":
        return u
    if name == "in_quad":
        return u * u
    if name == "out_quad":
        return 1 - (1 - u) ** 2
    if name == "in_out_quad":
        return 2 * u * u if u < 0.5 else 1 - (-2 * u + 2) ** 2 / 2
    if name == "in_cubic":
        return u ** 3
    if name == "out_cubic":
        return 1 - (1 - u) ** 3
    if name == "in_out_cubic":
        return 4 * u ** 3 if u < 0.5 else 1 - (-2 * u + 2) ** 3 / 2
    if name == "out_back":
        c1 = 1.70158
        return 1 + (c1 + 1) * (u - 1) ** 3 + c1 * (u - 1) ** 2
    raise ValueError(f"unknown ease {name!r}")


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_any(a, b, t):
    return [lerp(x, y, t) for x, y in zip(a, b)] if isinstance(a, (list, tuple)) else lerp(a, b, t)


def chain(f, base, entries, fps, ease_default):
    """value at frame f of a sequence of animations: entries [{at (frame), dur (s), ease, to}] sorted by `at`; each runs from the previous target (the base first)"""
    cur, val = base, base
    for e in sorted(entries, key=lambda e: e["at"]):
        if f < e["at"]:
            break
        d = e.get("dur", 0) * fps
        val = lerp_any(cur, e["to"], 1.0 if d <= 0 else ease(e.get("ease") or ease_default, (f - e["at"]) / d))
        cur = e["to"]
    return val


# ---------------------------------------------------------------- style tokens
def merge_tokens(*layers):
    out = copy.deepcopy(TOKENS)
    for lay in layers:
        out = C._deep_merge(out, lay or {})
    if not out["colors"].get("board"):
        out["colors"]["board"] = out["colors"]["paper"]
    return out


def css_family(family):
    gen = ("serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui")
    return ", ".join(n if n in gen else f'"{n}"' for n in (x.strip() for x in family.split(",")) if n)


def validate_tokens(tree, path, item=False):
    """errors for a `style.graphics` tree (the episode's) or an item's own `style` (item=True: no global-only keys)"""
    errs = []
    if not isinstance(tree, dict):
        return [f"{path}: must be an object"]
    isn = C._num
    for k, v in tree.items():
        p = f"{path}.{k}"
        if k not in TOKENS or (item and k in GLOBAL_ONLY):
            errs.append(f"{p}: unknown field (valid: {', '.join(k for k in TOKENS if not (item and k in GLOBAL_ONLY))})")
        elif k in ("weights", "sizes", "colors", "safe_area", "font"):
            if not isinstance(v, dict):
                errs.append(f"{p}: must be an object")
                continue
            for kk, vv in v.items():
                pp = f"{p}.{kk}"
                if kk not in TOKENS[k]:
                    errs.append(f"{pp}: unknown field (valid: {', '.join(TOKENS[k])})")
                elif k == "weights" and not (isinstance(vv, int) and not isinstance(vv, bool) and 100 <= vv <= 900):
                    errs.append(f"{pp}: must be an integer from 100 to 900")
                elif k == "sizes" and not (isn(vv) and 8 <= vv <= 400):
                    errs.append(f"{pp}: must be a size in px (at 1080 px short side) from 8 to 400")
                elif k == "colors" and not (vv is None and kk == "board" or isinstance(vv, str) and C.HEX.match(vv)):
                    errs.append(f"{pp}: must be #rrggbb" + (" or null (the paper colour)" if kk == "board" else ""))
                elif k == "safe_area" and not (isn(vv) and 0 <= vv < 40):
                    errs.append(f"{pp}: must be a percentage from 0 to 40")
                elif k == "font" and kk == "family" and not (isinstance(vv, str) and re.fullmatch(r"[A-Za-z0-9 ,._-]{1,120}", vv)):
                    errs.append(f"{pp}: must be a font family name (letters, digits, space, comma, dot, dash)")
                elif k == "font" and kk == "files":
                    if item:
                        errs.append(f"{pp}: font files are set in style.graphics only")
                    elif not isinstance(vv, list):
                        errs.append(f"{pp}: must be a list of {{file, weight, licence}}")
                    else:
                        for i, ff in enumerate(vv):
                            q = f"{pp}[{i}]"
                            if not isinstance(ff, dict):
                                errs.append(f"{q}: must be an object {{file, weight, licence}}")
                                continue
                            errs += [f"{q}.{x}: unknown field (valid: file, weight, style, licence, source)" for x in ff if x not in ("file", "weight", "style", "licence", "source")]
                            errs += _path_errs(f"{q}.file", ff.get("file"))
                            if not (isinstance(ff.get("licence"), str) and ff["licence"].strip()):
                                errs.append(f"{q}.licence: required: the font's licence (e.g. its SPDX name) -> add \"licence\"")
                            if "weight" in ff and not (isinstance(ff["weight"], int) and 100 <= ff["weight"] <= 900):
                                errs.append(f"{q}.weight: must be an integer from 100 to 900")
                            if "style" in ff and ff["style"] not in ("normal", "italic"):
                                errs.append(f"{q}.style: must be normal or italic")
        elif k in ("stroke", "radius") and not (isn(v) and 0 <= v <= 100):
            errs.append(f"{p}: must be a number from 0 to 100 (px at 1080 px short side)")
        elif k == "plate" and not (isinstance(v, bool) or v == "auto"):
            errs.append(f"{p}: must be true, false or \"auto\" (auto: a plate only where the text would be hard to read without one)")
        elif k in ("shadow", "captions_on_top") and not isinstance(v, bool):
            errs.append(f"{p}: must be true or false")
        elif k == "plate_contrast" and not (isn(v) and 1 <= v <= 21):
            errs.append(f"{p}: must be a contrast ratio from 1 to 21 (WCAG; `plate: \"auto\"` adds a plate below it)")
        elif k == "ease" and v not in EASES:
            errs.append(f"{p}: must be one of {', '.join(EASES)}")
        elif k in ("dur_in", "dur_out", "dur_step") and not (isn(v) and 0 <= v <= 30):
            errs.append(f"{p}: must be a number of seconds from 0 to 30")
        elif k == "min_size" and not (isn(v) and 0.2 <= v <= 1):
            errs.append(f"{p}: must be a number from 0.2 to 1 (smallest text size as a share of the role's size)")
        elif k == "offscreen" and v not in OFFSCREEN:
            errs.append(f"{p}: must be one of {', '.join(OFFSCREEN)}")
        elif k == "browser" and not (v is None or isinstance(v, str) and v.strip()):
            errs.append(f"{p}: must be a path to a Chrome or Chromium executable, or null (search PATH)")
    return errs


def _path_errs(path, v):
    if not (isinstance(v, str) and v.strip()):
        return [f"{path}: required: a path relative to the episode folder"]
    pp = Path(v)
    if pp.is_absolute() or ".." in pp.parts or "\\" in v or "\0" in v:
        return [f"{path}: must be a relative path inside the episode folder or the library (no .. and no absolute path)"]
    return []


# ---------------------------------------------------------------- validation
_LINES = []  # validate() fills this from the episode, so a word cue is judged against the line's real alignment


def _cue_err(add, path, v, nl=1000):
    try:
        C.parse_cue(v, _LINES + [{"start": 0, "end": 1}] * (nl - len(_LINES)), 24)
        return True
    except (ValueError, TypeError, IndexError) as e:
        add(path, f"bad cue {v!r}: {e}")
        return False


def anchor_key(a):
    """the 3D anchor id the engine exports for anchor dict `a` (None for a grid anchor)"""
    if "cast" in a:
        return f"cast:{a['cast']}:{a['part']}"
    return f"prop:{a['prop']}" if "prop" in a else None


def validate_anchor(add, path, a, cast_ids, sets, allow_pivot=True):
    if not isinstance(a, dict):
        return add(path, "must be an object: {\"grid\": \"lower_third\"} or {\"cast\": \"<cast id>\", \"part\": \"head\"} or {\"prop\": \"<set id>.<part>\"}")
    keys = [k for k in ("grid", "cast", "prop") if k in a]
    if len(keys) != 1:
        return add(path, "needs exactly one of grid, cast, prop -> e.g. {\"grid\": \"center\"}")
    allowed = {"grid": ("grid", "x", "y", "pivot"), "cast": ("cast", "part", "dx", "dy", "pivot", "offscreen"), "prop": ("prop", "dx", "dy", "pivot", "offscreen")}[keys[0]]
    for k in a:
        if k not in allowed:
            add(f"{path}.{k}", f"unknown field (valid: {', '.join(allowed)})")
    if "grid" in a and a["grid"] not in GRID:
        add(f"{path}.grid", f"must be one of {', '.join(GRID)}")
    if "cast" in a:
        if a["cast"] not in cast_ids:
            add(f"{path}.cast", f"unknown cast id {a['cast']!r} (valid: {', '.join(cast_ids) or 'none'})")
        if a.get("part") not in ANCHOR_PARTS:
            add(f"{path}.part", f"required, one of {', '.join(ANCHOR_PARTS)}")
    if "prop" in a and not (isinstance(a["prop"], str) and re.fullmatch(r"[a-z0-9_]+\.[A-Za-z0-9_]+", a["prop"])):
        add(f"{path}.prop", "must be \"<set id>.<part name>\" (a part the set's build.py returns; the street is set `street`)")
    elif "prop" in a and a["prop"].split(".")[0] not in sets:
        add(f"{path}.prop", f"unknown set {a['prop'].split('.')[0]!r} (valid: {', '.join(sets)})")
    elif "prop" in a and isinstance(sets, dict) and sets[a["prop"].split(".")[0]] is not None:  # the set lists its parts: the name must be one it has for its params
        from . import camera
        sid, name = a["prop"].split(".")
        info, have = sets[sid]
        if not camera.part_listed(have, name):
            add(f"{path}.prop", f"set {sid} has no part {name!r} (parts: {', '.join(have) or 'none'})" + C.hidden(info, "parts", name))
    for k in ("x", "y", "dx", "dy"):
        if k in a and not (C._num(a[k]) and -200 <= a[k] <= 200):
            add(f"{path}.{k}", "must be a percentage from -200 to 200 (of the frame width for x and dx, of the height for y and dy)")
    if "pivot" in a and not (isinstance(a["pivot"], list) and len(a["pivot"]) == 2 and all(C._num(v) and 0 <= v <= 1 for v in a["pivot"])):
        add(f"{path}.pivot", "must be [px, py], each 0 to 1: the point of the element's box that sits on the anchor")
    if "offscreen" in a and a["offscreen"] not in OFFSCREEN:
        add(f"{path}.offscreen", f"must be one of {', '.join(OFFSCREEN)}")


def find_browser(raw_style=None, env=None):
    from . import gfx_render
    return gfx_render.find_browser((raw_style or {}).get("browser"), env)


def validate(raw):
    """errors ('path: message -> fix') for the top-level `graphics` list and `style.graphics`: structure, cues, anchors, content. No browser and no file access."""
    errs = []
    add = lambda path, msg: errs.append(f"{path}: {msg}")
    _LINES[:] = C.cue_lines(raw)
    st = (raw.get("style") or {}).get("graphics") if isinstance(raw.get("style"), dict) else None
    if st is not None:
        errs += validate_tokens(st, "style.graphics")
    gl = raw.get("graphics")
    if gl is None:
        return errs
    if not isinstance(gl, list) or not gl:
        return errs + ["graphics: must be a non-empty list of graphic items -> e.g. [{\"id\": \"t1\", \"type\": \"title\", \"text\": \"Hello\", \"at\": 0, \"until\": 3}]"]
    cast_ids = list(raw["cast"]) if isinstance(raw.get("cast"), dict) else []
    ws = raw["world"]["sets"] if isinstance(raw.get("world"), dict) and isinstance(raw["world"].get("sets"), dict) else {}
    idx = library.scan()[0]
    sets = {}  # set id -> (library entry, the parts it has for its params), or None when the asset lists no parts (any name passes, the build decides)
    for sid, use, prm in [("street", "street", None)] + [(k, v.get("use"), v.get("params")) for k, v in ws.items() if isinstance(v, dict)] + [(k, None, None) for k, v in ws.items() if not isinstance(v, dict)]:
        info = idx.get(use) if isinstance(use, str) else None
        sets[sid] = (info, library.listed(info, "parts", prm)) if info and "parts" in info["meta"] else None
    lib = scan_templates()
    seen = set()
    for i, g in enumerate(gl):
        p = f"graphics[{i}]"
        if not isinstance(g, dict):
            add(p, "must be an object")
            continue
        typ = g.get("type")
        if typ not in ELEMENTS:
            add(f"{p}.type", f"required, one of {', '.join(ELEMENTS)}")
            continue
        spec = ELEMENTS[typ]
        for k in g:
            if k not in COMMON and k not in spec["fields"]:
                add(f"{p}.{k}", f"unknown field for type {typ} (valid: {', '.join(COMMON + spec['fields'])})")
        if not (isinstance(g.get("id"), str) and ID.match(g["id"])):
            add(f"{p}.id", "required: a unique name [A-Za-z0-9][A-Za-z0-9_-]{0,31}")
        elif g["id"] in seen:
            add(f"{p}.id", f"\"{g['id']}\" is used twice -> graphic ids must be unique")
        else:
            seen.add(g["id"])
        for k in spec["req"]:
            if k not in g:
                add(f"{p}.{k}", f"required for type {typ}")
        cues = {}
        for k in ("at", "until"):
            if k not in g:
                add(f"{p}.{k}", "required: a cue (seconds, \"line:3\", \"line:3+40%\", \"line:3+1.5s\")" + (" -> `until` is the moment the graphic is gone again" if k == "until" else ""))
            elif _cue_err(add, f"{p}.{k}", g[k]):
                cues[k] = g[k]
        if len(cues) == 2 and all(C._num(v) for v in cues.values()) and cues["until"] <= cues["at"]:
            add(f"{p}.until", "must be later than `at`")
        if g.get("mode", "overlay") not in MODES:
            add(f"{p}.mode", f"must be one of {', '.join(MODES)}")
        if "plate" in g and not (isinstance(g["plate"], bool) or g["plate"] == "auto"):
            add(f"{p}.plate", "must be true, false or \"auto\" (auto: a plate only where the text would be hard to read without one)")
        if "anchor" in g:
            validate_anchor(add, f"{p}.anchor", g["anchor"], cast_ids, sets)
            if spec.get("vector"):
                add(f"{p}.anchor", f"type {typ} is placed by its own anchors (from/to): remove `anchor`")
        for k in ("from", "to", "target"):
            if k in g and k in spec["fields"] and typ in ("arrow", "line", "bracket", "callout"):
                validate_anchor(add, f"{p}.{k}", g[k], cast_ids, sets)
        if "size" in g:
            sz = g["size"]
            if not (isinstance(sz, dict) and sz and all(k in ("w", "h") for k in sz) and all(C._num(v) and 1 <= v <= 100 for v in sz.values())):
                add(f"{p}.size", "must be an object {w, h}: percentages of the frame width and height, 1 to 100")
        for k, verbs in (("in", VERBS_IN), ("out", VERBS_OUT)):
            if k in g:
                v = g[k]
                if not isinstance(v, dict):
                    add(f"{p}.{k}", "must be an object {verb, dur, ease}")
                    continue
                for kk in v:
                    if kk not in ("verb", "dur", "ease"):
                        add(f"{p}.{k}.{kk}", "unknown field (valid: verb, dur, ease)")
                if v.get("verb") not in verbs:
                    add(f"{p}.{k}.verb", f"required, one of {', '.join(verbs)}")
                elif v["verb"] == "type_on" and typ not in TEXT_TYPES:
                    add(f"{p}.{k}.verb", f"type_on needs a text element ({', '.join(TEXT_TYPES)})")
                if "dur" in v and not (C._num(v["dur"]) and 0 <= v["dur"] <= 30):
                    add(f"{p}.{k}.dur", "must be a number of seconds from 0 to 30")
                if "ease" in v and v["ease"] not in EASES:
                    add(f"{p}.{k}.ease", f"must be one of {', '.join(EASES)}")
        if "reveal" in g and (g["reveal"] not in REVEALS or "items" not in spec):
            add(f"{p}.reveal", f"must be one of {', '.join(REVEALS)}" if "items" in spec else f"type {typ} has nothing to reveal one by one")
        _timed_list(add, p, g, "steps", ("at", "dur", "ease", "value"), spec, typ)
        _timed_list(add, p, g, "emphasize", ("at", "effect", "dur", "item", "amount", "hold"), spec, typ)
        _timed_list(add, p, g, "move", ("at", "to", "dur", "ease"), spec, typ)
        _timed_list(add, p, g, "transform", ("at", "dur", "ease", "scale", "rotate", "opacity", "value", "values"), spec, typ)
        for k, e in enumerate(g.get("move") or []) if isinstance(g.get("move"), list) else ():
            if isinstance(e, dict) and "to" in e:
                validate_anchor(add, f"{p}.move[{k}].to", e["to"], cast_ids, sets)
        if g.get("move") and spec.get("vector"):
            add(f"{p}.move", f"type {typ} cannot move: its from/to anchors place it (use anchors that move)")
        if "style" in g:
            errs += validate_tokens(g["style"], f"{p}.style", item=True)
        tpl = g.get("template", f"gfx_{typ}")
        if tpl not in lib or lib[tpl]["meta"].get("element") != typ:
            add(f"{p}.template", f"unknown graphics template {tpl!r} for {typ} (valid: {', '.join(t for t, v in lib.items() if v['meta'].get('element') == typ) or 'none'})")
        elif "params" in g or True:
            params, perrs = library.resolve_params(lib[tpl]["meta"], g.get("params")) if isinstance(g.get("params", {}), dict) else ({}, [f"params must be an object"])
            errs += [f"{p}.params: {e}" for e in perrs]
        _content_errs(add, p, g, typ)
    return errs


def browser_warning(raw):
    """validation WARNING (not an error: only `graphics`, `render`, `stills`, `animatic` and `mux` need the browser) when graphics are used and no browser is found"""
    st = (raw.get("style") or {}).get("graphics") if isinstance(raw.get("style"), dict) else None
    if not raw.get("graphics") or find_browser(st if isinstance(st, dict) else None) is not None:
        return []
    return ["graphics: a Google Chrome or Chromium will be needed to render the graphics and none was found -> install one, put it on PATH (google-chrome, chromium, chromium-browser, chrome), "
            "or set STICKMAN_CHROME=/path/to/chrome, or style.graphics.browser"]


def file_errors(raw, root):
    """errors for the files the graphics name (images, fonts): each must exist inside the episode folder or the library. Needs the episode folder, so it runs from `resolve` and `validate`, not from `validate(raw)`."""
    from . import gfx_render
    cfg, out, st = dict(root=Path(root).resolve()), [], (raw.get("style") or {}).get("graphics") if isinstance(raw.get("style"), dict) else None
    todo = [(f"graphics[{i}].src", g.get("src")) for i, g in enumerate(raw.get("graphics") or []) if isinstance(g, dict) and g.get("type") == "image"]
    todo += [(f"style.graphics.font.files[{i}].file", f.get("file")) for i, f in enumerate(((st or {}).get("font") or {}).get("files") or []) if isinstance(f, dict)]
    for path, rel in todo:
        if isinstance(rel, str) and not _path_errs(path, rel):  # a bad path was already reported by validate
            try:
                gfx_render.resolve_file(cfg, rel, path)
            except C.CliError as e:
                out.append(str(e))
    return out


def _timed_list(add, p, g, key, fields, spec, typ):
    if key not in g:
        return
    v = g[key]
    if not (isinstance(v, list) and v):
        return add(f"{p}.{key}", "must be a non-empty list of objects")
    if key == "steps" and "items" not in spec:
        return add(f"{p}.{key}", f"type {typ} has nothing to reveal step by step")
    for j, e in enumerate(v):
        q = f"{p}.{key}[{j}]"
        if not isinstance(e, dict):
            add(q, "must be an object")
            continue
        for k in e:
            if k not in fields:
                add(f"{q}.{k}", f"unknown field (valid: {', '.join(fields)})")
        if "at" not in e:
            add(f"{q}.at", "required: a cue")
        else:
            _cue_err(add, f"{q}.at", e["at"])
        if "dur" in e and not (C._num(e["dur"]) and 0 <= e["dur"] <= 60):
            add(f"{q}.dur", "must be a number of seconds from 0 to 60")
        if "ease" in e and e["ease"] not in EASES:
            add(f"{q}.ease", f"must be one of {', '.join(EASES)}")
        if key == "steps" and typ == "counter" and not C._num(e.get("value")):
            add(f"{q}.value", "required for a counter: the number it counts to at this step")
        if key == "steps" and typ != "counter" and "value" in e:
            add(f"{q}.value", "only counters take a value")
        if key == "emphasize":
            if e.get("effect") not in EMPHASIS:
                add(f"{q}.effect", f"required, one of {', '.join(EMPHASIS)}")
            elif e["effect"] == "underline" and typ not in TEXT_TYPES:
                add(f"{q}.effect", f"underline needs a text element ({', '.join(TEXT_TYPES)})")
            if "item" in e and not (isinstance(e["item"], int) and not isinstance(e["item"], bool) and e["item"] >= 0 and spec.get("items") in ("data", "nodes", "events")):
                add(f"{q}.item", "an index (0-based) into the nodes, bars or events; only diagram, bar_chart, line_chart and timeline have items")
            if "amount" in e and not (C._num(e["amount"]) and 0 < e["amount"] <= 2):
                add(f"{q}.amount", "must be a number from 0 to 2 (pulse: extra scale)")
            if "hold" in e and not isinstance(e["hold"], bool):
                add(f"{q}.hold", "must be true or false")
        if key == "transform":
            for k, lo, hi in (("scale", 0.05, 10), ("rotate", -3600, 3600), ("opacity", 0, 1)):
                if k in e and not (C._num(e[k]) and lo <= e[k] <= hi):
                    add(f"{q}.{k}", f"must be a number from {lo} to {hi}")
            if "value" in e and (typ != "counter" or not C._num(e["value"])):
                add(f"{q}.value", "a number, only for counters")
            if "values" in e and not (typ in ("bar_chart", "line_chart") and isinstance(e["values"], list) and all(C._num(x) for x in e["values"])):
                add(f"{q}.values", "a list of numbers, only for bar_chart and line_chart (one per data point)")


def _text_err(add, path, v, req=True, maxlen=400):
    if not (isinstance(v, str) and (v.strip() or not req) and len(v) <= maxlen):
        add(path, f"must be a{' non-empty' if req else ''} string of at most {maxlen} characters")


def _fmt_errs(add, path, f):
    if not isinstance(f, dict):
        return add(path, "must be an object {decimals, thousands, prefix, suffix}")
    for k, v in f.items():
        if k not in ("decimals", "thousands", "prefix", "suffix"):
            add(f"{path}.{k}", "unknown field (valid: decimals, thousands, prefix, suffix)")
        elif k == "decimals" and not (isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 6):
            add(f"{path}.{k}", "must be an integer from 0 to 6")
        elif k != "decimals" and not (isinstance(v, str) and len(v) <= 12):
            add(f"{path}.{k}", "must be a short string")


def _content_errs(add, p, g, typ):
    for k in ("text", "sub", "number", "alt"):
        if k in g:
            _text_err(add, f"{p}.{k}", g[k], req=k == "text" and typ not in ("box", "circle", "highlight", "counter"), maxlen=400 if k != "alt" else 200)
    if typ == "highlight" and "text" not in g and "size" not in g:
        add(f"{p}.text", "a highlight needs `text` (marker behind it) or `size` (marker around a region)")
    if typ == "image":
        errs = _path_errs(f"{p}.src", g.get("src"))
        for e in errs:
            add(*e.split(": ", 1))
        if not (isinstance(g.get("licence"), str) and g["licence"].strip()):
            add(f"{p}.licence", "required: the image's licence or origin (e.g. \"own work\", \"CC0\") -> it is recorded in render_manifest.json")
    if typ == "bracket":
        if g.get("side", "left") not in SIDES:
            add(f"{p}.side", f"must be one of {', '.join(SIDES)} (which side of the from->to direction the bracket opens to)")
        if "depth" in g and not (C._num(g["depth"]) and 0 < g["depth"] <= 50):
            add(f"{p}.depth", "must be a percentage of the bracket's length, up to 50")
    if typ == "counter":
        c = g.get("count")
        if not isinstance(c, dict):
            add(f"{p}.count", "must be an object {from, to, dur, ease, format}")
        else:
            for k in c:
                if k not in ("from", "to", "dur", "ease", "format", "at"):
                    add(f"{p}.count.{k}", "unknown field (valid: from, to, dur, ease, format, at)")
            for k in ("from", "to"):
                if not C._num(c.get(k)):
                    add(f"{p}.count.{k}", "required number")
            if "dur" in c and not (C._num(c["dur"]) and c["dur"] >= 0):
                add(f"{p}.count.dur", "must be a number of seconds >= 0")
            if "ease" in c and c["ease"] not in EASES:
                add(f"{p}.count.ease", f"must be one of {', '.join(EASES)}")
            if "at" in c:
                _cue_err(add, f"{p}.count.at", c["at"])
            if "format" in c:
                _fmt_errs(add, f"{p}.count.format", c["format"])
    if typ in ("bar_chart", "line_chart"):
        d = g.get("data")
        if not (isinstance(d, list) and 1 <= len(d) <= 24 and (typ == "bar_chart" or len(d) >= 2)):
            add(f"{p}.data", "must be a list of 1 to 24 {label, value} (a line chart needs at least 2)")
        else:
            for j, r in enumerate(d):
                q = f"{p}.data[{j}]"
                if not (isinstance(r, dict) and all(k in ("label", "value") for k in r) and isinstance(r.get("label"), str) and C._num(r.get("value"))):
                    add(q, "must be {\"label\": text, \"value\": number}")
        for k in ("max", "min"):
            if k in g and not C._num(g[k]):
                add(f"{p}.{k}", "must be a number")
        if "format" in g:
            _fmt_errs(add, f"{p}.format", g["format"])
        if "value_labels" in g and not isinstance(g["value_labels"], bool):
            add(f"{p}.value_labels", "must be true or false")
    if typ == "diagram":
        nodes, ids = g.get("nodes"), []
        if not (isinstance(nodes, list) and 1 <= len(nodes) <= 16):
            add(f"{p}.nodes", "must be a list of 1 to 16 {id, text}")
        else:
            for j, n in enumerate(nodes):
                q = f"{p}.nodes[{j}]"
                if not isinstance(n, dict):
                    add(q, "must be an object {id, text}")
                    continue
                for k in n:
                    if k not in ("id", "text", "x", "y"):
                        add(f"{q}.{k}", "unknown field (valid: id, text, x, y)")
                if not (isinstance(n.get("id"), str) and ID.match(n["id"])) or n["id"] in ids:
                    add(f"{q}.id", "required: a unique name")
                else:
                    ids.append(n["id"])
                _text_err(add, f"{q}.text", n.get("text"), maxlen=120)
                for k in ("x", "y"):
                    if k in n and not (C._num(n[k]) and 0 <= n[k] <= 100):
                        add(f"{q}.{k}", "must be a percentage 0 to 100 of the diagram's box")
                    elif g.get("layout") == "explicit" and k not in n:
                        add(f"{q}.{k}", "required by layout explicit")
        if g.get("layout", "row") not in LAYOUTS:
            add(f"{p}.layout", f"must be one of {', '.join(LAYOUTS)}")
        for j, e in enumerate(g.get("edges") or []) if isinstance(g.get("edges", []), list) else ():
            q = f"{p}.edges[{j}]"
            if not isinstance(e, dict) or any(k not in ("from", "to", "text") for k in e):
                add(q, "must be an object {from, to, text?} (node ids)")
            elif e.get("from") not in ids or e.get("to") not in ids:
                add(q, f"from and to must be node ids (valid: {', '.join(ids)})")
        if "edges" in g and not isinstance(g["edges"], list):
            add(f"{p}.edges", "must be a list of {from, to}")
    if typ == "timeline":
        ev = g.get("events")
        if not (isinstance(ev, list) and 2 <= len(ev) <= 12):
            add(f"{p}.events", "must be a list of 2 to 12 {label, pos?}")
        else:
            has = [isinstance(e, dict) and "pos" in e for e in ev]
            if any(has) and not all(has):
                add(f"{p}.events", "give `pos` on every event or on none (none: evenly spaced)")
            for j, e in enumerate(ev):
                q = f"{p}.events[{j}]"
                if not (isinstance(e, dict) and all(k in ("label", "pos", "text") for k in e) and isinstance(e.get("label"), str) and e["label"].strip()):
                    add(q, "must be {\"label\": text, \"pos\": number?, \"text\": detail?}")
                elif "pos" in e and not C._num(e["pos"]):
                    add(f"{q}.pos", "must be a number")
    if g.get("reveal") and g.get("steps"):
        add(f"{p}.reveal", "not allowed with `steps` (the steps reveal the items)")


# ---------------------------------------------------------------- the graphics templates (library/graphics/<id>/)
def graphics_dirs():
    return [r / "graphics" for r in library.roots()]


def scan_templates():
    """{id: {id, dir, meta}} of every folder `library/graphics/<id>` holding asset.json and template.html (later roots cannot shadow an earlier id)"""
    out = {}
    for base in graphics_dirs():
        for d in sorted(base.glob("*")) if base.is_dir() else []:
            try:
                meta = json.loads((d / "asset.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(meta, dict) and isinstance(meta.get("id"), str) and meta["id"] not in out:
                out[meta["id"]] = dict(id=meta["id"], dir=d, meta=meta)
    return out


def template_errors(index=None):
    """problems of every graphics template (what `stickman library check` reports): descriptor fields, files, params"""
    errs = []
    index = scan_templates() if index is None else index
    taken = library.scan()[0]
    for base in graphics_dirs():
        for d in sorted(base.glob("*")) if base.is_dir() else []:
            w = f"graphics/{d.name}: "
            try:
                meta = json.loads((d / "asset.json").read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                errs.append(w + f"cannot read asset.json ({e})")
                continue
            if not isinstance(meta, dict):
                errs.append(w + "asset.json must be an object")
                continue
            if meta.get("id") != d.name or not library.SLUG.fullmatch(str(meta.get("id"))):
                errs.append(w + f"id {meta.get('id')!r} must be a slug equal to the folder name")
            if meta.get("kind") != "graphic":
                errs.append(w + "kind must be \"graphic\"")
            if meta.get("element") not in ELEMENTS:
                errs.append(w + f"element must be one of {', '.join(ELEMENTS)}")
            if not (isinstance(meta.get("version"), int) and meta["version"] >= 1):
                errs.append(w + "version must be an integer >= 1")
            for k in ("label", "licence"):
                if not (isinstance(meta.get(k), str) and meta[k].strip()):
                    errs.append(w + f"{k} must be a non-empty string")
            if not (isinstance(meta.get("tags"), list) and all(isinstance(t, str) for t in meta["tags"])):
                errs.append(w + "tags must be a list of strings")
            if not isinstance(meta.get("params"), dict):
                errs.append(w + "params must be an object (use {} for none)")
            else:
                probe = dict(meta, id=meta.get("id", d.name))
                errs += [w + e for e in library.validate_meta(dict(probe, kind="prop", marks={}, cams={}), "prop", d.name) if e.startswith("param")]
            if not (d / "template.html").is_file():
                errs.append(w + "template.html is missing")
            if meta.get("id") in taken:
                errs.append(w + f"id {meta['id']!r} is also a sets/props/effects asset (ids are unique across kinds)")
            if index.get(meta.get("id"), {}).get("dir") not in (None, d):
                errs.append(w + f"id {meta['id']!r} already defined by {index[meta['id']]['dir']}")
    return errs


def template_sha(info):
    h = hashlib.sha256()
    for f in sorted(p for p in info["dir"].rglob("*") if p.is_file()):
        h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def caps():
    """the `graphics` section of `stickman caps --json`, from the tables this module validates with"""
    tpl = scan_templates()
    flat = {}

    def walk(d, pre):
        for k, v in d.items():
            if isinstance(v, dict) and k != "font":
                walk(v, pre + k + ".")
            elif k != "font":
                flat[pre + k] = dict(type={bool: "bool", int: "int", float: "float", str: "str", list: "list", type(None): "null"}[type(v)], default=v,
                                     **({"global_only": True} if pre.split(".")[0] in GLOBAL_ONLY or k in GLOBAL_ONLY else {}))
    walk(TOKENS, "")
    flat["font.family"] = dict(type="str", default=TOKENS["font"]["family"])
    flat["font.files"] = dict(type="list of {file, weight, style, licence, source}", default=[], global_only=True)
    return dict(
        elements={t: dict(fields=list(COMMON + s["fields"]), required=["id", "type", "at", "until", *s["req"]], vector=bool(s.get("vector")), items=s.get("items"),
                          template=f"gfx_{t}") for t, s in ELEMENTS.items()},
        modes=list(MODES), verbs=dict(**{"in": list(VERBS_IN), "out": list(VERBS_OUT)}, emphasize=list(EMPHASIS), move="anchor", transform=["scale", "rotate", "opacity", "value", "values"]),
        eases=list(EASES), reveals=list(REVEALS), layouts=list(LAYOUTS), roles=list(ROLES),
        anchors=dict(grid={k: dict(x=v[0], y=v[1], pivot=[v[2], v[3]]) for k, v in GRID.items()}, cast_parts=list(ANCHOR_PARTS), prop="<set id>.<part name>",
                     offscreen=list(OFFSCREEN), fields=dict(grid=["grid", "x", "y", "pivot"], cast=["cast", "part", "dx", "dy", "pivot", "offscreen"], prop=["prop", "dx", "dy", "pivot", "offscreen"])),
        style=flat, templates={t: dict(element=v["meta"].get("element"), version=v["meta"].get("version"), params=v["meta"].get("params", {})) for t, v in tpl.items()},
        cues=list(C.CUE_SYNTAXES))


# ---------------------------------------------------------------- anchors
class Track:
    """the screen position of one 3D anchor per frame. `samples[f]` = [x, y, visible] in 0..1 frame coordinates (x, y None when the point is behind the
    camera). Policy `hold`: while the anchor is off screen the last visible position is kept; `hide`: the element is hidden then."""

    def __init__(self, samples, policy="hold"):
        self.s, self.policy = samples, policy
        self.cache = {}
        last = None
        self.table = []
        for r in samples:
            vis = bool(r and r[2] and r[0] is not None)
            if vis:
                last = (r[0], r[1])
            self.table.append((last, vis) if (vis or policy == "hold") else (None, False))

    def at(self, f):
        """(x, y, visible) at frame f (a float interpolates linearly between the two neighbouring frames; clamped to the sampled range)"""
        n = len(self.table)
        f = clamp(f, 0, n - 1)
        a = int(math.floor(f))
        b = min(a + 1, n - 1)
        (pa, va), (pb, vb) = self.table[a], self.table[b]
        if pa is None:
            return None, None, False
        t = f - a
        if pb is None or t == 0:
            return pa[0], pa[1], va
        return lerp(pa[0], pb[0], t), lerp(pa[1], pb[1], t), (va or vb) if self.policy == "hold" else (va and vb)


def tokens_for(raw_style):
    return merge_tokens((raw_style or {}).get("graphics"))


def anchor_specs(items):
    """{anchor key: {cast, part} | {prop}} of every 3D anchor the (raw) items use: what the engine is asked to export"""
    out = {}

    def one(a):
        if isinstance(a, dict) and (k := anchor_key(a)):
            out[k] = {x: a[x] for x in ("cast", "part", "prop") if x in a}
    for g in items or ():
        for k in ("anchor", "from", "to", "target"):
            one(g.get(k))
        for m in g.get("move") or ():
            one(m.get("to"))
    return out


def number(v, fmt):
    """formatted number: decimals, thousands separator, prefix, suffix"""
    fmt = fmt or {}
    d = fmt.get("decimals", 0)
    s = f"{abs(round(v, d)):.{d}f}"
    whole, _, frac = s.partition(".")
    sep = fmt.get("thousands", "")
    if sep:
        whole = re.sub(r"(?<=\d)(?=(\d{3})+$)", lambda m: sep, whole)
    neg = "-" if round(v, d) < 0 else ""
    return f"{fmt.get('prefix', '')}{neg}{whole}{'.' + frac if frac else ''}{fmt.get('suffix', '')}"


def contrast(c1, c2):
    """WCAG 2.x contrast ratio of two #rrggbb colours (or (r, g, b) 0..255 triples), 1 to 21"""
    def lum(c):
        rgb = [int(c[i:i + 2], 16) for i in (1, 3, 5)] if isinstance(c, str) else c
        lin = [(v / 255 / 12.92) if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    a, b = sorted((lum(c1), lum(c2)), reverse=True)
    return round((a + 0.05) / (b + 0.05), 2)


def mix(c1, c2, t):
    a, b = [[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in (c1, c2)]
    return "#" + "".join(f"{round(lerp(x, y, t)):02x}" for x, y in zip(a, b))


# ---------------------------------------------------------------- text fitting
def fit_text(width, text, size, min_size, max_w, max_h=None, lh=1.15, floor=8.0):
    """Fit `text` into max_w x max_h: shrink from `size` towards `min_size` on one line per paragraph; at `min_size` wrap at word boundaries (a word longer
    than the box breaks between characters); still too tall: shrink further down to `floor`. `width(s)` is the width of string s at 1 px.
    -> dict(lines, size, w, h, shrunk, wrapped, overflow). The returned w is the widest line, h = lines * size * lh."""
    paras = text.split("\n")
    widest = lambda ls: max(width(x) for x in ls) if ls else 0.0
    s = size
    step = max(0.5, size * 0.02)
    while True:
        if widest(paras) * s <= max_w + 1e-6:
            return dict(lines=paras, size=round(s, 2), w=widest(paras) * s, h=len(paras) * s * lh, shrunk=s < size, wrapped=False, overflow=False)
        if s - step < min_size - 1e-9:
            break
        s -= step
    s = min(s, min_size)
    while True:
        lines = [ln for p in paras for ln in _wrap(width, p, s, max_w)]
        h = len(lines) * s * lh
        if max_h is None or h <= max_h or s <= floor:
            return dict(lines=lines, size=round(s, 2), w=widest(lines) * s, h=h, shrunk=s < size, wrapped=len(lines) > len(paras), overflow=bool(max_h is not None and h > max_h) or widest(lines) * s > max_w + 1e-6)
        s = max(floor, s - max(0.5, s * 0.03))


def _wrap(width, para, s, max_w):
    words = para.split(" ")
    lines, cur = [], ""
    for w in words:
        trial = f"{cur} {w}" if cur else w
        if width(trial) * s <= max_w + 1e-6:
            cur = trial
            continue
        if cur:
            lines.append(cur)
            cur = ""
        while width(w) * s > max_w + 1e-6 and len(w) > 1:  # a word wider than the box: break between characters
            k = max(1, next((i for i in range(len(w), 0, -1) if width(w[:i]) * s <= max_w + 1e-6), 1))
            lines.append(w[:k])
            w = w[k:]
        cur = w
    lines.append(cur)
    return lines


# ---------------------------------------------------------------- resolving the items (cues -> frames) and building the plan
def _cue(cue, lines, fps, preroll, what):
    try:
        return max(C.parse_cue(cue, lines, fps, preroll), 0)
    except (ValueError, TypeError, IndexError) as e:
        raise GraphicsError(f"{what}: bad cue {cue!r}: {e}")


def resolve_items(raw_items, lines, fps, frames, preroll):
    """raw `graphics` items -> items with every cue turned into a frame number (`at`, `until` and each step, emphasis, move and transform) and every default filled in"""
    out = []
    for i, g in enumerate(raw_items or ()):
        p = f"graphics[{i}]"
        it = copy.deepcopy(g)
        it["at"], it["until"] = _cue(g["at"], lines, fps, preroll, p + ".at"), _cue(g["until"], lines, fps, preroll, p + ".until")
        if it["until"] <= it["at"]:
            raise GraphicsError(f"{p}.until: frame {it['until']} is not after `at` (frame {it['at']}) -> use a later cue")
        if it["at"] >= frames:
            raise GraphicsError(f"{p}.at: frame {it['at']} is past the last frame ({frames - 1}) -> use an earlier cue")
        it["until"] = min(it["until"], frames)
        for key in ("steps", "emphasize", "move", "transform"):
            if key in g:
                it[key] = sorted(({**e, "at": _cue(e["at"], lines, fps, preroll, f"{p}.{key}[{j}].at")} for j, e in enumerate(g[key])), key=lambda e: e["at"])
        if it["type"] == "counter" and "at" in g["count"]:
            it["count"] = dict(g["count"], at=_cue(g["count"]["at"], lines, fps, preroll, p + ".count.at"))
        out.append(it)
    return out
