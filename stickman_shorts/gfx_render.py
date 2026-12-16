"""Graphics layer, part 3: the browser (headless Chrome over the DevTools pipe, standard library only), per-segment layer videos and their cache
keys, stills, the measurements report, the contact sheet and the manifest block (SPEC 13.5 to 12.9)."""
import atexit
import base64
import hashlib
import json
import mimetypes
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, graphics as G, gfx_plan as P, library, manifest, segments
from .config import REPO, CliError, q

PAGE = REPO / "stickman_shorts" / "graphics_page.html"
BROWSERS = ("google-chrome", "chromium", "chromium-browser", "chrome")
BROWSER_ENV = "STICKMAN_CHROME"
NO_SANDBOX_ENV = "STICKMAN_CHROME_NO_SANDBOX"
CODE_FILES = ("graphics.py", "gfx_plan.py", "gfx_render.py", "graphics_page.html")  # what changes how a state is computed or drawn: part of every layer key
FLAGS = [  # SPEC 13.4: the browser is local-only. No network name resolves, every request (IP addresses and loopback too) goes to a closed local proxy port, nothing is fetched in the background, the profile is throwaway.
    "--headless=new", "--remote-debugging-pipe", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1", "--force-color-profile=srgb",
    "--font-render-hinting=none", "--disable-lcd-text", "--no-first-run", "--no-default-browser-check", "--mute-audio",
    "--host-resolver-rules=MAP * ~NOTFOUND", "--proxy-server=http://127.0.0.1:1", "--proxy-bypass-list=<-loopback>", "--disable-background-networking", "--disable-component-update", "--disable-sync", "--disable-extensions",
    "--disable-default-apps", "--metrics-recording-only", "--disable-features=Translate,MediaRouter,OptimizationHints,AutofillServerCommunication"]


def find_browser(configured=None, env=None):
    """path of the Chrome/Chromium to use: STICKMAN_CHROME, else style.graphics.browser, else the first of google-chrome, chromium, chromium-browser, chrome on PATH; None when none"""
    env = os.environ if env is None else env
    for c in (env.get(BROWSER_ENV), configured):
        if c:
            return c if shutil.which(c) else None
    return next((p for n in BROWSERS if (p := shutil.which(n))), None)


def pixel_tokens(tk):
    """the tokens that can change a pixel of the layer: not `captions_on_top` (mux order), `browser` (the version is in the key) or `plate_contrast` (its outcome is `plate`)"""
    return {k: v for k, v in tk.items() if k not in ("captions_on_top", "browser", "plate_contrast")}


def require_browser(cfg):
    """the browser path for an episode with graphics (None without graphics: the browser is never looked for); a clear error when none is found"""
    if not cfg.get("graphics"):
        return None
    exe = find_browser((cfg.get("style") or {}).get("graphics", {}).get("browser"))
    if exe is None:
        raise CliError("graphics need Google Chrome or Chromium and none was found -> install one, put it on PATH, or set STICKMAN_CHROME=/path/to/chrome (or style.graphics.browser)", 2)
    return exe


def browser_version(exe):
    r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30)
    return r.stdout.strip() or "unknown"


def sha256_file(p):
    return manifest.sha256(p)


class Browser:
    """one headless Chrome driven over the DevTools pipe (fds 3 and 4, NUL-framed JSON). POSIX only: another transport is needed on Windows.
    The browser exits when the pipe closes, so it also dies with the CLI (killed or not); close() and atexit kill it on every normal path."""

    def __init__(self, exe, work, size, page_text):
        if os.name != "posix":
            raise CliError("graphics need a POSIX system (the DevTools pipe transport has no Windows version yet)", 1)
        self.exe, self.work, self.size, self.n, self.buf, self.pid = exe, Path(work), size, 0, b"", None
        self.work.mkdir(parents=True, exist_ok=True)
        self.profile = self.work / "chrome-profile"
        shutil.rmtree(self.profile, ignore_errors=True)
        self.page = self.work / "page.html"
        self.page.write_text(page_text, encoding="utf-8")
        self.log = open(self.work / "chrome.log", "wb")
        r1, w1 = os.pipe()
        r2, w2 = os.pipe()
        args = [exe, *FLAGS, f"--user-data-dir={self.profile}", "about:blank"]
        if os.geteuid() == 0 or os.environ.get(NO_SANDBOX_ENV):
            args.insert(1, "--no-sandbox")  # Chrome refuses to run as root otherwise; also for containers without user namespaces
        logfd = os.open(self.work / "chrome.log", os.O_WRONLY | os.O_APPEND)
        try:
            # posix_spawn (no preexec_fn: not safe with threads) maps our pipe ends to fds 3 and 4 in the child
            self.pid = os.posix_spawn(exe if os.sep in exe else shutil.which(exe), args, os.environ,
                                      file_actions=[(os.POSIX_SPAWN_DUP2, r1, 3), (os.POSIX_SPAWN_DUP2, w2, 4), (os.POSIX_SPAWN_DUP2, logfd, 2)])
        finally:
            os.close(r1)
            os.close(w2)
            os.close(logfd)
        self.w, self.r = os.fdopen(w1, "wb", 0), os.fdopen(r2, "rb", 0)
        atexit.register(self.close)
        self.old_term = None
        if signal.getsignal(signal.SIGTERM) is signal.SIG_DFL:  # a plain `kill` unwinds through finally/atexit
            self.old_term = signal.SIG_DFL
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
        try:
            tid = self.call("Target.createTarget", url="about:blank")["targetId"]
            self.sid = self.call("Target.attachToTarget", targetId=tid, flatten=True)["sessionId"]
            self.call("Emulation.setDeviceMetricsOverride", sess=1, width=size[0], height=size[1], deviceScaleFactor=1, mobile=False)
            self.call("Emulation.setDefaultBackgroundColorOverride", sess=1, color=dict(r=0, g=0, b=0, a=0))
            self.call("Page.enable", sess=1)
            self.call("Page.navigate", sess=1, url=self.page.resolve().as_uri())
            for _ in range(200):
                if self.eval("document.readyState") == "complete":
                    break
                time.sleep(0.05)
            self.eval("Promise.all([...document.fonts].map(f => f.load())).then(() => document.fonts.ready).then(() => 1)", wait=True)  # the page's own faces load only when used: load them before the first measure
        except (RuntimeError, OSError) as e:
            self.close()
            hint = f" -> if Chrome cannot start its sandbox here, set {NO_SANDBOX_ENV}=1; see {self.work / 'chrome.log'}"
            raise CliError(f"cannot drive {exe}: {e}{hint}", 1)

    def call(self, method, sess=0, **params):
        self.n += 1
        m = dict(id=self.n, method=method, params=params)
        if sess:
            m["sessionId"] = self.sid
        try:
            self.w.write(json.dumps(m).encode() + b"\0")
        except OSError:
            raise RuntimeError("the browser closed the pipe")  # not a BrokenPipeError: that name is for the encoder's pipe
        while True:
            while b"\0" not in self.buf:
                d = self.r.read(1 << 20)
                if not d:
                    raise RuntimeError("the browser closed the pipe")
                self.buf += d
            msg, self.buf = self.buf.split(b"\0", 1)
            msg = json.loads(msg)
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg["result"]

    def eval(self, expr, wait=False):
        r = self.call("Runtime.evaluate", sess=1, expression=expr, awaitPromise=wait, returnByValue=True)
        if "exceptionDetails" in r:
            d = r["exceptionDetails"]
            raise RuntimeError(f"page error: {d.get('exception', {}).get('description') or d.get('text')}")
        return r["result"].get("value")

    def measure(self, strings, weight, family):
        return self.eval(f"measure({json.dumps(strings)}, {weight}, {json.dumps(family)})")

    def draw(self, state):
        self.eval(f"draw({json.dumps(state, separators=(',', ':'))})")

    def screenshot(self):
        return base64.b64decode(self.call("Page.captureScreenshot", sess=1, format="png", optimizeForSpeed=True)["data"])

    def close(self):
        if self.pid is None:
            return
        pid, self.pid = self.pid, None
        for f in (self.w, self.r):
            try:
                f.close()
            except OSError:
                pass
        for sig, wait in ((signal.SIGTERM, 3.0), (signal.SIGKILL, 3.0)):
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                break
            t = time.time()
            while time.time() - t < wait:
                try:
                    if os.waitpid(pid, os.WNOHANG)[0]:
                        pid = None
                        break
                except ChildProcessError:
                    pid = None
                    break
                time.sleep(0.02)
            if pid is None:
                break
        self.log.close()
        shutil.rmtree(self.profile, ignore_errors=True)
        atexit.unregister(self.close)
        if self.old_term is not None and signal.getsignal(signal.SIGTERM) is not self.old_term:
            signal.signal(signal.SIGTERM, self.old_term)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# ---------------------------------------------------------------- the page: templates, fonts, images
