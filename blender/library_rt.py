"""Engine-side asset library loader (SPEC 10.1): imports build.py / effect.py files found by stickman_shorts.library
(the same index `stickman library check` uses) and runs them against a ctx made by the engine."""
import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from stickman_shorts import library as index  # noqa: E402  (pure python, shared with the CLI)


class Library:
    def __init__(self, make_ctx, warn):
        """make_ctx(lib, set_id) -> ctx for one build; warn(msg) reports non-fatal problems"""
        self.make_ctx, self.warn = make_ctx, warn
        self.assets, problems = index.scan()
        for p in problems:
            warn("library: " + p)
        self.mods = {}

    def module(self, aid):
        if aid not in self.assets:
            raise KeyError(aid)
        if aid not in self.mods:
            info = self.assets[aid]
            spec = importlib.util.spec_from_file_location("lib_" + aid, info["file"])
            mod = importlib.util.module_from_spec(spec)
            self.guard(aid, spec.loader.exec_module, mod)
            self.mods[aid] = mod
        return self.mods[aid]

    def guard(self, aid, fn, *args):
        """run asset code; any failure names the asset and its file"""
        try:
            return fn(*args)
        except Exception as e:
            raise RuntimeError(f"library asset {aid} ({self.assets[aid]['file']}) failed: {type(e).__name__}: {e}") from e

    def params(self, aid, given):
        params, errs = index.resolve_params(self.assets[aid]["meta"], given)
        for e in errs:
            self.warn("library: " + e)
        return params

    def build(self, ctx, aid, root, given):
        """run a set/prop build into `root`; returns its result with `root` added and marks/cams checked against asset.json"""
        meta = self.assets[aid]["meta"] if aid in self.assets else None
        if meta is None or meta["kind"] == "effect":
            raise KeyError(aid)
        res = self.guard(aid, self.module(aid).build, ctx, root, self.params(aid, given))
        if not isinstance(res, dict):
            raise RuntimeError(f"library asset {aid} ({self.assets[aid]['file']}) failed: build() must return a dict with marks, cams, parts, got {type(res).__name__}")
        out = dict(marks=res.get("marks", {}), cams=res.get("cams", {}), parts=res.get("parts", {}), root=root)
        for key in ("marks", "cams"):
            have, want = set(out[key]), set(meta.get(key, {}))
            if have != want:
                self.warn(f"library: {aid} {key}: missing {sorted(want - have)} extra {sorted(have - want)}")
        return out

    def apply_effect(self, ctx, aid, target, start, end, given):
        self.guard(aid, self.module(aid).apply, ctx, target, start, end, self.params(aid, given))
