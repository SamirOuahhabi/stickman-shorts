"""bin/stickman <cmd> <episode_dir> [options]. Exit codes: 0 ok, 1 runtime failure, 2 config/validation error."""
import argparse
import contextlib
import copy
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
try:
    import fcntl
except ImportError:  # not on Windows: no render lock there
    fcntl = None
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import __version__, animatic, audio, caps, captions, config, gfx_render, graphics, library, manifest, media, plan, segments, soundtrack, transitions
from .config import CliError, REPO, preset_file, q

ENGINE = REPO / "blender" / "engine.py"
PREVIEW = REPO / "blender" / "preview.py"


def out(*a):
    print(*a, flush=True)


def newer(inputs, output):
    """True when `output` is missing or older than any existing input (mtime compare)."""
    if not output.exists():
        return True
    t = output.stat().st_mtime
    return any(p.exists() and p.stat().st_mtime > t for p in inputs)


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- new / presets / set

def template_lines(ids, narrator=False):
    n = max(4, 2 * len(ids))
    who = lambda i: config.NARRATOR if narrator and i % 2 == 0 else ids[(i // 2 if narrator else i) % len(ids)]
    return [dict(who=who(i), text=f"Replace this with line {i + 1}.") for i in range(n)]


def cmd_new(a):
    root = Path(a.dir)
    ep = root / "episode.json"
    if ep.exists() and not a.force:
        raise CliError(f"{ep} already exists -> pass --force to overwrite, or edit it with: stickman set {q(str(root))} <path>=<value>")
    if a.example:
        src = REPO / "examples" / a.example
        if not (src / "episode.json").exists():
            have = ", ".join(p.name for p in (REPO / "examples").iterdir() if p.is_dir())
            raise CliError(f"unknown example \"{a.example}\" (have: {have}) -> run: stickman new {q(str(root))} --example <name>")
        raw = json.loads((src / "episode.json").read_text(encoding="utf-8"))
        if (src / "script.md").exists():
            root.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / "script.md", root / "script.md")
    else:
        raw = dict(title="Untitled Short", format="vertical",
                   world=dict(preset="suburb", time="afternoon"),
                   cast=dict(ellie=dict(name="Ellie", preset="red-coat-bun"), jake=dict(name="Jake", preset="olive-bomber-cap")))
        raw["lines"] = template_lines(list(raw["cast"]), a.narrator or a.narrator_voice is not None)
    if a.title:
        raw["title"] = a.title
        raw["slug"] = config.slugify(a.title)
    if a.format:
        raw["format"] = a.format
    if a.cast:
        cast = {}
        for spec in a.cast:
            parts = spec.split(":")
            if len(parts) < 3 or not parts[0]:
                raise CliError(f"--cast {spec}: expected id:Name:preset[:voice_id] -> e.g. --cast ann:Ann:teal-hoodie")
            cast[parts[0]] = dict(name=parts[1], preset=parts[2])
            if len(parts) > 3:
                cast[parts[0]]["voice"] = dict(voice_id=parts[3], model="eleven_v4")
        raw["cast"] = cast
        ids = list(cast)
        for i, ln in enumerate(raw["lines"]):
            if ln["who"] not in cast and ln["who"] != config.NARRATOR:
                ln["who"] = ids[i % len(ids)]
        kept = [b for b in raw.get("beats", []) if b.get("who", ids[0]) in cast and b.get("toward", ids[0]) in cast]
        if len(kept) < len(raw.get("beats", [])):
            out(f"warning: dropped {len(raw['beats']) - len(kept)} beat(s) whose cast member is not in --cast")
        raw["beats"] = kept
    if a.narrator or a.narrator_voice is not None:
        nar = raw.setdefault("narrator", dict(name="Narrator"))
        if a.narrator_voice:
            nar["voice"] = dict(voice_id=a.narrator_voice, model="eleven_v4")
    w = raw.setdefault("world", dict(preset="suburb"))
    if a.crowd is not None:
        w.setdefault("crowd", {})["count"] = a.crowd
    if a.time:
        w["time"] = a.time
    for side in ("left", "right"):
        v = getattr(a, side)
        if v:
            kind, _, label = v.partition(":")
            w.setdefault("landmarks", {})[side] = dict(kind=kind, label=label)
    if a.captions:
        raw.setdefault("captions", {})["style"] = a.captions
    if a.grade:
        raw.setdefault("grade", {})["preset"] = a.grade
    if a.ambience:
        raw.setdefault("audio", {})["ambience"] = a.ambience
    errs = config.validate(raw)
    if errs:
        raise CliError("cannot create episode:\n  " + "\n  ".join(errs) + f"\n-> fix the flags and re-run: stickman new {q(str(root))}")
    root.mkdir(parents=True, exist_ok=True)
    (root / "audio").mkdir(exist_ok=True)
    write_json(ep, raw)
    out(f"created {ep}")
    out(f"next: write the lines, then: stickman lines {q(str(root))}")


def cmd_presets(a):
    kinds = [a.kind] if a.kind else ["characters", "worlds", "styles"]
    data = {}
    for k in kinds:
        d = preset_file(k)
        if k == "characters":
            data[k] = {i: v["label"] for i, v in d.items()}
        elif k == "worlds":
            data[k] = {i: {"label": v["label"], "times": list(v["times"]), "landmark_kinds": list(config.KINDS)} for i, v in d.items()}
        else:
            data[k] = {g: {i: v["label"] for i, v in d[g].items()} for g in ("captions", "cards", "grades")}
    if a.json:
        out(json.dumps(data if not a.kind else data[a.kind], indent=2, ensure_ascii=False))
        return
    for k, d in data.items():
        out(f"{k}:")
        if k == "characters":
            for i, label in d.items():
                out(f"  {i:<24}{label}")
        elif k == "worlds":
            for i, v in d.items():
                out(f"  {i:<24}{v['label']}  (times: {', '.join(v['times'])}; landmarks: {', '.join(v['landmark_kinds'])})")
        else:
            for grp, items in d.items():
                for i, label in items.items():
                    out(f"  {grp[:-1]:<9}{i:<15}{label}")


SECTIONS = ("world", "captions", "audio", "grade", "render", "shot_rules", "narrator", "style", "engine", "assets", "output")


def parse_path(path):
    m = re.match(r"line:(\d+)\.(.+)", path)  # friendly alias: line:4.text -> lines[3].text (1-based line numbers)
    if m:
        path = f"lines[{int(m.group(1)) - 1}].{m.group(2)}"
    toks = re.findall(r"\[(\d+)\]|([^.\[\]]+)", path)
    if not toks:
        raise CliError(f"bad path \"{path}\" -> use e.g. world.time or lines[0].text or line:1.text")
    return path, [int(i) if i else k for i, k in toks]


def may_create(keys):
    """Intermediate objects `set` may create; anything else missing is treated as a typo."""
    return (len(keys) == 1 and keys[0] in SECTIONS or keys in (["world", "palette"], ["captions", "colors"], ["world", "landmarks"])
            or keys in (["world", "crowd"], ["narrator", "voice"])
            or keys[0] == "style" and (len(keys) == 2 or keys[1:3] in (["captions", "margin_bottom"], ["captions", "card_anchors"]) and len(keys) <= 4)
            or keys[:2] == ["output", "profiles"] and len(keys) <= 3
            or len(keys) == 3 and keys[0] == "cast" and keys[2] in ("look", "voice", "acting")
            or len(keys) == 3 and keys[:2] == ["world", "landmarks"] and keys[2] in ("left", "right"))


def cmd_set(a):
    root = Path(a.dir)
    raw = config.load_raw(root)
    new = copy.deepcopy(raw)
    done = []
    for assign in a.assign:
        path, eq, val = assign.partition("=")
        if not eq:
            raise CliError(f"\"{assign}\" is not path=value -> e.g. stickman set {q(str(root))} world.time=golden")
        try:
            val = json.loads(val)
        except json.JSONDecodeError:
            pass
        path, toks = parse_path(path)
        node = new
        for i, t in enumerate(toks):
            last = i == len(toks) - 1
            where = ".".join(str(x) for x in toks[:i + 1])
            try:
                if last:
                    node[t] = val
                elif isinstance(node, dict) and t not in node:
                    if not may_create([str(x) for x in toks[:i + 1]]):
                        known = ", ".join(node) if node else "none"
                        raise CliError(f"{path}: no such field \"{where}\" (known here: {known}) -> check the spelling; see: stickman lines {q(str(root))}")
                    node = node.setdefault(t, {})
                else:
                    node = node[t]
            except CliError:
                raise
            except (IndexError, TypeError, KeyError):
                have = f" (that list has {len(node)} entries: indexes 0 to {len(node) - 1})" if isinstance(node, list) else ""
                raise CliError(f"{path}: cannot set (no such list index or not an object){have} -> list entries are 0-based: lines[0] is line 1")
        done.append(path + (f" (line {toks[1] + 1})" if toks[0] == "lines" and len(toks) > 1 and isinstance(toks[1], int) else ""))
    errs = config.validate(new)
    if errs:
        raise CliError("rejected, episode.json unchanged:\n  " + "\n  ".join(errs) + f"\n-> re-run with a valid value: stickman set {q(str(root))} <path>=<value>")
    write_json(root / "episode.json", new)
    out(f"updated {root / 'episode.json'}: " + ", ".join(done))


# ---------------------------------------------------------------- caps / validate

def cmd_caps(a):
    data = caps.build()
    out(json.dumps(data, indent=2, ensure_ascii=False) if a.json else caps.text(data))


def split_error(msg, root):
    """'path: message -> fix' -> {path, message, fix}; errors without a fix get the generic edit command"""
    path, _, rest = msg.partition(": ")
    text, _, fix = rest.partition(" -> ")
    return dict(path=path, message=text, fix=fix or f"edit {path} in episode.json, or: stickman set {q(str(root))} {path}=<value>")


def set_fallback_warnings(root, raw):
    """the plan's warnings about shots whose set cannot be determined (they fall back to the street); needs sets in the episode and a current timeline, else []"""
    try:
        cfg = config.resolve(root, raw)
        p = cfg["paths"]
        if not cfg["sets"] or not p["timeline"].exists() or p["timeline"].stat().st_mtime < max(p["episode"].stat().st_mtime, p["manifest"].stat().st_mtime if p["manifest"].exists() else 0):
            return []
        got = []
        plan.build_scene(cfg, load_tl(cfg), warns=got)
    except (CliError, OSError, KeyError, ValueError):
        return []  # validate reports what the file checks find; a plan that cannot be built is the render's to report
    return [w for w in got if "falls back to the street" in w]


def walk_warnings(root, raw):
    """the engine's walk speed warnings (it alone knows how far the marks are apart), repeated from build/walks.json when a render, stills or resolve ran since the
    episode.json was last saved; else []"""
    try:
        cfg = config.resolve(root, raw)
        p = cfg["paths"]["build"] / "walks.json"
        if not p.exists() or p.stat().st_mtime < cfg["paths"]["episode"].stat().st_mtime:
            return []
        return [w["warning"] for w in json.loads(p.read_text(encoding="utf-8")).get("walks", []) if w.get("warning")]
    except (CliError, OSError, KeyError, ValueError):
        return []


def cmd_validate(a):
    """full config validation without audio; --json is the machine-readable form (SPEC 11.3)"""
    try:
        raw = config.load_raw(a.dir)
        errs = [split_error(e, a.dir) for e in config.validate(raw) or config.sound_file_errors(raw, a.dir)]
        if not errs and raw.get("graphics"):
            errs = [split_error(e, a.dir) for e in graphics.file_errors(raw, a.dir)]
        if not errs and soundtrack.in_use(config.resolve(a.dir, raw)):  # cue checks that need only the files, and the timeline when it is current
            cfg = config.resolve(a.dir, raw)
            p = cfg["paths"]
            fresh = p["timeline"].exists() and p["timeline"].stat().st_mtime >= max(p["episode"].stat().st_mtime, p["manifest"].stat().st_mtime if p["manifest"].exists() else 0)
            try:
                soundtrack.check(cfg, load_tl(cfg) if fresh else None)
            except CliError as e:
                errs.append(split_error(str(e), a.dir))
        warns = [split_error(w, a.dir) for w in config.warnings(raw) + (config.sound_warnings(raw) if isinstance(raw, dict) else []) + (set_fallback_warnings(a.dir, raw) + walk_warnings(a.dir, raw) if not errs else [])]
    except CliError as e:
        errs, warns = [dict(path="(file)", message=str(e).partition(" -> ")[0], fix=str(e).partition(" -> ")[2] or "fix episode.json")], []
    if a.json:
        out(json.dumps(dict(ok=not errs, errors=errs, warnings=warns), indent=2, ensure_ascii=False))
    else:
        for e in errs:
            out(f"error: {e['path']}: {e['message']} -> {e['fix']}")
        for w in warns:
            out(f"warning: {w['path']}: {w['message']} -> {w['fix']}")
        out("ok" if not errs else f"{len(errs)} error(s)")
    return 2 if errs else 0


# ---------------------------------------------------------------- lines / fetch

def cmd_lines(a):
    cfg = config.resolve(a.dir)
    rows = []
    for ln, st in audio.line_status(cfg):
        v = audio.voice_of(cfg, ln["who"])
        rows.append(dict(line=ln["index"], who=ln["who"], voice=v.get("label", "-"), voice_id=v.get("voice_id", "-"),
                         model=v.get("model", "-"), chars=len(ln["text"]), status=st))
    if a.changed:
        rows = [r for r in rows if r["status"] != "ok"]
    if a.json:
        out(json.dumps(rows, indent=2, ensure_ascii=False))
        return
    out(f"{'line':>4}  {'who':<10}{'voice':<48}{'voice_id':<24}{'model':<14}{'chars':>5}  status")
    for r in rows:
        out(f"{r['line']:>4}  {r['who']:<10}{r['voice'][:46]:<48}{r['voice_id']:<24}{r['model']:<14}{r['chars']:>5}  {r['status']}")
    todo = [str(r["line"]) for r in rows if r["status"] != "ok"]
    if todo:
        out(f"-> lines {', '.join(todo)} need audio: generate them, then: stickman fetch {q(str(a.dir))} " + " ".join(f"{n}=<url-or-path>" for n in todo))


def is_audio(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)], capture_output=True)
    return r.returncode == 0 and b"audio" in r.stdout