def split_template(info):
    """(css, html) of a template.html: the <style> blocks and the markup"""
    text = (info["dir"] / "template.html").read_text(encoding="utf-8")
    css = "\n".join(re.findall(r"<style>(.*?)</style>", text, re.S))
    return css, re.sub(r"<style>.*?</style>", "", text, flags=re.S).strip()


def resolve_file(cfg, rel, what):
    """a file named in the episode: inside the episode folder, else inside a library root. Anything outside both is refused."""
    roots = [cfg["root"], *[r.resolve() for r in library.roots()]]
    for base in roots:
        p = (base / rel).resolve()
        if p.is_file() and any(p.is_relative_to(Path(r).resolve()) for r in roots):
            return p
    raise CliError(f"{what}: {rel!r} is not a file inside the episode folder or the library -> put the file in {cfg['root']} and use a relative path")


def image_dims(p):
    """(width, height) of a PNG, JPEG, GIF or WebP file read from its header, else None"""
    b = Path(p).read_bytes()[:65536 * 4]
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", b[16:24])
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<HH", b[6:10])
    if b[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(b):
            if b[i] != 0xFF:
                i += 1
                continue
            m = b[i + 1]
            if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", b[i + 5:i + 9])
                return w, h
            i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        if b[12:16] == b"VP8X":
            return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
        if b[12:16] == b"VP8 ":
            return struct.unpack("<HH", b[26:30])[0] & 0x3FFF, struct.unpack("<HH", b[26:30])[1] & 0x3FFF
        if b[12:16] == b"VP8L":
            v = int.from_bytes(b[21:25], "little")
            return (v & 0x3FFF) + 1, ((v >> 14) & 0x3FFF) + 1
    return None


def data_url(p):
    mime = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
    return f"data:{mime};base64," + base64.b64encode(Path(p).read_bytes()).decode()


class Setup:
    """everything the episode's graphics need besides the cues: resolved items, templates, fonts, images (with their hashes and licences)"""

    def __init__(self, cfg, scene):
        self.cfg, self.scene = cfg, scene
        raw = cfg.get("graphics") or []
        st = (cfg.get("style") or {}).get("graphics")
        self.tokens = G.merge_tokens(st)
        self.index = G.scan_templates()
        self.raw = raw
        self.lines, self.fps, self.frames = scene["lines"], scene["render"]["fps"], scene["render"]["frames"]
        preroll = cfg["style"]["shots"]["preroll"]
        try:
            self.resolved = G.resolve_items(raw, self.lines, self.fps, self.frames, preroll)
        except G.GraphicsError as e:
            raise CliError(f"{e} -> fix the cue: stickman set {q(str(cfg['root']))} 'graphics[N].at=<cue>'")
        self.fonts, self.images = [], {}
        for i, ff in enumerate(self.tokens["font"]["files"]):
            p = resolve_file(cfg, ff["file"], f"style.graphics.font.files[{i}].file")
            self.fonts.append(dict(family=self.tokens["font"]["family"].split(",")[0].strip(), file=ff["file"], path=p, sha256=sha256_file(p), weight=ff.get("weight", 400),
                                   style=ff.get("style", "normal"), licence=ff["licence"], source=ff.get("source")))
        for i, g in enumerate(self.resolved):
            if g["type"] == "image":
                p = resolve_file(cfg, g["src"], f"graphics[{i}].src")
                self.images[g["id"]] = dict(file=g["src"], path=p, sha256=sha256_file(p), licence=g["licence"], dims=image_dims(p))
        self.templates = {}
        for g in self.resolved:
            self.templates.setdefault(g.get("template", f"gfx_{g['type']}"), None)
        for t in self.templates:
            self.templates[t] = self.index[t]
        self.anchor_keys = G.anchor_specs(self.resolved)

    def page_text(self):
        css, tpls = [], []
        for tid, info in sorted(self.templates.items()):
            c, h = split_template(info)
            css.append(c)
            tpls.append(f'<template id="tpl-{tid}">{h}</template>')
        faces = "\n".join(f"@font-face {{ font-family: \"{f['family']}\"; font-weight: {f['weight']}; font-style: {f['style']}; src: url(\"{data_url(f['path'])}\"); }}" for f in self.fonts)
        return (PAGE.read_text(encoding="utf-8").replace("/*FONTS*/", faces).replace("/*TEMPLATE_CSS*/", "\n".join(css)).replace("<!--TEMPLATES-->", "\n".join(tpls)))

    def assets(self):
        return {f"img:{k}": data_url(v["path"]) for k, v in self.images.items()}

    def items(self):
        out = []
        for g in self.resolved:
            tid = g.get("template", f"gfx_{g['type']}")
            params = library.resolve_params(self.templates[tid]["meta"], g.get("params"))[0]
            out.append(P.Item(g, (self.cfg.get("style") or {}).get("graphics"), tid, params))
        return out


class Measurer:
    """text widths at 100 px, cached on disk by (browser version, font files); the browser is started only for strings never measured"""

    def __init__(self, setup, work, browser_factory, version):
        self.setup, self.factory = setup, browser_factory
        env = hashlib.sha256(json.dumps([version, [f["sha256"] for f in setup.fonts]]).encode()).hexdigest()[:16]
        self.path = Path(work) / f"measure_{env}.json"
        try:
            self.cache = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.cache = {}
        self.dirty = False

    def __call__(self, strings, weight, family):
        miss = [s for s in strings if f"{family}|{weight}|{s}" not in self.cache]
        if miss:
            for s, w in zip(miss, self.factory().measure(miss, weight, family)):
                self.cache[f"{family}|{weight}|{s}"] = w
            self.dirty = True
        return [self.cache[f"{family}|{weight}|{s}"] for s in strings]

    def save(self):
        if self.dirty:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.cache), encoding="utf-8")
            self.dirty = False


