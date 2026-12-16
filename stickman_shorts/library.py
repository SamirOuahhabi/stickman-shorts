"""The asset library index (SPEC 10.1, 10.4): discovery, asset.json validation, param resolution, scaffolding. No bpy.

Shared with the engine (blender/library_rt.py imports this file), so both sides agree on what exists and what is valid."""
import importlib.util
import json
import os
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KINDS = {"set": ("sets", "build.py", "build"), "prop": ("props", "build.py", "build"), "effect": ("effects", "effect.py", "apply")}
SLUG = re.compile(r"[a-z0-9][a-z0-9_]{0,47}")
PARAM_NAME = re.compile(r"[a-z][a-z0-9_]*")
COLOR = re.compile(r"#[0-9a-fA-F]{6}")
PTYPES = ("str", "int", "float", "bool", "color", "enum", "object")

LABEL_FONTS = ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", "~/Library/Fonts/LiberationSans-Bold.ttf", "/Library/Fonts/LiberationSans-Bold.ttf",
               "/System/Library/Fonts/Supplemental/Arial Bold.ttf")  # the font of 3D labels and signs: the first that exists (Arial has the same metrics)


def label_font():
    """path of the font file the engine loads for 3D labels, or None (Blender's built-in font)"""
    return next((p for f in LABEL_FONTS if (p := Path(f).expanduser()).is_file()), None)


def roots():
    """built-in library first, then STICKMAN_LIBRARY_PATH (':'-separated) in order"""
    extra = [Path(p) for p in os.environ.get("STICKMAN_LIBRARY_PATH", "").split(":") if p]
    return [REPO / "library"] + extra


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def value_error(spec, v):
    """None when `v` fits the param spec, else a short reason"""
    t = spec["type"]
    if t == "str":
        return None if isinstance(v, str) else "expected a string"
    if t == "bool":
        return None if isinstance(v, bool) else "expected true/false"
    if t == "object":
        return None if isinstance(v, dict) else "expected an object"
    if t == "color":
        return None if isinstance(v, str) and COLOR.fullmatch(v) else "expected a colour like #5fd3e6"
    if t == "enum":
        return None if v in spec["values"] else "expected one of " + ", ".join(map(str, spec["values"]))
    if t == "int" and (isinstance(v, bool) or not isinstance(v, int)):
        return "expected an integer"
    if t == "float" and not is_num(v):
        return "expected a number"
    lo, hi = spec.get("min"), spec.get("max")  # a non-numeric bound is reported by validate_meta; don't compare against it
    if is_num(lo) and v < lo or is_num(hi) and v > hi:
        return f"out of range [{spec.get('min', '-inf')}, {spec.get('max', 'inf')}]"
    return None