class _HttpOnlyRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith(("http://", "https://")):
            raise urllib.error.URLError(f"redirect to non-http(s) URL refused: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


HTTP_ONLY = urllib.request.build_opener(_HttpOnlyRedirect)


def cmd_fetch(a):
    cfg = config.resolve(a.dir)
    man = audio.load_manifest(cfg)
    cfg["paths"]["audio"].mkdir(parents=True, exist_ok=True)
    for item in a.items:
        n, eq, src = item.partition("=")
        if not (eq and n.isdigit() and 1 <= int(n) <= len(cfg["lines"])):
            raise CliError(f"\"{item}\": expected N=<url-or-path> with N in 1..{len(cfg['lines'])} -> e.g. stickman fetch {q(str(a.dir))} 1=/path/to/clip.mp3")
        ln, key = cfg["lines"][int(n) - 1], f"{int(n):02d}"
        if re.match(r"https?://", src):
            ext = Path(src.split("?")[0]).suffix.lower()
        elif "://" in src:
            raise CliError(f"{item}: only http(s) URLs and local paths are accepted -> download the file and pass its path")
        else:
            ext = Path(src).suffix.lower()
            if not Path(src).is_file():
                raise CliError(f"{item}: {src} is not a file -> check the path: stickman fetch {q(str(a.dir))} {key}=<url-or-path>")
        ext = ext if ext in audio.AUDIO_EXTS else ".mp3"
        custom = ln["audio"] is not None  # lines[].audio was validated to stay inside the episode folder
        dest = cfg["root"] / ln["audio"] if custom else cfg["paths"]["audio"] / f"{key}{ext}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        try:
            if src.startswith(("http://", "https://")):
                req = urllib.request.Request(src, headers={"User-Agent": "stickman-shorts"})
                with HTTP_ONLY.open(req, timeout=60) as r, open(tmp, "wb") as f:
                    shutil.copyfileobj(r, f)
            else:
                shutil.copyfile(src, tmp)
        except (urllib.error.URLError, OSError) as e:
            tmp.unlink(missing_ok=True)
            raise CliError(f"{item}: could not read the source ({e}) -> retry: stickman fetch {q(str(a.dir))} {key}=<url-or-path>", 1)
        if not is_audio(tmp):
            tmp.unlink(missing_ok=True)
            raise CliError(f"{item}: {src} is not an audio file -> pass an mp3/wav clip: stickman fetch {q(str(a.dir))} {key}=<url-or-path>")
        if not custom:
            for old in cfg["paths"]["audio"].glob(f"{key}.*"):  # one clip per line
                if old != tmp:
                    old.unlink()
        tmp.replace(dest)
        u = urllib.parse.urlsplit(src)
        man[key] = dict(sha=audio.line_sha(cfg, ln), src=f"{u.scheme}://{u.netloc}{u.path}" if u.scheme in ("http", "https") else src)  # no signed query strings
        out(f"line {int(n)}: {dest}")
    write_json(cfg["paths"]["manifest"], man)


# ---------------------------------------------------------------- pipeline steps

def load_tl(cfg):
    return json.loads(cfg["paths"]["timeline"].read_text(encoding="utf-8"))


def ensure_prep(cfg, force=False):
    p = cfg["paths"]
    clips = [audio.line_audio(cfg, ln) for ln in cfg["lines"]]
    if force or newer([p["episode"], p["manifest"], *[c for c in clips if c]], p["timeline"]) or newer([p["episode"], *[c for c in clips if c]], p["wav"]):
        for ln, st in audio.line_status(cfg):
            if st == "stale":
                out(f"warning: line {ln['index']} audio is stale (text or voice changed) -> regenerate, then: stickman fetch {q(str(cfg['root']))} {ln['index']}=<url-or-path>")
        tl = audio.prep(cfg)
        out(f"prep: {tl['frames']} frames at {tl['fps']} fps ({tl['duration']} s), {len(tl['lines'])} lines")
    tl = load_tl(cfg)
    if soundtrack.in_use(cfg):  # a cue that cannot work fails here, not after the render
        soundtrack.check(cfg, tl)
    return tl


def scene_quality(cfg):
    try:
        return json.loads(cfg["paths"]["scene"].read_text(encoding="utf-8"))["render"].get("quality")
    except (OSError, ValueError, KeyError):
        return None


def ensure_plan(cfg, tl, draft=False, force=False, show=False, any_quality=False):
    """any_quality: a scene.json of the other quality is fine (stills and animatics bring their own resolution), so it is not rewritten"""
    p = cfg["paths"]
    quality = "draft" if draft else cfg["render"]["quality"]
    if force or (scene_quality(cfg) != quality and not (any_quality and scene_quality(cfg))) or newer([p["episode"], p["timeline"], *config.PRESETS.glob("*.json")], p["scene"]):
        scene, warns = plan.run(cfg, tl, draft)
        out(f"plan: wrote {p['scene']} and {p['ass']} ({len(scene['shots'])} shots, {quality})")
        show = True
    else:
        scene = json.loads(p["scene"].read_text(encoding="utf-8"))
        warns = []
    if show:
        out(plan.shot_table(scene))
        for w in warns:
            out(f"warning: {w}")
    return scene


def run_blender(cfg, mode, rng=None, log=None, env=None):
    if not ENGINE.exists():
        raise CliError(f"{ENGINE} not found -> the Blender engine is missing; update the repo (git pull)", 1)
    if not shutil.which("blender"):
        raise CliError("blender not found on PATH -> run: stickman doctor", 1)
    p = cfg["paths"]
    p["build"].mkdir(parents=True, exist_ok=True)
    log = log or p["log"]
    cmd = ["blender", "-b", "--factory-startup", "-P", str(ENGINE), "--", str(p["scene"]), mode] + ([rng] if rng else [])
    out(f"blender {mode} {rng or ''} (log: {log})")
    env = dict(env or os.environ, STICKMAN_PARENT_PID=str(os.getpid()))  # the engine kills itself when this process dies (no preexec_fn: unsafe with threads)
    with open(log, "w") as fh:
        rc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, env=env).returncode
    if rc:
        tail = "\n".join(Path(log).read_text(errors="replace").splitlines()[-20:])
        raise CliError(f"blender failed (exit {rc}); last log lines:\n{tail}\n-> full log: {log}; check the tools with: stickman doctor, then re-run this command", 1)