# ---------------------------------------------------------------- anchors (3D) exported by the engine
def anchors_path(cfg):
    return cfg["paths"]["build"] / "anchors.json"


def ensure_anchors(cfg, scene, setup, run_blender):
    """build/anchors.json: the projected screen position per frame of every 3D anchor the graphics use, exported by the engine (resolve mode: no rendering).
    Re-run only when the scene, the anchors asked for or the engine inputs changed. -> {anchor key: [[x, y, visible] | None per frame]}"""
    keys = setup.anchor_keys
    if not keys:
        return {}
    stamp = hashlib.sha256(json.dumps([manifest.sha256(cfg["paths"]["scene"]), keys, segments.engine_inputs(cfg)], sort_keys=True).encode()).hexdigest()
    path = anchors_path(cfg)
    try:
        have = json.loads(path.read_text(encoding="utf-8"))
        if have.get("stamp") == stamp:
            return have["anchors"]
    except (OSError, ValueError):
        pass
    spec = cfg["paths"]["build"] / "anchors_spec.json"
    spec.write_text(json.dumps(dict(out=str(path), stamp=stamp, anchors=keys)), encoding="utf-8")
    path.unlink(missing_ok=True)
    run_blender(cfg, "resolve", env=dict(os.environ, STICKMAN_ANCHORS=str(spec)))
    try:
        have = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CliError(f"the engine wrote no {path} -> see {cfg['paths']['log']}; run: stickman resolve {q(str(cfg['root']))}", 1)
    missing = [k for k, v in have["anchors"].items() if v is None]
    if missing:
        raise CliError(f"3D anchor(s) not found in the built scene: {', '.join(missing)} -> a prop anchor is <set id>.<part name>, a part its build.py returns", 2)
    return have["anchors"]


def check_layout(cfg, scene):
    """lay every diagram out with measured text (no anchors, no 3D scene, the browser only for strings never measured) and raise a CliError when one does not fit: what `validate`
    can only estimate. Cheap enough to run before the stills and the animatic are rendered, so a diagram that does not fit fails in seconds, not after the Blender render."""
    if not any(isinstance(g, dict) and g.get("type") == "diagram" for g in cfg.get("graphics") or ()):
        return
    exe = require_browser(cfg)
    setup, version, work = Setup(cfg, scene), browser_version(exe), cfg["paths"]["build"] / "graphics"
    size, holder = (scene["render"]["width"], scene["render"]["height"]), []

    def browser():
        if not holder:
            holder.append(Browser(exe, work, size, setup.page_text()))
        return holder[0]
    try:
        meas = Measurer(setup, work, browser, version)
        cx = P.Ctx(size[0], size[1], setup.fps, setup.frames, setup.tokens, meas)
        for it in setup.items():
            if it.type == "diagram":
                P.LAYOUT["diagram"](it, cx)
        meas.save()
    except G.GraphicsError as e:
        raise CliError(str(e), 1)
    finally:
        for b in holder:
            b.close()