def validate_meta(meta, kind, dirname):
    """asset.json dict -> list of problems (empty when valid)"""
    errs = []
    if not isinstance(meta, dict):
        return ["asset.json must be an object"]
    aid = meta.get("id")
    if not (isinstance(aid, str) and SLUG.fullmatch(aid)):
        errs.append(f"id {aid!r} is not a slug [a-z0-9][a-z0-9_]{{0,47}}")
    elif aid != dirname:
        errs.append(f"id {aid!r} does not match its folder name {dirname!r}")
    if meta.get("kind") != kind:
        errs.append(f"kind is {meta.get('kind')!r} but the folder is {KINDS[kind][0]}/ -> expected {kind!r}")
    if not (isinstance(meta.get("version"), int) and not isinstance(meta.get("version"), bool) and meta["version"] >= 1):
        errs.append("version must be an integer >= 1")
    if not (isinstance(meta.get("label"), str) and meta["label"].strip()):
        errs.append("label must be a non-empty string")
    if not (isinstance(meta.get("tags"), list) and all(isinstance(t, str) for t in meta["tags"])):
        errs.append("tags must be a list of strings")
    params = meta.get("params")
    if not isinstance(params, dict):
        errs.append("params must be an object (use {} for none)")
        params = {}
    for name, spec in params.items():
        w = f"param {name!r}: "
        if not PARAM_NAME.fullmatch(name):
            errs.append(w + "name must match [a-z][a-z0-9_]*")
        if not isinstance(spec, dict) or spec.get("type") not in PTYPES:
            errs.append(w + "needs a type, one of " + ", ".join(PTYPES))
            continue
        if spec["type"] == "object" and not (kind == "set" and aid == "street"):
            errs.append(w + "type object is only allowed on the street set")
        if spec["type"] == "enum" and not (isinstance(spec.get("values"), list) and spec["values"]):
            errs.append(w + "enum needs a non-empty values list")
            continue
        for k in ("min", "max"):
            if k in spec and not (spec["type"] in ("int", "float") and is_num(spec[k])):
                errs.append(w + f"{k} is only for int/float and must be a number")
        if "default" not in spec:
            errs.append(w + "needs a default")
        elif (why := value_error(spec, spec["default"])):
            errs.append(w + f"default {spec['default']!r}: {why}")
    for key in ("marks", "cams", "parts"):
        v = meta.get(key, {})
        if not (isinstance(v, dict) and all(isinstance(k, str) and isinstance(d, str) for k, d in v.items())):
            errs.append(f"{key} must map names to one-line descriptions")
        elif v and (kind == "effect" or key == "cams" and kind != "set"):
            errs.append(f"{key} are not allowed on {kind}s")
    when = meta.get("when", {})
    if not isinstance(when, dict) or set(when) - {"marks", "cams", "parts"}:
        errs.append("when must be an object with only marks, cams and/or parts")
    else:
        specs = meta.get("params") if isinstance(meta.get("params"), dict) else {}
        for key, conds in when.items():
            for n, c in (conds.items() if isinstance(conds, dict) else [(None, None)]):
                if n not in (meta.get(key) or {}) or not isinstance(c, dict) or not all(
                        isinstance(specs.get(k), dict) and "type" in specs[k] and isinstance(vs, list) and vs
                        and all(not value_error(specs[k], v) for v in vs) for k, vs in c.items()):
                    errs.append(f"when.{key}.{n}: needs a declared {key[:-1]} and {{param: [valid values]}} for declared params")
    needs = meta.get("needs", {})
    specs = meta.get("params") if isinstance(meta.get("params"), dict) else {}
    if not (isinstance(needs, dict) and all(
            isinstance(specs.get(c), dict) and specs[c].get("type") == "enum" and isinstance(by, dict)
            and all(v in specs[c]["values"] and isinstance(m, dict) and all(
                isinstance(specs.get(p), dict) and (
                    specs[p].get("type") in ("int", "float") and is_num(lo) or specs[p].get("type") == "enum" and isinstance(lo, list) and lo
                    and all(x in specs[p]["values"] for x in lo)) for p, lo in m.items())
                for v, m in by.items()) for c, by in needs.items())):
        errs.append("needs must map an enum param to {value: {numeric param: minimum, or enum param: [allowed values]}}")
    if kind == "set" and "establish" not in (meta.get("cams") or {}):
        errs.append("a set must declare a cam named 'establish'")
    if "street" in meta and not (kind == "set" and isinstance(meta["street"], bool)):
        errs.append("street is a boolean and only for sets")
    for flag in ("reveals", "hides"):
        if flag in meta and not (kind == "effect" and isinstance(meta[flag], bool)):
            errs.append(f"{flag} is a boolean and only for effects")
    if meta.get("reveals") and meta.get("hides"):
        errs.append("an effect cannot both reveal and hide (set only one of reveals/hides)")
    return errs