def render_ranges(cfg, ranges, workers=1):
    """Render frame ranges [(a, b)], one Blender process each. With workers > 1 the ranges are cut into pieces of about total/workers frames
    and at most `workers` processes run at once (each has its own log; only the first saves the .blend)."""
    if workers > 1:
        chunk = max(1, -(-sum(b - a + 1 for a, b in ranges) // workers))
        ranges = [(x, min(x + chunk - 1, b)) for a, b in ranges for x in range(a, b + 1, chunk)]
    if workers == 1 or len(ranges) == 1:
        for a, b in ranges:
            run_blender(cfg, "render", f"{a}-{b}")
        return
    p = cfg["paths"]

    def one(i):
        a, b = ranges[i]
        run_blender(cfg, "render", f"{a}-{b}", log=p["build"] / f"blender.{i}.log", env=dict(os.environ, **({"STICKMAN_NO_BLEND": "1"} if i else {})))
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, range(len(ranges))))


def cmd_prep(a):
    ensure_prep(config.resolve(a.dir), force=True)


def cmd_plan(a):
    cfg = config.resolve(a.dir)
    ensure_plan(cfg, ensure_prep(cfg), force=True)


def cmd_stills(a):
    cfg = config.resolve(a.dir)
    gfx_render.require_browser(cfg)  # fail before any rendering when graphics need a browser that is not there
    gfx_render.check_layout(cfg, ensure_plan(cfg, ensure_prep(cfg), draft=a.draft))  # a diagram that does not fit fails here, before the Blender render
    for old in cfg["paths"]["stills"].glob("*.png"):
        old.unlink()
    run_blender(cfg, "stills")
    if cfg.get("graphics"):
        sc = json.loads(cfg["paths"]["scene"].read_text(encoding="utf-8"))
        ensure_report(cfg, sc)
        overlay_graphics(cfg, sc, [(s["start"] + int(0.6 * (s["end"] - s["start"])), cfg["paths"]["stills"] / f"{s['id']}.png") for s in sc["shots"]],
                         (sc["render"]["width"], sc["render"]["height"]))
    else:
        ensure_report(cfg, None)
    media.contact_sheet(cfg)
    out(f"stills: {cfg['paths']['stills']}  sheet: {cfg['paths']['sheet']}")