# ---------------------------------------------------------------- plan, keys, layers
class Gfx:
    """the graphics of one episode for one output size, ready to draw: plan, setup, lazily started browser"""

    def __init__(self, cfg, scene, size=None, run_blender=None, anchors=None):
        exe = require_browser(cfg)
        self.cfg, self.scene, self.exe = cfg, scene, exe
        self.size = tuple(size or (scene["render"]["width"], scene["render"]["height"]))
        self.work = cfg["paths"]["build"] / "graphics"
        self.work.mkdir(parents=True, exist_ok=True)
        self.version = browser_version(exe)
        self.setup = Setup(cfg, scene)
        self.anchors = ensure_anchors(cfg, scene, self.setup, run_blender) if anchors is None else anchors
        self._b = None
        self.measurer = Measurer(self.setup, self.work, self.browser, self.version)
        cx = P.Ctx(self.size[0], self.size[1], self.setup.fps, self.setup.frames, self.setup.tokens, self.measurer, dict(self.anchors),
                   {k: v["dims"] for k, v in self.setup.images.items() if v["dims"]})
        try:
            self.plan = P.Plan(self.setup.items(), cx)
        except G.GraphicsError as e:
            raise CliError(str(e), 1)
        self.auto = resolve_auto_plates(self) if any(it.auto_plate for it in self.plan.items) else {}
        self.measurer.save()

    def browser(self):
        if self._b is None:
            self._b = Browser(self.exe, self.work, self.size, self.setup.page_text())
            self._b.eval(f"init({json.dumps(dict(width=self.size[0], height=self.size[1], assets=self.setup.assets()))})")
        return self._b

    def close(self):
        if self._b:
            self._b.close()
            self._b = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- keys
    def code_sha(self):
        h = hashlib.sha256()
        for n in CODE_FILES:
            h.update(n.encode() + (REPO / "stickman_shorts" / n).read_bytes())
        return h.hexdigest()

    def anchor_hash(self, items, a, b):
        keys = sorted({k for it in items for k in G.anchor_specs([it.raw])})
        return hashlib.sha256(json.dumps({k: self.anchors[k][a:b + 1] for k in keys}, separators=(",", ":")).encode()).hexdigest()

    def layer_key(self, seg):
        """sha256 over what decides the pixels of the segment's graphics: the items shown in it (resolved cues), the style tokens, the templates they use, the
        anchor positions over the segment, size and fps, the Chrome version, the code and the font and image files. Nothing of the 3D scene."""
        a, b = seg["start"], seg["end"]
        its = [it for it in self.plan.items if it.at <= b and it.until > a]
        body = dict(range=[a, b], items=[dict(it.raw, _tk=pixel_tokens(it.tk), _params=it.params) for it in its], tokens=pixel_tokens(self.setup.tokens), size=list(self.size), fps=self.setup.fps,
                    templates={it.tpl: G.template_sha(self.setup.templates[it.tpl]) for it in its}, anchors=self.anchor_hash(its, a, b), chrome=self.version,
                    code=self.code_sha(), fonts=[f["sha256"] for f in self.setup.fonts], images={it.id: self.setup.images[it.id]["sha256"] for it in its if it.id in self.setup.images})
        return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def seg_list(self):
        return segments.of(self.scene)

    def layer_files(self, seg):
        base = self.work / f"{seg['id']}_{self.size[0]}x{self.size[1]}"
        return base.with_suffix(".mov"), base.with_suffix(".json")

    # ---- render
    def render_segment(self, seg, key):
        mov, rec = self.layer_files(seg)
        tmp = mov.with_suffix(".tmp.mov")
        fps = self.setup.fps
        cmd = ["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "png", "-i", "-", "-c:v", "qtrle", "-pix_fmt", "argb", "-an", "-f", "mov", str(tmp)]
        err = open(self.work / "ffmpeg.log", "wb")
        enc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err)
        blank = None
        last, last_png, drawn = None, None, 0
        t0 = time.time()
        try:
            for f in range(seg["start"], seg["end"] + 1):
                st = self.plan.state(f)
                if not st["els"] and not st["boards"]:
                    if blank is None:
                        self.browser().draw(dict(boards=[], els=[]))
                        blank = self.browser().screenshot()
                    png, last = blank, None
                else:
                    sig = json.dumps(dict(st, frame=0), sort_keys=True)
                    if sig != last:
                        self.browser().draw(st)
                        last_png, last = self.browser().screenshot(), sig
                        drawn += 1
                    png = last_png
                enc.stdin.write(png)
            enc.stdin.close()
        except BrokenPipeError:
            pass
        except (RuntimeError, OSError) as e:  # the browser crashed or was killed, or its pipe broke: no half-written segment survives
            enc.kill()
            enc.wait()
            err.close()
            tmp.unlink(missing_ok=True)
            self.close()
            raise CliError(f"the browser stopped while drawing the graphics of segment {seg['id']} ({e}) -> run the command again (log: {self.work / 'chrome.log'})", 1)
        finally:
            if enc.stdin and not enc.stdin.closed:
                try:
                    enc.stdin.close()
                except OSError:
                    pass
            if enc.poll() is None:
                rc = enc.wait()
            else:
                rc = enc.returncode
            if not err.closed:
                err.close()
        if rc:
            tmp.unlink(missing_ok=True)
            raise CliError(f"ffmpeg could not encode the graphics layer of segment {seg['id']} -> see {self.work / 'ffmpeg.log'}", 1)
        os.replace(tmp, mov)
        n = seg["end"] - seg["start"] + 1
        rec.write_text(json.dumps(dict(key=key, frames=[seg["start"], seg["end"]], drawn=drawn, seconds=round(time.time() - t0, 3), size=list(self.size)), indent=2) + "\n", encoding="utf-8")
        return drawn

    def build_layer(self, out=print, force=False):
        """render the graphics layer of every segment whose key changed (a segment with nothing shown costs a blank clip); -> (concat list file, {segment id: key}, stats)"""
        keys, stats = {}, dict(rendered=0, skipped=0, frames_drawn=0, visible=0, seconds=0.0)
        for seg in self.seg_list():
            key = self.layer_key(seg)
            keys[seg["id"]] = key
            mov, rec = self.layer_files(seg)
            try:
                have = json.loads(rec.read_text(encoding="utf-8")).get("key")
            except (OSError, ValueError):
                have = None
            if have == key and mov.exists() and not force:
                stats["skipped"] += 1
                out(f"graphics {seg['id']}: up to date, skipped")
                continue
            t0 = time.time()
            drawn = self.render_segment(seg, key)
            vis = sum(1 for f in range(seg["start"], seg["end"] + 1) if self.plan.active(f))
            stats.update(rendered=stats["rendered"] + 1, frames_drawn=stats["frames_drawn"] + drawn, visible=stats["visible"] + vis, seconds=stats["seconds"] + time.time() - t0)
            out(f"graphics {seg['id']}: {vis} of {seg['end'] - seg['start'] + 1} frames show something, {drawn} drawn ({time.time() - t0:.1f} s)")
        self.measurer.save()
        lst = self.work / f"layer_{self.size[0]}x{self.size[1]}.txt"
        lst.write_text("".join(f"file '{self.layer_files(s)[0].name}'\n" for s in self.seg_list()), encoding="utf-8")
        old = {p for p in self.work.glob("*.json") if re.fullmatch(r".+_\d+x\d+\.json", p.name)}
        for p in old - {self.layer_files(s)[1] for s in self.seg_list()}:  # layers of segments that no longer exist at this size
            if p.name.endswith(f"_{self.size[0]}x{self.size[1]}.json"):
                p.unlink(missing_ok=True)
                p.with_suffix(".mov").unlink(missing_ok=True)
        return lst, keys, stats

    def png_frame(self, f, only=None):
        """PNG bytes of the layer at frame f (transparent where nothing is drawn); `only`: draw just this item id"""
        st = self.plan.state(f)
        if only:
            st = dict(st, els=[e for e in st["els"] if e["id"] == only], boards=[b for b in st["boards"] if b["id"] == only])
        self.browser().draw(st)
        return self.browser().screenshot()


