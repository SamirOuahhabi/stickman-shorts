"""build/render_manifest.json: what produced a render (SPEC 11.7). Written by `render` and `mux`."""
import datetime
import hashlib
import json
import re
import subprocess

from . import __version__, audio, library
from .config import PRESETS, REPO

PROP_CALL = re.compile(r"ctx\.prop\(\s*[\"']([a-z0-9_]+)[\"']")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def first_line(cmd):
    """first output line of a tool, or "unknown" when it is missing or fails"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return (r.stdout.strip().splitlines() or ["unknown"])[0] if r.returncode == 0 else "unknown"


def git_state():
    """{commit, dirty} when the engine is a git checkout, else None"""
    if not (REPO / ".git").exists():
        return None
    try:
        head = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
        dirty = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return dict(commit=head.stdout.strip(), dirty=bool(dirty.stdout.strip())) if head.returncode == 0 else None


def font_file(family):
    """(resolved family, file path) fontconfig picks for `family`; (family, None) without fc-match"""
    from . import captions
    if family in captions.BUNDLED_FONTS:  # shipped with the library: Bold is the file the captions use
        return family, str(captions.fonts_dir(family) / f"{family}-Bold.ttf")
    out = first_line(["fc-match", "-f", "%{family}|%{file}", family])
    fam, _, path = out.partition("|")
    return (fam.split(",")[0], path) if path else (family, None)


def tree_sha256(files, base):
    """sha256 over (sorted relative path, bytes) of `files`"""
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(str(f.relative_to(base)).encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def dir_sha256(d):
    return tree_sha256([f for f in d.rglob("*") if f.is_file() and "__pycache__" not in f.parts], d)


def asset_ids(cfg):
    """library assets the episode file references: the street, its two landmarks, every world set, every blocking effect, plus the props
    those sets' builders place. Limit: props are found by scanning build.py for literal `ctx.prop("id"` calls and, for a set with a
    `backdrop` param, landmark_<backdrop>; an id built any other way is missed."""
    idx = library.scan()[0]
    ids = ["street", *(f"landmark_{lm['kind']}" for lm in cfg["world"]["landmarks"].values())]
    ids += [s["use"] for s in cfg["sets"]] + [b["effect"] for b in cfg["blocking"] if "effect" in b]
    for aid in list(ids):
        if aid in idx and idx[aid]["kind"] == "set":
            ids += [i for i in PROP_CALL.findall(idx[aid]["file"].read_text(encoding="utf-8")) if i in idx]  # drops dynamic prefixes like "landmark_"
    for s in cfg["sets"]:
        if s["params"].get("backdrop") not in (None, "none"):
            ids.append("landmark_" + s["params"]["backdrop"])
    return list(dict.fromkeys(ids))


def blender_python():
    """Python version bundled in Blender (a throwaway run, ~1 s), "unknown" when Blender is missing"""
    try:
        r = subprocess.run(["blender", "-b", "--factory-startup", "--python-expr", "import sys; print('BLPY', sys.version.split()[0])"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    m = re.search(r"BLPY (\S+)", r.stdout)
    return m.group(1) if m else "unknown"


def build(cfg, scene, stage, frames="all"):
    """`frames`: "all" for a full render or mux, "A-B" for a partial render"""
    idx = library.scan()[0]
    files = {}
    for ln in cfg["lines"]:
        ap = audio.line_audio(cfg, ln)
        if ap:
            files[str(ap.relative_to(cfg["root"])) if ap.is_relative_to(cfg["root"]) else str(ap)] = sha256(ap)
    a, paths = cfg["audio"], cfg["paths"]
    music = None
    if isinstance(a["music"], str) and a["music"]:
        mp = cfg["root"] / a["music"]
        music = dict(file=a["music"], sha256=sha256(mp) if mp.exists() else None)
    sound = lambda cues: [dict(file=c["file"], sha256=sha256(cfg["root"] / c["file"]) if (cfg["root"] / c["file"]).is_file() else None) for c in cues if c.get("file")]
    if isinstance(a["music"], list):  # SPEC 12.1: the cue form lists every sound file with its hash, like sfx and beds
        music = sound(a["music"])
    fam, font = font_file(cfg["style"]["captions"]["font"])
    quality = scene["render"].get("quality")
    ids = asset_ids(cfg)
    opt = lambda f: sha256(f) if f.exists() else None
    return dict(
        stage=stage, frames=frames, created=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        engine=dict(version=__version__, **(git_state() or dict(commit=None, dirty=None))),
        engine_files_sha256=tree_sha256(sorted((REPO / "blender").glob("*.py")), REPO / "blender"),
        blender=first_line(["blender", "--version"]), blender_python=blender_python(), ffmpeg=first_line(["ffmpeg", "-version"]),
        gpu=first_line(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"]),
        assets=[dict(id=i, version=idx[i]["meta"]["version"] if i in idx else None) for i in ids],
        library_sha256={i: dir_sha256(idx[i]["dir"]) for i in ids if i in idx},
        inputs=dict(audio=files, music=music, sfx=sound(a["sfx"]), beds=sound(a["beds"]), ambience=dict(preset=a["ambience"], file=None),
                    fonts=[dict(family=cfg["style"]["captions"]["font"], resolved=fam, file=font, sha256=sha256(font) if font else None)]),
        episode_sha256=opt(paths["episode"]), timeline_sha256=opt(paths["timeline"]),
        presets_sha256=tree_sha256(sorted(PRESETS.glob("*.json")), PRESETS),
        scene_sha256=sha256(paths["scene"]),
        profile=dict(name=quality, **cfg["profiles"][quality]),
    )


def write(cfg, scene, stage, frames="all"):
    p = cfg["paths"]["build"] / "render_manifest.json"
    m = build(cfg, scene, stage, frames)
    if cfg.get("graphics"):  # SPEC 13.5: only when the episode has graphics, so other manifests are unchanged
        from . import gfx_render
        m["graphics"] = gfx_render.manifest_block(cfg, scene)
    p.write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    return p