def scan(extra_roots=None):
    """-> (index {id: dict(id, kind, dir, file, meta)}, problems [str]). Later roots cannot shadow an existing id."""
    index, errs = {}, []
    for root in extra_roots if extra_roots is not None else roots():
        for kind, (sub, fname, _fn) in KINDS.items():
            for d in sorted((Path(root) / sub).glob("*")) if (Path(root) / sub).is_dir() else []:
                if not d.is_dir():
                    continue
                where = f"{sub}/{d.name}"
                try:
                    meta = json.loads((d / "asset.json").read_text(encoding="utf-8"))
                except (OSError, ValueError) as e:  # ValueError: bad JSON or invalid UTF-8
                    errs.append(f"{d}: cannot read asset.json ({e})")
                    continue
                bad = validate_meta(meta, kind, d.name)
                if not (d / fname).exists():
                    bad.append(f"{fname} is missing")
                errs += [f"{where}: {b}" for b in bad]
                aid = meta.get("id") if isinstance(meta, dict) else None
                aid = aid if isinstance(aid, str) else None  # an unhashable/non-string id is already a 'slug' problem
                if aid in index:
                    errs.append(f"{d}: id {aid!r} already defined by {index[aid]['dir']} (ids are unique across kinds and roots)")
                elif aid is not None and not bad:
                    index[aid] = dict(id=aid, kind=kind, dir=d, file=d / fname, meta=meta)
    return index, errs


def resolve_params(meta, given):
    """defaults + `given` -> (params, problems); unknown keys and bad values are named with the asset and param"""
    specs, out, errs = meta.get("params", {}), {}, []
    for k in given or {}:
        if k not in specs:
            errs.append(f"{meta['id']}: unknown param {k!r} (have: {', '.join(specs) or 'none'})")
    for k, spec in specs.items():
        v = (given or {}).get(k, spec["default"])
        if (why := value_error(spec, v)):
            errs.append(f"{meta['id']}.{k}: {v!r}: {why}")
            v = spec["default"]
        out[k] = v
    for c, by in (meta.get("needs") or {}).items():  # "needs": {enum param: {value: {numeric param: minimum, or enum param: [allowed values]}}}
        for p, lo in (by.get(out.get(c)) or {}).items():
            if not errs and isinstance(lo, list) and out[p] not in lo:
                errs.append(f"{meta['id']}.{p}: {out[p]!r}: not possible for {c} = {out[c]} (use one of: {', '.join(lo)})")
            elif not errs and not isinstance(lo, list) and out[p] < lo:
                errs.append(f"{meta['id']}.{p}: {out[p]!r}: out of range for {c} = {out[c]} (needs at least {lo})")
    return out, errs


def listed(info, key, params=None):
    """marks, cams or parts ("marks"|"cams"|"parts") of a library asset `info` (a scan entry, or {}) that exist for the set params `params`
    (as given: defaults fill in). An optional asset.json block `"when": {"marks"|"cams"|"parts": {name: {param: [values]}}}` hides
    an entry unless every listed param has one of the listed values (for example `"sofa_1": {"dressing": ["home"]}`)."""
    meta = info.get("meta") or {}
    items = meta.get(key, {})
    cond = (meta.get("when") or {}).get(key, {})
    if not cond:
        return items
    have = resolve_params(meta, params if isinstance(params, dict) else {})[0]
    return {n: d for n, d in items.items() if all(have.get(k) in vs for k, vs in cond.get(n, {}).items())}


def hidden_note(info, key, name):
    """why `name` is not listed for some params, e.g. 'only with dressing = home'; '' when it is unconditional"""
    c = ((info.get("meta") or {}).get("when") or {}).get(key, {}).get(name, {})
    return "; ".join(f"only with {k} = {' or '.join(map(str, vs))}" for k, vs in c.items())


def import_check(info):
    """import the build/effect file without Blender; returns a problem string or None"""
    fn = KINDS[info["kind"]][2]
    try:
        spec = importlib.util.spec_from_file_location("lib_check_" + info["id"], info["file"])
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as e:  # any import-time failure (bpy at module level, syntax error...) is a problem to report
        return f"{info['id']} ({info['file']}): import failed: {type(e).__name__}: {e}"
    return None if callable(getattr(mod, fn, None)) else f"{info['id']} ({info['file']}): no function {fn}()"