# ---------------------------------------------------------------- composing helpers used by mux, animatic and stills
def video_graph(grade_filters, ass, captions_on_top=True):
    """filter_complex text turning input 0 (the 3D picture) and input 1 (the graphics layer) into [vout]: grade, then graphics, then captions on top
    (or graphics on top of the captions when `captions_on_top` is false)"""
    pre = ",".join(grade_filters) or "null"
    if captions_on_top:
        return f"[0:v]{pre}[g0];[g0][1:v]overlay=format=auto[g1];[g1]{ass}[vout]"
    return f"[0:v]{pre},{ass}[g0];[g0][1:v]overlay=format=auto[vout]"


def overlay_png(base_png, layer_png, out_png, ffmpeg):
    ffmpeg(["-i", str(base_png), "-i", str(layer_png), "-filter_complex", "[0:v][1:v]overlay=format=auto", "-frames:v", "1", str(out_png)])


def checker_cell(png, out, width, ffmpeg, W, H):
    """the layer PNG over a grey checkerboard, scaled to `width` px"""
    h = round(width * H / W / 2) * 2
    ffmpeg(["-f", "lavfi", "-i", f"color=c=0xc8c8c8:s={W}x{H},geq=lum='if(eq(mod(floor(X/{max(8, W // 54)})+floor(Y/{max(8, W // 54)}),2),0),205,150)':cb=128:cr=128",
            "-i", str(png), "-filter_complex", f"[0:v][1:v]overlay=format=auto,scale={width}:{h}:flags=lanczos", "-frames:v", "1", str(out)])


def full_frame(it, fps):
    """the first frame where the item is completely built: after the in verb, the steps, the count and the transforms, before the out verb"""
    done = it.at + round(it.vin["dur"] * fps)
    for s in it.steps + it.edits:
        done = max(done, s["at"] + round(s.get("dur", it.tk["dur_step"]) * fps))
    for t in it.trans:
        done = max(done, t["at"] + round(t.get("dur", 0) * fps))
    if it.type == "counter":
        c = it.raw["count"]
        done = max(done, c.get("at", it.at) + round(c.get("dur", 1.2) * fps))
    last = it.until - 1 - round(it.vout["dur"] * fps)
    return max(it.at, min(done + 1, max(last, it.at)))


def contact_sheet(gfx, ffmpeg, dest, phone_dest):
    """each element at its fully revealed frame over a checkerboard: a sheet at 540 px per cell and one at 360 px (phone size)"""
    W, H = gfx.size
    cells, phone = [], []
    d = gfx.work / "sheet"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    for i, it in enumerate(gfx.plan.items):
        f = full_frame(it, gfx.setup.fps)
        png = d / f"e{i:02d}.png"
        png.write_bytes(gfx.png_frame(f, only=it.id))
        for width, lst in ((540, cells), (360, phone)):
            cell = d / f"e{i:02d}_{width}.png"
            checker_cell(png, cell, width, ffmpeg, W, H)
            lst.append(cell)
    for lst, out, w in ((cells, dest, 540), (phone, phone_dest, 360)):
        cols = min(4 if W >= H else 6, len(lst))
        h = round(w * H / W / 2) * 2
        graph = (f"{''.join(f'[{i}:v]' for i in range(len(lst)))}xstack=inputs={len(lst)}:layout=" + "|".join(f"{(i % cols) * w}_{(i // cols) * h}" for i in range(len(lst)))) if len(lst) > 1 else "null"
        ffmpeg([*[x for p in lst for x in ("-i", str(p))], "-filter_complex", graph, "-frames:v", "1", str(out)])
    return dest, phone_dest


# ---------------------------------------------------------------- report (SPEC 13.5): measurements, no verdicts
def text_sizes(it):
    """every text size in px an item lays out (at output resolution)"""
    L, t = it.L, it.type
    if "tb" in L:
        return [p["size"] for p in L["tb"]["parts"]]
    if t in ("bar_chart", "line_chart"):
        return [L["lab_size"]] + ([L["s_val"]] if L["val_h"] else [])
    if t == "diagram":
        return [L["size"]]
    if t == "timeline":
        return [L["size"]]
    return []


def has_text(it):
    return bool(text_sizes(it))


def plate_of(it):
    """(plate colour or None, plate opacity) behind the item's text: the paper colour on a plate, the board colour in board mode, the marker for a highlight"""
    tk = it.tk
    if it.mode == "board":
        return tk["colors"]["board"], 1.0
    if it.type in P.HAS_PLATE and tk["plate"]:
        return P.plate_fill(it), 1.0
    if it.look != "clean" and it.type == "diagram":
        return tk["colors"]["paper"], 1.0  # the text sits on the boxes (cream or a tone fill; every tone is tested for 4.5:1)
    if it.type == "highlight":
        return tk["colors"]["accent"], 1.0 if it.look != "clean" and it.raw.get("text") else it.params.get("strength", 0.45)
    if it.look != "clean" and it.type in ("title", "chapter", "counter", "box", "circle", "bracket"):
        return tk["colors"]["ink"], 1.0  # outlined text: its glyphs are read against their ink outline
    return None, 0.0


def boxes_from_resolved(resolved, f):
    """{cast id: head box [x0, y0, x1, y1] normalised} of the sample nearest to frame f in the shot holding it, from resolved.json"""
    for sh in resolved.get("shots", []):
        if sh["start"] <= f <= sh["end"]:
            s = min(sh["samples"], key=lambda r: abs(r["frame"] - f))
            return {cid: c["head_box"] for cid, c in s["cast"].items() if c.get("head_box")}
    return {}


_LUM = [(v / 255 / 12.92 if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4) for v in range(256)]
SCALE_TO = 360  # the 3D frame is read at this width for the contrast measurement
CONTRAST_BASIS = ("5th-percentile, over the text's own glyph boxes, of the per-pixel WCAG contrast between the text colour and what lies behind it: the plate or board colour "
                  "where the item has one, the marker colour blended over the 3D frame for a highlight, else the 3D frame (before grade, captions and other graphics)")