def current_keys(cfg, scene):
    """the current cache key of every segment (what mux and thumb compare the records with)"""
    return segments.keys_of(scene, segments.engine_inputs(cfg))


@contextlib.contextmanager
def render_lock(cfg):
    """one render per episode at a time: a second one would overwrite frames the first is about to record as good"""
    cfg["paths"]["build"].mkdir(parents=True, exist_ok=True)
    with open(cfg["paths"]["build"] / ".render.lock", "w") as f:
        if fcntl:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise CliError(f"another render of this episode is running ({f.name} is locked) -> wait for it to finish, or stop it, then re-run this command", 1)
            except OSError as e:  # e.g. a file system without locks: render anyway
                out(f"warning: cannot lock {f.name} ({e}); not protected against a second render of this episode")
        yield


def cmd_render(a, tl=None):
    cfg = config.resolve(a.dir)
    if not a.frames:
        gfx_render.require_browser(cfg)  # fail before any rendering when graphics need a browser that is not there
    tl = ensure_prep(cfg)
    scene = ensure_plan(cfg, tl, draft=a.draft)
    if a.frames and not re.fullmatch(r"\d+-\d+", a.frames):
        raise CliError(f"--frames {a.frames}: expected A-B, e.g. --frames 0-120")
    if a.frames and int(a.frames.split("-")[0]) > int(a.frames.split("-")[1]):
        raise CliError(f"--frames {a.frames}: A must not exceed B, e.g. --frames 0-120")
    with render_lock(cfg):
        render_segments(a, cfg, tl, scene)


def render_segments(a, cfg, tl, scene):
    lo, hi = map(int, a.frames.split("-")) if a.frames else (0, tl["frames"] - 1)
    hi = min(hi, tl["frames"] - 1)
    workers, force = max(getattr(a, "workers", 1), 1), getattr(a, "force", False)
    sd, segs = segments.records_dir(cfg), segments.of(scene)
    keys = segments.keys_of(scene, segments.engine_inputs(cfg))
    cfg["paths"]["frames"].mkdir(parents=True, exist_ok=True)
    sd.mkdir(parents=True, exist_ok=True)
    for old in sd.glob("*.json*"):  # records of segments that no longer exist, and temp files of a crashed write
        if old.name.partition(".")[0] not in keys or old.suffix == ".tmp":
            old.unlink()
    todo, touched = [], []
    for s in segs:
        a0, b0 = max(s["start"], lo), min(s["end"], hi)
        if a0 > b0:
            continue
        span = f"segment {s['id']} [{s['start']}-{s['end']}]"
        act, miss = segments.decide(segments.load_record(sd, s["id"]), keys[s["id"]], media.bad_frames(cfg, s["start"], s["end"]), force)
        if act == "render":  # no record, another key or --force: the frames on disk are not trusted
            if a.frames:
                out(f"{span}: no current render of it, so its frames outside {a.frames} are stale: deleting the whole segment")
            for n in range(s["start"], s["end"] + 1):
                media.frame_path(cfg, n).unlink(missing_ok=True)
            segments.write_record(sd, s, keys[s["id"]], False)
            miss = list(range(s["start"], s["end"] + 1))
        frames = list(range(a0, b0 + 1)) if a.frames else miss  # --frames re-renders exactly that range
        if act == "finalize" and not a.frames:
            out(f"{span}: all frames present, marking complete")
            touched.append(s)
            continue
        if not frames:
            out(f"{span}: up to date, skipped")
            continue
        for n in frames:
            media.frame_path(cfg, n).unlink(missing_ok=True)
        out(f"{span}: rendering {len(frames)} of {s['end'] - s['start'] + 1} frames ({'new or changed' if act == 'render' else 'resuming' if act == 'resume' and not a.frames else 'requested'})")
        todo += frames
        touched.append(s)
    t0, err, bad = time.time(), None, []
    if todo:
        try:
            render_ranges(cfg, [tuple(map(int, r.split("-"))) for r in media.frame_ranges(sorted(todo))], workers)
            bad = [n for n in sorted(todo) if media.bad_frames(cfg, n, n)]
            if bad:  # truncated or missing frames: delete and re-render them once
                out(f"warning: {len(bad)} bad frame(s) ({', '.join(media.frame_ranges(bad))}); re-rendering once")
                for n in bad:
                    media.frame_path(cfg, n).unlink(missing_ok=True)
                render_ranges(cfg, [tuple(map(int, r.split("-"))) for r in media.frame_ranges(bad)], workers)
                bad = [n for n in bad if media.bad_frames(cfg, n, n)]
            out(f"rendered {len(todo)} frames in {time.time() - t0:.1f} s ({(time.time() - t0) / len(todo):.2f} s/frame, {workers} worker(s))")
        except CliError as e:  # one worker failed: the segments the others finished are still recorded below
            err = e
    for s in touched:  # complete only when every frame of the range passes the integrity check
        segments.write_record(sd, s, keys[s["id"]], not media.bad_frames(cfg, s["start"], s["end"]))
    if err:
        raise err
    if todo and bad:
        free = shutil.disk_usage(cfg["paths"]["frames"]).free / 1e9
        raise CliError(f"render left bad frames: {', '.join(media.frame_ranges(bad))} (disk free: {free:.1f} GB; a full disk truncates PNGs) -> free space if low, see {cfg['paths']['log']}, then re-run: "
                       + " ; ".join(f"stickman render {q(str(cfg['root']))}{' --draft' if a.draft else ''} --frames {r}" for r in media.frame_ranges(bad)), 1)
    manifest.write(cfg, scene, "render", a.frames or "all")
    out(f"render: frames in {cfg['paths']['frames']}")
    if cfg.get("graphics") and not a.frames:
        build_graphics(cfg, scene)