# ---------------------------------------------------------------- scaffolding
SET_PY = '''"""{label}  (placeholder set: edit me, then: stickman library preview {id})

Contract (docs/LIBRARY.md): build(ctx, root, params) makes geometry parented to `root` (an empty at the set's origin;
+Y is into the scene, the camera looks from -Y, metres, ground at z = 0) and returns marks, cams and parts, all in
coordinates local to `root`. The names must match asset.json. Use only `ctx` (plus math/random/mathutils), never bpy
at module level, never read files."""


def build(ctx, root, params):
    P = ctx.P
    # a floor: ctx.obj(name, builder, material, parent, loc=..., rot=..., outline=...); builders: box, cylinder, prism, ...
    ctx.obj("floor", ctx.box(12, 10, 0.1, -0.1), ctx.env(P["walk"]), root, loc=(0, 4, 0), smooth=False)
    return dict(
        # marks: where cast members can stand. facing_deg 0 = facing the camera (-Y), positive = turned toward +X
        marks={{"spot": dict(pos=[0, 2, 0], facing_deg=0)}},
        # cams: pos, look (both local to root), lens in mm
        cams={{"establish": dict(pos=[0, -6, 2.4], look=[0, 2, 1.1], lens=32)}},
        # parts: named objects that effects or scale beats may animate
        parts={{}},
    )
'''
PROP_PY = '''"""{label}  (placeholder prop: edit me, then: stickman library preview {id})

Contract (docs/LIBRARY.md): build(ctx, root, params) makes geometry parented to `root` (an empty at the prop's origin,
front towards -Y, ground at z = 0, metres) and returns marks (e.g. a seat), cams and parts in local coordinates."""


def build(ctx, root, params):
    # the params declared in asset.json arrive resolved (defaults filled in)
    ctx.obj("box", ctx.box(params["size"], params["size"], params["size"]), ctx.env(params["color"]), root, smooth=False, outline=0.02)
    return dict(marks={{}}, cams={{}}, parts={{}})
'''
EFFECT_PY = '''"""{label}  (placeholder effect: a scale pop; edit me, then: stickman library preview {id})

Contract (docs/LIBRARY.md): apply(ctx, target, start, end, params) keyframes whatever it needs over frames
[start, end] and leaves the target as it should stay after `end`. `target` is a cast member's joint dict (use
target["root"]) or a prop/set part object."""


def apply(ctx, target, start, end, params):
    ob = target["root"] if isinstance(target, dict) else target
    s = ob.scale.x
    mid = (start + end) // 2
    ctx.kf(ob, "scale", start, (s, s, s))
    ctx.kf(ob, "scale", mid, (s * params["pop"],) * 3)
    ctx.kf(ob, "scale", end, (s, s, s))
'''
PARAMS = dict(
    set={"accent": {"type": "color", "default": "#5fd3e6", "doc": "accent colour"}},
    prop={"color": {"type": "color", "default": "#d9503f", "doc": "box colour"}, "size": {"type": "float", "default": 1.0, "min": 0.1, "max": 5.0, "doc": "edge length in metres"}},
    effect={"pop": {"type": "float", "default": 1.25, "min": 1.0, "max": 3.0, "doc": "peak scale factor"}},
)


def scaffold(kind, aid, label=None, root=None):
    """create <root>/<kind>s/<id>/{asset.json, build.py|effect.py}; refuses to overwrite. Returns the folder."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if not SLUG.fullmatch(aid):
        raise ValueError(f"id {aid!r} is not a slug [a-z0-9][a-z0-9_]{{0,47}}")
    base = Path(root or roots()[0])
    index, _ = scan(list(dict.fromkeys([*roots(), base])))
    if aid in index:
        raise ValueError(f"id {aid!r} already exists ({index[aid]['dir']}); ids are unique across kinds")
    sub, fname, _fn = KINDS[kind]
    d = base / sub / aid
    if d.exists():
        raise ValueError(f"{d} already exists")
    label = label or f"{aid.replace('_', ' ').capitalize()}: describe me"
    meta = dict(id=aid, kind=kind, version=1, label=label, tags=[], params=PARAMS[kind])
    if kind == "set":
        meta.update(marks={"spot": "centre of the floor, facing the camera"}, cams={"establish": "wide view of the whole set"}, street=False)
    d.mkdir(parents=True)
    (d / "asset.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (d / fname).write_text({"set": SET_PY, "prop": PROP_PY, "effect": EFFECT_PY}[kind].format(label=label, id=aid), encoding="utf-8")
    return d