def text_rects(plan, it, st):
    """[(part name, [x0, y0, x1, y1])]: the box of every line of text the item draws in state `st`, in output pixels (what the glyphs occupy, from the measured widths)"""
    out, tk, cx = [], it.tk, plan.cx
    for name, pt in st["parts"].items():
        c = pt.get("css") or {}
        if pt.get("h") or "fontSize" not in c or float(c.get("opacity", 1)) < 0.5:
            continue
        text = (pt.get("t") or "") + (pt.get("r") or "")
        if not text.strip():
            continue
        size, weight = float(str(c["fontSize"])[:-2]), int(c.get("fontWeight") or tk["weights"]["body"])
        measure = cx.width(tk, weight)
        left, top, bw, bh = float(c["left"]), float(c["top"]), c.get("width"), c.get("height")
        lh = size * P.LH
        lines = text.split("\n")
        y0 = top + ((float(bh) - lh * len(lines)) / 2 if bh is not None else -lh * len(lines) / 2)
        for k, ln in enumerate(lines):
            if not ln.strip():
                continue
            w = measure(ln) * size
            align = c.get("textAlign", "center")
            x0 = left - w / 2 if bw is None else left + ((float(bw) - w) / 2 if align == "center" else 0 if align == "left" else float(bw) - w)
            out.append((name, [st["x"] + x0, st["y"] + y0 + k * lh, st["x"] + x0 + w, st["y"] + y0 + (k + 1) * lh]))
    return out


def sample_texts(st, W):
    """[{part, font_px, line_px, font_px_phone}] of the text parts drawn in state `st` (what is visible and non-empty): the font size in frame pixels and at the phone preview width"""
    out = []
    for name, pt in st["parts"].items():
        c = pt.get("css") or {}
        if pt.get("h") or "fontSize" not in c or float(c.get("opacity", 1)) < 0.5 or not ((pt.get("t") or "") + (pt.get("r") or "")).strip():
            continue
        px = float(str(c["fontSize"])[:-2])
        out.append(dict(part=name, font_px=round(px, 1), line_px=round(px * P.LH, 1), font_px_phone=round(px * G.PHONE_WIDTH / W, 1)))
    return out