def build_graphics(cfg, scene, size=None, with_report=True):
    """SPEC 13: render the graphics layer of every segment whose key changed (no 3D frame is touched), write build/graphics_states.json and graphics_report.json.
    -> (layer list file relative to build/, captions_on_top) or (None, True) when the episode has no graphics. The browser is looked for only when there are graphics."""
    if not cfg.get("graphics"):
        return None, True
    with gfx_render.Gfx(cfg, scene, size, run_blender=run_blender) as gfx:
        lst, keys, stats = gfx.build_layer(out)
        if size is None:  # the files of the episode's own size; the animatic and stills reuse the same layer code at their own size
            b = cfg["paths"]["build"]
            write_json(b / "graphics_states.json", gfx_render.states_dump(gfx))
            if with_report:
                res = b / "resolved.json"
                rep = gfx_render.report(gfx, resolved=json.loads(res.read_text(encoding="utf-8")) if res.exists() else None)
                write_json(b / "graphics_report.json", rep)
                for w in gfx_render.contrast_warnings(rep):
                    out(f"warning: {w}")
            write_json(b / "graphics_layer.json", dict(stats, keys=keys, size=list(gfx.size), chrome=gfx.version))
        return str(lst.relative_to(cfg["paths"]["build"])), gfx.setup.tokens["captions_on_top"]


def ensure_report(cfg, scene):
    """build/graphics_report.json for the commands that do not render the layer (stills, animatic): written when it is missing or older than episode.json, build/timeline.json or
    build/scene.json (new audio or a re-plan moves frames); it costs about half a second (layout and sampled states, no layer is drawn). The contrast figures need build/frames and say
    so when they are not there. An episode without graphics has no report: a leftover one from before its graphics were removed is deleted."""
    rp = cfg["paths"]["build"] / "graphics_report.json"
    if not cfg.get("graphics"):
        rp.unlink(missing_ok=True)
        return
    ins = [cfg["paths"][k] for k in ("episode", "timeline", "scene")]
    if rp.exists() and rp.stat().st_mtime >= max((f.stat().st_mtime for f in ins if f.exists()), default=0):
        return
    with gfx_render.Gfx(cfg, scene, run_blender=run_blender) as gfx:
        res = cfg["paths"]["build"] / "resolved.json"
        write_json(rp, gfx_render.report(gfx, resolved=json.loads(res.read_text(encoding="utf-8")) if res.exists() else None))


def cmd_graphics(a):
    cfg = config.resolve(a.dir)
    gfx_render.require_browser(cfg)  # fail before any rendering when graphics need a browser that is not there
    if not cfg["graphics"]:
        raise CliError(f"{cfg['paths']['episode']} has no `graphics` list -> add one (elements, verbs and anchors: stickman caps --json) and re-run: stickman graphics {q(str(cfg['root']))}")
    tl = ensure_prep(cfg)
    scene = ensure_plan(cfg, tl, draft=a.draft, any_quality=True)
    b = cfg["paths"]["build"]
    with gfx_render.Gfx(cfg, scene, run_blender=run_blender) as gfx:
        t0 = time.time()
        lst, keys, stats = gfx.build_layer(out, force=a.force)
        write_json(b / "graphics_states.json", gfx_render.states_dump(gfx))
        res = b / "resolved.json"
        rep = gfx_render.report(gfx, resolved=json.loads(res.read_text(encoding="utf-8")) if res.exists() else None)
        write_json(b / "graphics_report.json", rep)
        for w in gfx_render.contrast_warnings(rep):
            out(f"warning: {w}")
        write_json(b / "graphics_layer.json", dict(stats, keys=keys, size=list(gfx.size), chrome=gfx.version))
        sheet, phone = gfx_render.contact_sheet(gfx, media.ffmpeg, b / "graphics_sheet.png", b / "graphics_sheet_phone.png")
        layer_mb = sum(gfx.layer_files(s)[0].stat().st_size for s in gfx.seg_list()) / 1e6
    out(f"graphics: layer {lst}  ({stats['rendered']} segment(s) rendered, {stats['skipped']} up to date; {stats['frames_drawn']} frames drawn in {stats['seconds']:.1f} s, layer {layer_mb:.1f} MB)")
    out(f"graphics: sheet {sheet}  phone {phone}  report {b / 'graphics_report.json'}  states {b / 'graphics_states.json'}")


def overlay_graphics(cfg, scene, frames_png, size):
    """put the graphics layer on stills: [(frame, png path)] rendered by the engine at `size`; each file is replaced by the composite"""
    if not cfg.get("graphics"):
        return
    with gfx_render.Gfx(cfg, scene, size, run_blender=run_blender) as gfx:
        for f, png in frames_png:
            layer = Path(png).with_suffix(".layer.png")
            layer.write_bytes(gfx.png_frame(f))
            comp = Path(png).with_suffix(".comp.png")
            gfx_render.overlay_png(png, layer, comp, media.ffmpeg)
            os.replace(comp, png)
            layer.unlink()


def cmd_mux(a):
    cfg = config.resolve(a.dir)
    gfx_render.require_browser(cfg)  # fail before any rendering when graphics need a browser that is not there
    tl = ensure_prep(cfg)
    scene = ensure_plan(cfg, tl, draft=a.draft)
    with render_lock(cfg):  # build/frames_tr is rebuilt on every mux: one mux (or render) per episode at a time
        tr = transitions.bake(cfg, scene)  # the frames with the file's transitions and fades blended in, when it has any
        layer, caps_top = build_graphics(cfg, scene)
        mp4 = media.mux(cfg, tl, draft=a.draft, keys=current_keys(cfg, scene), report=not getattr(a, "no_report", False), frames="frames_tr" if tr else "frames",
                        **(dict(layer=layer, captions_on_top=caps_top) if layer else {}))
    manifest.write(cfg, scene, "mux")
    out(f"mux: {mp4} ({mp4.stat().st_size / 1e6:.1f} MB)")


def cue_frame(cfg, scene, cue, what):
    try:
        frame = max(config.parse_cue(cue, scene["lines"], scene["render"]["fps"], cfg["style"]["shots"]["preroll"]), 0)
    except (ValueError, TypeError, IndexError) as e:
        raise CliError(f"{what} cue {cue!r}: {e}")
    if frame >= scene["render"]["frames"]:
        raise CliError(f"{what} cue {cue!r} is past the end of the video ({scene['render']['frames'] / scene['render']['fps']:.1f} s) -> use a cue inside it, e.g. --at line:1")
    return frame


def render_frames(cfg, frames, prof):
    """engine `frames` mode: render [(frame, png path)] at output profile `prof` (resolution, samples, dof), the scene.json untouched"""
    spec = cfg["paths"]["build"] / "frames_spec.json"
    cfg["paths"]["build"].mkdir(parents=True, exist_ok=True)
    write_json(spec, dict(frames=[[f, str(p)] for f, p in frames], **{k: prof[k] for k in ("width", "height", "samples", "dof")}))
    run_blender(cfg, "frames", str(spec))


def cmd_still(a):
    cfg = config.resolve(a.dir)
    gfx_render.require_browser(cfg)  # fail before any rendering when graphics need a browser that is not there
    scene = ensure_plan(cfg, ensure_prep(cfg), any_quality=True)
    frame = cue_frame(cfg, scene, a.at, "--at")
    dest = Path(a.out) if a.out else cfg["paths"]["out"] / f"{cfg['slug']}_still_{frame:04d}.png"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.unlink(missing_ok=True)
    render_frames(cfg, [(frame, dest.resolve())], cfg["profiles"][a.profile])
    if not dest.exists():
        raise CliError(f"no still was written -> see {cfg['paths']['log']}, then re-run: stickman still {q(str(cfg['root']))} --at {a.at}", 1)
    prof = cfg["profiles"][a.profile]
    overlay_graphics(cfg, scene, [(frame, dest)], (prof["width"], prof["height"]))
    out(f"still: {dest} (frame {frame}, profile {a.profile})")


def cmd_animatic(a):
    cfg = config.resolve(a.dir)
    gfx_render.require_browser(cfg)  # fail before any rendering when graphics need a browser that is not there
    tl = ensure_prep(cfg)
    scene = ensure_plan(cfg, tl, any_quality=True)
    gfx_render.check_layout(cfg, scene)  # a diagram that does not fit fails here, before the Blender render
    segs = animatic.segments(scene["shots"], tl["fps"])
    d = cfg["paths"]["build"] / "animatic"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    names = [f"a_{i:04d}.png" for i in range(len(segs))]
    render_frames(cfg, [(sg["still"], d / n) for sg, n in zip(segs, names)], cfg["profiles"]["animatic"])
    missing = [n for n in names if not (d / n).exists()]
    if missing:
        raise CliError(f"{len(missing)} animatic stills were not written (first: {missing[0]}) -> see {cfg['paths']['log']}, then re-run: stickman animatic {q(str(cfg['root']))}", 1)
    dest = Path(a.out) if a.out else cfg["paths"]["out"] / f"{cfg['slug']}_animatic.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    prof = cfg["profiles"]["animatic"]
    layer, caps_top = build_graphics(cfg, scene, (prof["width"], prof["height"]))
    ensure_report(cfg, scene)
    animatic.assemble(cfg, tl, segs, [f"animatic/{n}" for n in names], dest.resolve(), ids=a.ids, **(dict(layer=layer, captions_on_top=caps_top) if layer else {}))
    out(f"animatic: {dest} ({len(segs)} stills, {tl['frames'] / tl['fps']:.1f} s, {dest.stat().st_size / 1e6:.1f} MB)")


def cmd_resolve(a):
    cfg = config.resolve(a.dir)
    ensure_plan(cfg, ensure_prep(cfg), any_quality=True)
    run_blender(cfg, "resolve")
    out(f"resolve: {cfg['paths']['build'] / 'resolved.json'}")


def cmd_thumb(a):
    cfg = config.resolve(a.dir)
    scene = ensure_plan(cfg, ensure_prep(cfg))
    render = lambda f, dest: render_frames(cfg, [(f, dest.resolve())], cfg["profiles"][scene["render"].get("quality", "final")])
    path, frame = media.thumb(cfg, scene, a.frame, a.at, keys=current_keys(cfg, scene), render=render)
    out(f"thumb: {path} (frame {frame})")


def cmd_captions(a):
    """subtitle files from the caption timing of captions.ass (SPEC 12.4); no flag writes both"""
    cfg = config.resolve(a.dir)
    cues = captions.subtitle_cues(cfg, ensure_prep(cfg))
    for ext, dest, fmt in (("srt", a.srt, captions.srt), ("vtt", a.vtt, captions.vtt)):
        if dest is None and (a.srt is not None or a.vtt is not None):
            continue
        path = Path(dest) if dest else cfg["paths"]["out"] / f"{cfg['slug']}.{ext}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(fmt(cues), encoding="utf-8")
        out(f"captions: {path} ({len(cues)} cues)")


def cmd_strip(a):
    cfg = config.resolve(a.dir)
    if a.to <= a.start:
        raise CliError("--to must be greater than --from -> e.g. stickman strip <dir> --from 100 --to 300")
    out(f"strip: {media.strip(cfg, a.start, a.to, a.every)}")


def cmd_all(a):
    cfg = config.resolve(a.dir)
    tl = ensure_prep(cfg, force=True)
    ensure_plan(cfg, tl, draft=a.draft, force=True)
    a.frames = None
    cmd_render(a)
    cmd_mux(a)


# ---------------------------------------------------------------- doctor

HINTS = {"apt-get": "sudo apt install {apt}", "dnf": "sudo dnf install {pkg}", "pacman": "sudo pacman -S {pkg}",
         "brew": "brew install {brew}", "winget": "winget install {win}"}
PKG = {"blender": dict(apt="blender", pkg="blender", brew="--cask blender", win="BlenderFoundation.Blender"),
       "ffmpeg": dict(apt="ffmpeg", pkg="ffmpeg", brew="ffmpeg", win="Gyan.FFmpeg")}


def hint(tool):
    for mgr, tpl in HINTS.items():
        if shutil.which(mgr):
            return tpl.format(**PKG[tool])
    return f"install {tool} from its website"


def cmd_doctor(a):
    ok = True

    def line(good, text, tool=None, fix=None):
        nonlocal ok
        ok &= good
        out(("✓ " if good else "✗ ") + text + ("" if good or not (tool or fix) else f"  -> {fix or hint(tool)}"))

    def version(text):
        m = re.search(r"(\d+)\.(\d+)", text)
        return (int(m.group(1)), int(m.group(2))) if m else None

    line(sys.version_info >= (3, 10), f"python {platform.python_version()} (need 3.10+)")
    ff = shutil.which("ffmpeg")
    ver = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.splitlines()[0] if ff else ""
    v = version(ver.split(" version ")[-1]) if ver else None
    old_ff = bool(v) and v < (4, 4) and ver.split(" version ")[-1][:1] != "N"  # git builds ("N-12345") are assumed new
    line(bool(ff) and not old_ff, (ver or "ffmpeg not found") + (" (need 4.4+ for amix/xstack options)" if old_ff else ""), "ffmpeg")
    fp = shutil.which("ffprobe")
    line(bool(fp), "ffprobe found" if fp else "ffprobe not found", "ffmpeg")
    if ff:
        filt = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        line(bool(re.search(r"\bass\b.*libass", filt)), "libass (ass filter) available" if " ass " in filt else "ffmpeg lacks libass (ass filter)", "ffmpeg")
    bl = shutil.which("blender")
    bver = subprocess.run(["blender", "--version"], capture_output=True, text=True).stdout.splitlines()[0] if bl else ""
    bv = version(bver)
    old_bl = bool(bv) and bv < (4, 2)
    line(bool(bl) and not old_bl, (bver or "blender not found") + (" (need 4.2+)" if old_bl else ""), "blender",
         "install Blender 4.2+ from https://www.blender.org/download/ (or: flatpak install flathub org.blender.Blender / snap install blender --classic); distro packages are often too old" if old_bl or not bl else None)
    if bl:
        with tempfile.TemporaryDirectory() as td:
            png = Path(td) / "t.png"
            script = Path(td) / "t.py"
            script.write_text(
                "import bpy, sys\ns = bpy.context.scene\n"
                "ids = [e.identifier for e in s.render.bl_rna.properties['engine'].enum_items]\n"
                "s.render.engine = 'BLENDER_EEVEE_NEXT' if 'BLENDER_EEVEE_NEXT' in ids else 'BLENDER_EEVEE'\n"
                f"s.render.resolution_x = s.render.resolution_y = 64\ns.render.resolution_percentage = 100\n"
                f"s.render.filepath = {str(png)!r}\nbpy.ops.render.render(write_still=True)\n", encoding="utf-8")
            try:
                r = subprocess.run(["blender", "-b", "--factory-startup", "-P", str(script)], capture_output=True, timeout=180)
                good = png.exists()
            except subprocess.TimeoutExpired:
                good = False
            line(good, "EEVEE headless 64x64 render" if good else "EEVEE headless render failed (needs working OpenGL/EGL; try xvfb-run or a GPU driver)")
    line(ENGINE.exists(), f"engine {ENGINE}" if ENGINE.exists() else f"{ENGINE} missing -> update the repo")
    return 0 if ok else 1