def sample_frames_of(it, fps):
    """[(frame, kind, step index or None)]: the start (after the in verb), the middle of the item's life, the end (before the out verb) and just after each step"""
    first = min(it.at + round(it.vin["dur"] * fps), it.until - 1)
    last = max(first, it.until - 1 - round(it.vout["dur"] * fps))
    out = [(first, "start", None), ((it.at + it.until - 1) // 2, "middle", None), (last, "end", None)]
    for j, s in enumerate(sorted(it.raw.get("steps") or [], key=lambda e: e["at"])):
        out.append((min(max(s["at"] + round(s.get("dur", it.tk["dur_step"]) * fps), it.at), last), "step", j))
    return out


def item_box(st):
    """the box an item occupies for overlap measures: its own box, or for vector items (arrow, line, bracket) the box of the strokes"""
    return st["bbox"] if st["type"] in ("arrow", "line", "bracket") or "look" in st else [st["x"], st["y"], st["x"] + st["w"], st["y"] + st["h"]]


def hex_rgb(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def ratio_of(l1, l2):
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


class Backdrop:
    """the 3D frames (before grade, captions and graphics) read small, for the contrast measure. `frame(f)` is None when the frame file does not exist."""

    def __init__(self, cfg, W, H):
        self.dir, self.W, self.H, self.cache = cfg["paths"]["frames"], W, H, {}
        self.w = min(W, SCALE_TO)
        self.h = max(1, round(H * self.w / W))

    def have(self, f):
        return (self.dir / f"f_{f:04d}.png").exists()

    def frame(self, f):
        if f not in self.cache:
            png, d = self.dir / f"f_{f:04d}.png", None
            if png.exists():
                r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(png), "-vf", f"scale={self.w}:{self.h}:flags=area,format=rgb24", "-f", "rawvideo", "-"], capture_output=True)
                d = r.stdout if r.returncode == 0 and len(r.stdout) == self.w * self.h * 3 else None
            self.cache[f] = d
        return self.cache[f]

    def pixels(self, f, box):
        """[(r, g, b)] of the frame inside box (output pixels), or None"""
        d = self.frame(f)
        if d is None:
            return None
        k = self.w / self.W
        x0, y0 = max(0, int(box[0] * k)), max(0, int(box[1] * k))
        x1, y1 = min(self.w, max(x0 + 1, int(box[2] * k + 0.999))), min(self.h, max(y0 + 1, int(box[3] * k + 0.999)))
        return [tuple(d[(y * self.w + x) * 3:(y * self.w + x) * 3 + 3]) for y in range(y0, y1) for x in range(x0, x1)]


def sample_frames(it, fps):
    """the frames an item is measured at: first fully shown, middle of its fully shown span, last fully shown"""
    first = full_frame(it, fps)
    last = max(first, it.until - 1 - round(it.vout["dur"] * fps))
    return sorted({first, (first + last) // 2, last})


def item_contrast(plan, it, back, fps):
    """worst-case contrast of the item's text over its sample frames -> dict(ratio, samples, against, reason, ...). ratio is None (with `reason`) when the 3D frame is needed and is not there"""
    tk = it.tk
    plate, alpha = plate_of(it)
    res = dict(basis=CONTRAST_BASIS, ratio=None, samples=[], against="plate" if plate and alpha >= 1 else "marker over frame" if plate else "frame", ink=tk["colors"]["ink"], reason=None)
    for f in sample_frames(it, fps):
        st = next((e for e in plan.state(f)["els"] if e["id"] == it.id), None)
        if st is None:
            continue
        rects = text_rects(plan, it, st)
        if not rects:
            continue
        worst = None
        for name, box in rects:
            col = P.text_color(it, name)
            if plate and alpha >= 1:
                ratios = [ratio_of(_lum(hex_rgb(col)), _lum(hex_rgb(plate)))]
            else:
                px = back.pixels(f, box)
                if px is None:
                    res["reason"] = f"no 3D frame {back.dir / f'f_{f:04d}.png'}: run stickman render first"
                    return res
                pc = hex_rgb(plate) if plate else None
                li = _lum(hex_rgb(col))
                ratios = sorted(ratio_of(li, _lum([round(v * (1 - alpha) + c * alpha) for v, c in zip(p, pc)] if pc else p)) for p in px)
                ratios = [ratios[int(0.05 * (len(ratios) - 1))]]
            worst = ratios[0] if worst is None else min(worst, ratios[0])
        res["samples"].append(dict(frame=f, ratio=round(worst, 2)))
    if res["samples"]:
        res["ratio"] = min(s["ratio"] for s in res["samples"])
    return res


def _lum(rgb):
    return 0.2126 * _LUM[int(rgb[0])] + 0.7152 * _LUM[int(rgb[1])] + 0.0722 * _LUM[int(rgb[2])]


def resolve_auto_plates(gfx):
    """`plate: "auto"`: lay the item out without a plate, measure its worst-case contrast over the 3D frames, and give it the standard plate when that is below `plate_contrast`.
    Without 3D frames (not rendered yet) it stays plateless. -> {item id: contrast ratio before the decision}"""
    plan, out = gfx.plan, {}
    back = Backdrop(gfx.cfg, *gfx.size)
    for it in plan.items:
        if it.auto_plate and it.type in P.HAS_PLATE:
            r = item_contrast(plan, it, back, gfx.setup.fps)["ratio"]
            out[it.id] = r
            if r is not None and r < it.tk["plate_contrast"]:
                it.tk["plate"] = True
                plan.relayout(it)
    return out


def caption_band(cfg, scene, out_size):
    """-> ([(first frame, last frame, [x0, y0, x1, y1])], estimated): one band per caption event in build/captions.ass (style Cap): bottom-centre text above the style's MarginV,
    its height from the font size and a line count estimated at 0.7 em per capital (the real wrap is libass's)"""
    ass = cfg["paths"]["build"] / "captions.ass"
    if not ass.exists():
        return []
    txt = ass.read_text(encoding="utf-8")
    m = re.search(r"^Style: Cap,(.*)$", txt, re.M)
    if not m:
        return []
    f = m.group(1).split(",")  # Fontname, Fontsize, 4 colours, bold..spacing..angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
    size, outline, ml, mr, mv = int(f[1]), int(f[15]), int(f[18]), int(f[19]), int(f[20])
    pw, ph = (int(re.search(rf"^PlayRes{a}: (\d+)", txt, re.M).group(1)) for a in "XY")
    W, H, fps = pw, ph, scene["render"]["fps"]
    k = out_size[0] / pw  # the bands are laid out at the script's resolution, the report is at the layer's
    out = []
    for ev in re.finditer(r"^Dialogue: \d+,(\d+):(\d+):([\d.]+),(\d+):(\d+):([\d.]+),Cap,[^,]*,\d+,\d+,\d+,[^,]*,(.*)$", txt, re.M):
        a = int(ev.group(1)) * 3600 + int(ev.group(2)) * 60 + float(ev.group(3))
        b = int(ev.group(4)) * 3600 + int(ev.group(5)) * 60 + float(ev.group(6))
        text = re.sub(r"\{[^}]*\}", "", ev.group(7)).replace("\\N", "\n")
        em = (lambda t: len(t) * size * 0.7) if f[0] not in G.EST_BY_FONT else (lambda t: G.est_width(t, G.EST_BY_FONT[f[0]]) * size)  # a font with a recorded width table is measured by it
        n = sum(max(1, -(-int(em(t)) // max(1, W - ml - mr))) for t in text.split("\n"))
        top = H - mv - n * size * 1.2 - outline
        out.append((round(a * fps), round(b * fps) - 1, [v * k for v in (ml, top, W - mr, H - mv + outline)]))
    return out


def overlap_area(a, b):
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def contrast_warnings(rep, floor=3.0):
    """one line per item whose worst-case text contrast is below `floor`"""
    return [f"graphics {r['id']}: worst-case text contrast {r['contrast']['ratio']} is below {floor} (frame {min(r['contrast']['samples'], key=lambda s: s['ratio'])['frame']}); "
            f"text may be unreadable -> " + ("set \"plate\": \"auto\" (or true), or move the item" if r["type"] in P.HAS_PLATE else "set \"style\": {\"shadow\": true} (a halo), recolour it, or move the item") for r in rep["elements"] if r.get("contrast", {}).get("ratio") is not None and r["contrast"]["ratio"] < floor]


def report(gfx, ffmpeg_path=None, resolved=None):
    """measurements per item (no pass or fail): smallest text size (px, share of the frame height); worst-case contrast of the text over its own glyph boxes against what is behind
    it (basis stated in each row), and the ink-on-plate figure separately; whether the text boxes and the strokes stay in the safe area over the item's whole span; overlap with
    character head boxes at the middle frame. Report-wide: `item_overlaps` (pairs shown at the same frame) and per-item `caption_overlap`."""
    W, H = gfx.size
    plan, cfg, fps = gfx.plan, gfx.cfg, gfx.setup.fps
    x0, y0, x1, y1 = plan.cx.safe
    back = Backdrop(cfg, W, H)
    states = {f: {e["id"]: e for e in plan.state(f)["els"]} for f in plan.visible_frames()}
    bands = caption_band(cfg, gfx.scene, gfx.size)
    boxes = {it.id: {f: item_box(states[f][it.id]) for f in range(it.at, min(it.until, plan.cx.frames)) if it.id in states.get(f, {})} for it in plan.items}
    rows = []
    for it in plan.items:
        mid = (it.at + it.until - 1) // 2
        st = states.get(mid, {}).get(it.id)
        t_over = s_over = 0.0
        for f, b in boxes[it.id].items():
            s = states[f][it.id]
            s_over = max(s_over, x0 - b[0], y0 - b[1], b[2] - x1, b[3] - y1)
            for _, tb in text_rects(plan, it, s) if has_text(it) else ():
                t_over = max(t_over, x0 - tb[0], y0 - tb[1], tb[2] - x1, tb[3] - y1)
        row = dict(id=it.id, type=it.type, frames=[it.at, it.until], mid_frame=mid, mode=it.mode, text=has_text(it))
        row["text_inside_safe_area"] = (t_over <= 0.5) if has_text(it) else None
        row["strokes_inside_safe_area"] = s_over <= 0.5
        row["safe_area_overflow_px"] = dict(text=round(max(t_over, 0.0), 1) if has_text(it) else None, strokes=round(max(s_over, 0.0), 1))
        if st:
            row["bbox"] = st["bbox"]
        row["plate"] = dict(setting="auto" if it.auto_plate else it.tk["plate"], drawn=bool(it.tk["plate"] and it.type in P.HAS_PLATE))
        sizes = text_sizes(it)
        if sizes:
            row["min_font_px"] = round(min(sizes), 1)
            row["min_font_share_of_height"] = round(min(sizes) / H, 4)
            plate, alpha = plate_of(it)
            row["contrast_plate"] = round(min(G.contrast(c, plate) for c in [P.text_color(it, "text")] + ([P.text_color(it, "sub")] if it.raw.get("sub") else [])), 2) if plate and alpha >= 1 else None
            row["contrast"] = item_contrast(plan, it, back, fps)
        if resolved and st and it.mode != "board":  # a board hides the picture: no face behind it
            faces = []
            for cid, hb in boxes_from_resolved(resolved, mid).items():
                fb = [hb[0] * W, hb[1] * H, hb[2] * W, hb[3] * H]
                ix = overlap_area(fb, st["bbox"])
                area = (fb[2] - fb[0]) * (fb[3] - fb[1])
                if ix > 0 and area > 0:
                    faces.append(dict(cast=cid, overlap_px2=round(ix), share_of_face=round(ix / area, 3)))
            row["face_overlaps"] = faces
        row["samples"] = []
        for f, kind, j in sample_frames_of(it, fps):
            sst = states.get(f, {}).get(it.id)
            sm = dict(frame=f, kind=kind, shown=sst is not None)
            if j is not None:
                sm["step"] = j
            if sst:
                sm["bbox"] = sst["bbox"]
                if has_text(it):
                    sm["text"] = sample_texts(sst, W)
                    sm["min_font_px"] = min((t["font_px"] for t in sm["text"]), default=None)
                    sm["min_font_px_phone"] = min((t["font_px_phone"] for t in sm["text"]), default=None)
                if it.type == "diagram":
                    sm["visible_boxes"] = [n["id"] for i, n in enumerate(it.raw["nodes"]) if (pt := sst["parts"].get(f"node.{i}")) and not pt.get("h") and float(pt["css"].get("opacity", 1)) >= 0.5]
                    sm["visible_arrows"] = [j2 for j2 in range(len(it.raw.get("edges") or [])) if (pt := sst["parts"].get(f"edge.{j2}")) and not pt.get("h")]
                if resolved and it.mode != "board":
                    sm["face_overlaps"] = []
                    for cid, hb in boxes_from_resolved(resolved, f).items():
                        fb = [hb[0] * W, hb[1] * H, hb[2] * W, hb[3] * H]
                        ix, area = overlap_area(fb, sst["bbox"]), (hb[2] - hb[0]) * W * (hb[3] - hb[1]) * H
                        if ix > 0 and area > 0:
                            sm["face_overlaps"].append(dict(cast=cid, overlap_px2=round(ix), share_of_face=round(ix / area, 3)))
            row["samples"].append(sm)
        if sizes:
            row["min_font_px_phone"] = round(min(sizes) * G.PHONE_WIDTH / W, 1)
        on = [(f, b) for f, b in boxes[it.id].items() if any(a <= f <= z for a, z, _ in bands)]
        shares = []
        for f, b in on:
            band = next(bb for a, z, bb in bands if a <= f <= z)
            area = (b[2] - b[0]) * (b[3] - b[1])
            shares.append((overlap_area(b, band) / area if area > 0 else 0.0, f))
        row["caption_overlap"] = dict(frames_with_caption=len(on), frames_overlapping=sum(1 for v, _ in shares if v > 0), max_share_of_box=round(max(shares)[0], 3) if shares else 0.0,
                                      at_frame=max(shares)[1] if shares else None, source="build/captions.ass" if bands else None)
        rows.append(row)
    pairs = []
    for i, a in enumerate(plan.items):
        for b in plan.items[i + 1:]:
            best = None
            for f in sorted(set(boxes[a.id]) & set(boxes[b.id])):
                if a.mode == "board" or b.mode == "board":
                    continue
                ar = overlap_area(boxes[a.id][f], boxes[b.id][f])
                if ar > 0 and (best is None or ar > best[0]):
                    best = (ar, f)
            if best:
                ba, bb = boxes[a.id][best[1]], boxes[b.id][best[1]]
                small = min((ba[2] - ba[0]) * (ba[3] - ba[1]), (bb[2] - bb[0]) * (bb[3] - bb[1]))
                pairs.append(dict(items=[a.id, b.id], at_frame=best[1], overlap_px2=round(best[0]), share_of_smaller=round(best[0] / small, 3) if small > 0 else None))
    return dict(version=2, width=W, height=H, fps=fps, safe_area=[round(v, 1) for v in plan.cx.safe], contrast_basis=CONTRAST_BASIS,
                contrast_frames="the 3D frames in build/frames (before grade, captions and other graphics); null with a reason when they are not rendered",
                faces_from="resolved.json" if resolved else None, phone_width=G.PHONE_WIDTH,
                samples="per element: `samples` at the start (after the in verb), the middle (the `mid_frame` the other keys describe), the end (before the out verb) and after each step; "
                        "text sizes in frame pixels and at phone_width; for a diagram the boxes and arrows visible", item_overlaps=pairs, elements=rows)


def states_dump(gfx):
    return dict(version=1, width=gfx.size[0], height=gfx.size[1], fps=gfx.setup.fps, frames=gfx.setup.frames, chrome=gfx.version,
                items=[dict(id=it.id, type=it.type, template=it.tpl, at=it.at, until=it.until, mode=it.mode) for it in gfx.plan.items], states=gfx.plan.dump())


def manifest_block(cfg, scene):
    """the `graphics` block of render_manifest.json: Chrome, template hashes, font and image files with sha256 and licence"""
    exe = find_browser((cfg.get("style") or {}).get("graphics", {}).get("browser"))
    setup = Setup(cfg, scene)
    return dict(chrome=dict(version=browser_version(exe) if exe else None), templates={t: dict(version=i["meta"].get("version"), sha256=G.template_sha(i), licence=i["meta"].get("licence"))
                                                                                  for t, i in sorted(setup.templates.items())},
                code_sha256=hashlib.sha256(b"".join((REPO / "stickman_shorts" / n).read_bytes() for n in CODE_FILES)).hexdigest(),
                fonts=[dict(family=f["family"], file=f["file"], sha256=f["sha256"], weight=f["weight"], licence=f["licence"], source=f["source"]) for f in setup.fonts],
                images=[dict(id=k, file=v["file"], sha256=v["sha256"], licence=v["licence"]) for k, v in setup.images.items()],
                flags=[f for f in FLAGS], items=len(setup.resolved))