# ---------------------------------------------------------------- library (SPEC 10.4)

def lib_index(strict=True):
    index, problems = library.scan()
    if problems and not strict:  # list/show: report and carry on with the assets that are valid
        for p in problems:
            print(f"warning: {p}", file=sys.stderr)
    elif problems:
        raise CliError("library problems:\n  " + "\n  ".join(problems) + "\n-> fix them, then re-run: stickman library check")
    return index


def lib_asset(index, aid):
    if aid not in index:
        raise CliError(f"unknown asset \"{aid}\" -> run: stickman library list (character look presets: stickman library list --kind preset)")
    return index[aid]


def cmd_library_list(a):
    if a.kind == "preset":  # character look presets (also in `caps --json` presets.characters); world, caption and style presets: `stickman presets`
        for i, v in preset_file("characters").items():
            if not a.tag or a.tag in v["look"].values():
                out(f"{i:<24} {'preset':<7} {v['label']}  [{', '.join(str(x) for k, x in v['look'].items() if k in ('top', 'hat', 'hair'))}]")
        return
    infos = [dict(i, kind=i["kind"]) for i in lib_index(False).values()] + [dict(t, kind="graphic") for t in graphics.scan_templates().values()]  # graphics templates (SPEC 13.2)
    for i in sorted(infos, key=lambda i: (i["kind"], i["id"])):
        m = i["meta"]
        if (a.kind and i["kind"] != a.kind) or (a.tag and a.tag not in m["tags"]):
            continue
        out(f"{i['id']:<24} {i['kind']:<7} {m['label']}  [{', '.join(m['tags'])}]")


def cmd_library_show(a):
    index = lib_index(False)
    presets = preset_file("characters")
    if a.id not in index and a.id not in graphics.scan_templates() and a.id in presets:  # a character look preset: its label and look fields
        out(json.dumps(dict(id=a.id, kind="preset", **presets[a.id]), indent=2, ensure_ascii=False))
        out(f"# use it as cast.<id>.preset = \"{a.id}\"; any look field can be overridden in cast.<id>.look (stickman caps --json: presets.looks)")
        return
    info = index.get(a.id) or graphics.scan_templates().get(a.id) or lib_asset(index, a.id)
    out(json.dumps(info["meta"], indent=2, ensure_ascii=False))
    for name, d in info["meta"].get("parts", {}).items():
        out(f"# part {info['id']}.{name}: {d}")
    out(f"# {info['dir']}")


def cmd_library_new(a):
    try:
        d = library.scaffold(a.kind, a.id, a.label, a.root)
    except ValueError as e:
        raise CliError(f"{e} -> pick another id, or edit the existing asset")
    out(f"created {d}")
    out(f"next: edit it, then: stickman library preview {a.id} && stickman library check")


def cmd_library_check(a):
    index, problems = library.scan()
    problems += [p for i in index.values() if (p := library.import_check(i))]
    problems += graphics.template_errors()
    if problems:
        raise CliError("library check failed:\n  " + "\n  ".join(problems))
    out(f"library ok: {len(index)} assets and {len(graphics.scan_templates())} graphics templates ({', '.join(str(r) for r in library.roots())})")


def cmd_library_preview(a):
    info = lib_asset(lib_index(), a.id)
    try:
        given = json.loads(a.params) if a.params else {}
    except json.JSONDecodeError as e:
        raise CliError(f"--params is not valid JSON ({e}) -> e.g. --params '{{\"label\": \"NORTH\"}}'")
    params, errs = library.resolve_params(info["meta"], given)
    if errs:
        raise CliError("bad --params:\n  " + "\n  ".join(errs))
    if not shutil.which("blender"):
        raise CliError("blender not found on PATH -> run: stickman doctor", 1)
    kind, outdir = info["kind"], Path(a.out).parent if a.out else Path("library-previews")
    final = Path(a.out) if a.out else outdir / f"{a.id}.png"
    tmp = Path(tempfile.mkdtemp(prefix="stickman-preview-"))
    if kind == "set":
        cams = [a.cam] if a.cam else list(info["meta"]["cams"])
        bad = [c for c in cams if c not in info["meta"]["cams"]]
        if bad:
            raise CliError(f"{a.id} has no cam {bad[0]!r} (have: {', '.join(info['meta']['cams'])}) -> pass --cam <name>")
        if a.out and len(cams) > 1:
            raise CliError("--out needs a single image -> add --cam <name>")
        paths = {c: str(final if a.out else outdir / f"{a.id}__{c}.png") for c in cams}
    elif kind == "prop":
        paths = {"view": str(final)}
    else:
        paths = {f"f{i}": str(tmp / f"f{i}.png") for i in range(4)}
    try:
        spec = json.dumps(dict(id=a.id, params=given, paths=paths))
        r = subprocess.run(["blender", "-b", "--factory-startup", "-P", str(PREVIEW), "--", spec], capture_output=True, text=True)
        missing = [p for p in paths.values() if not Path(p).exists()]
        if r.returncode or missing:
            tail = "\n".join((r.stdout + r.stderr).splitlines()[-20:])
            raise CliError(f"preview failed (blender exit {r.returncode}); last output:\n{tail}\n-> fix the build, then re-run: stickman library preview {a.id}", 1)
        if kind == "effect":
            final.parent.mkdir(parents=True, exist_ok=True)
            ff = ["ffmpeg", "-v", "error", "-y", *[x for p in paths.values() for x in ("-i", p)], "-filter_complex", "hstack=inputs=4", str(final)]
            if subprocess.run(ff).returncode:
                raise CliError("ffmpeg could not tile the frames -> run: stickman doctor", 1)
            paths = {"tiles": str(final)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for p in paths.values():
        out(f"wrote {p}")
    for line in (r.stdout.splitlines()):
        if line.startswith("WARN:"):
            out(f"warning: {line[5:].strip()}")


# ---------------------------------------------------------------- argparse

def build_parser():
    ap = argparse.ArgumentParser(prog="stickman", description=f"stickman-shorts {__version__}: voice clips to a 3D stickman dialogue video")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_, dir_=True):
        p = sub.add_parser(name, help=help_)
        if dir_:
            p.add_argument("dir", help="episode folder")
        p.set_defaults(fn=fn)
        return p

    p = add("new", cmd_new, "scaffold an episode folder")
    p.add_argument("--example")
    p.add_argument("--title")
    p.add_argument("--format", choices=list(config.FORMATS))
    p.add_argument("--cast", nargs="+", metavar="id:Name:preset[:voice_id]")
    p.add_argument("--time", choices=config.TIMES)
    p.add_argument("--left", metavar="kind:LABEL")
    p.add_argument("--right", metavar="kind:LABEL")
    p.add_argument("--captions")
    p.add_argument("--grade")
    p.add_argument("--ambience")
    p.add_argument("--narrator", action="store_true", help="add an off-screen narrator (lines may use who: narrator)")
    p.add_argument("--narrator-voice", metavar="ID", help="ElevenLabs voice id for the narrator (implies --narrator)")
    p.add_argument("--crowd", type=int, metavar="N", help="extras walking the street (0-30)")
    p.add_argument("--force", action="store_true")
    p = add("presets", cmd_presets, "list preset ids", dir_=False)
    p.add_argument("kind", nargs="?", choices=["characters", "worlds", "styles"])
    p.add_argument("--json", action="store_true")
    p = add("set", cmd_set, "edit episode.json fields")
    p.add_argument("assign", nargs="+", metavar="path=value")
    p = add("caps", cmd_caps, "every enum and capability an episode file can use", dir_=False)
    p.add_argument("--json", action="store_true")
    p = add("validate", cmd_validate, "check episode.json without audio (exit 2 on errors)")
    p.add_argument("--json", action="store_true")
    p = add("lines", cmd_lines, "line / audio status table")
    p.add_argument("--changed", action="store_true")
    p.add_argument("--json", action="store_true")
    p = add("fetch", cmd_fetch, "download or copy clips")
    p.add_argument("items", nargs="+", metavar="N=url-or-path")
    add("prep", cmd_prep, "audio -> dialogue.wav + timeline.json")
    add("plan", cmd_plan, "timeline -> scene.json + captions.ass")
    p = add("stills", cmd_stills, "one still per shot + contact sheet")
    p.add_argument("--draft", action="store_true")
    p = add("render", cmd_render, "render PNG frames by segment: unchanged segments are skipped, an interrupted one resumes")
    p.add_argument("--draft", action="store_true")
    p.add_argument("--frames", metavar="A-B")
    p.add_argument("--force", action="store_true", help="re-render every segment")
    p.add_argument("--workers", type=int, default=1, metavar="N", help="Blender processes to render dirty frames with (default 1)")
    p = add("mux", cmd_mux, "frames + audio -> mp4 (--draft: out/<slug>_draft.mp4 from draft frames)")
    p.add_argument("--draft", action="store_true")
    p.add_argument("--no-report", action="store_true", help="skip build/audio_report.json (it costs four extra ffmpeg passes over the audio)")
    p = add("thumb", cmd_thumb, "thumbnail with the title (frame: --frame N, or --at <cue>, else style.thumb.at, else the widest mouth in the first close-up); a frame that is not rendered yet is rendered alone")
    p.add_argument("--frame", type=int)
    p.add_argument("--at", metavar="CUE", type=lambda v: float(v) if re.fullmatch(r"\d+(\.\d+)?", v) else v, help='cue: seconds, "line:N", "line:N+40%%", "line:N+1.5s"')
    p = add("still", cmd_still, "render exactly one frame at a cue to a PNG")
    p.add_argument("--at", metavar="CUE", required=True, type=lambda v: float(v) if re.fullmatch(r"\d+(\.\d+)?", v) else v, help='cue: seconds, "line:N", "line:N+40%%", "line:N+1.5s"')
    p.add_argument("--profile", choices=list(config.PROFILES), default="still")
    p.add_argument("--out", metavar="FILE.png")
    p = add("animatic", cmd_animatic, "one still per shot held for its duration, with the audio mix, captions and cards -> out/<slug>_animatic.mp4")
    p.add_argument("--ids", action="store_true", help="burn the current line id and the timecode into a corner")
    p.add_argument("--out", metavar="FILE.mp4")
    add("resolve", cmd_resolve, "write build/resolved.json: camera and per-character screen boxes per shot (no rendering)")
    p = add("captions", cmd_captions, "write subtitle files (.srt, .vtt) with the caption timing; no flag writes both into out/")
    p.add_argument("--srt", nargs="?", const="", metavar="FILE", help="write SubRip (default out/<slug>.srt)")
    p.add_argument("--vtt", nargs="?", const="", metavar="FILE", help="write WebVTT (default out/<slug>.vtt)")
    p = add("graphics", cmd_graphics, "render only the graphics layer (cached per segment), the report and a contact sheet of every element")
    p.add_argument("--draft", action="store_true")
    p.add_argument("--force", action="store_true", help="re-render every segment's layer")
    p = add("strip", cmd_strip, "12-frame motion strip")
    p.add_argument("--from", dest="start", type=int, required=True)
    p.add_argument("--to", type=int, required=True)
    p.add_argument("--every", type=int)
    p = add("all", cmd_all, "prep, plan, render, mux")
    p.add_argument("--draft", action="store_true")
    add("doctor", cmd_doctor, "check tools", dir_=False)
    lp = sub.add_parser("library", help="asset library: list, show, new, check, preview")
    ls = lp.add_subparsers(dest="lib_cmd", required=True)
    p = ls.add_parser("list", help="list sets, props, effects and graphics templates")
    p.add_argument("--kind", choices=[*library.KINDS, "graphic", "preset"], help="set, prop, effect, graphic (2D templates) or preset (character looks; world, caption and style presets: stickman presets)")
    p.add_argument("--tag")
    p.set_defaults(fn=cmd_library_list)
    p = ls.add_parser("show", help="print an asset.json")
    p.add_argument("id")
    p.set_defaults(fn=cmd_library_show)
    p = ls.add_parser("new", help="scaffold a placeholder asset")
    p.add_argument("kind", choices=list(library.KINDS))
    p.add_argument("id")
    p.add_argument("--label")
    p.add_argument("--root", metavar="DIR", help="library root to scaffold into (default: the repo's library/; use a STICKMAN_LIBRARY_PATH root for private assets)")
    p.set_defaults(fn=cmd_library_new)
    p = ls.add_parser("check", help="validate every asset.json and import every build file")
    p.set_defaults(fn=cmd_library_check)
    p = ls.add_parser("preview", help="render a still of an asset alone")
    p.add_argument("id")
    p.add_argument("--params", metavar="JSON")
    p.add_argument("--out", metavar="FILE.png")
    p.add_argument("--cam")
    p.set_defaults(fn=cmd_library_preview)
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a) or 0
    except CliError as e:
        print(f"error: {e}", file=sys.stderr)
        return e.code
