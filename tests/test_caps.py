"""Unit A2: `stickman caps` lists everything the validator accepts, and `stickman validate --json` has a stable shape."""
import json
import tempfile
import unittest
from pathlib import Path

from helpers import cli, episode, narrated, write_episode
from stickman_shorts import caps, config, library

CAPS = caps.build()
STR_CONSTS = {n: v for n, v in vars(config).items() if n.isupper() and isinstance(v, tuple) and v and all(isinstance(x, str) for x in v)}


def strings(node, out=None):
    out = set() if out is None else out
    if isinstance(node, str):
        out.add(node)
    elif isinstance(node, dict):
        for k, v in node.items():
            out.add(k)
            strings(v, out)
    elif isinstance(node, (list, tuple)):
        for v in node:
            strings(v, out)
    return out


def ok(raw):
    return config.validate(raw) == []


def ep(**over):
    return episode(**over)


class CapsTests(unittest.TestCase):
    def test_every_enum_table_in_config_appears(self):
        seen = strings(CAPS)
        skip = {"CAST_COLORS"}  # default caption colours: values, not options
        missing = {n: [x for x in v if x not in seen] for n, v in STR_CONSTS.items() if n not in skip}
        self.assertEqual({n: m for n, m in missing.items() if m}, {})

    def test_json_cli_matches_build(self):
        r = cli("caps", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["engine_version"], CAPS["engine_version"])
        self.assertEqual(cli("caps").returncode, 0)

    def test_formats_and_profiles(self):
        self.assertEqual(CAPS["formats"]["vertical"], dict(width=1080, height=1920))
        self.assertEqual(set(CAPS["output"]["fields"]), {"width", "height", "fps", "samples", "dof"})
        self.assertEqual(CAPS["output"]["profiles"], ["final", "draft", "animatic", "still"])
        self.assertEqual(CAPS["schemas"], [1, 2])
        self.assertEqual(CAPS["transitions"], ["cut", "dissolve", "dip", "wipe"])
        for f in CAPS["formats"]:
            self.assertTrue(ok(ep(format=f)))

    def test_validator_accepts_every_listed_value(self):
        for t in CAPS["world"]["times"]:
            self.assertTrue(ok(ep(world=dict(time=t))), t)
        for k in CAPS["world"]["landmark_kinds"]:
            self.assertTrue(ok(ep(world=dict(landmarks=dict(left=dict(kind=k, label="X"))))), k)
        for g in CAPS["gestures"]:
            self.assertTrue(ok(ep(beats=[dict(line=1, gesture=g, who="ann")])), g)
        for k, r in CAPS["face"].items():
            for v in (r["min"], r["max"]):
                self.assertTrue(ok(ep(beats=[dict(line=1, face={k: v}, who="ann")])), (k, v))
            self.assertFalse(ok(ep(beats=[dict(line=1, face={k: r["max"] + 1}, who="ann")])), k)
        for a in CAPS["crowd"]["actions"]:
            self.assertTrue(ok(ep(world=dict(crowd=dict(count=3)), beats=[dict(line=1, crowd=a, toward="ann")]) if a in ("point", "look", "gather")
                               else ep(world=dict(crowd=dict(count=3)), beats=[dict(line=1, crowd=a)])), a)
        for s in CAPS["crowd"]["spreads"]:
            self.assertTrue(ok(ep(world=dict(crowd=dict(count=3, spread=s)))), s)
        for s in CAPS["cards"]["styles"]:
            card = dict(at="line:1", style=s, **(dict(**{"from": 1}, to=2) if s == "counter" else dict(text="HI")))
            for pos in CAPS["cards"]["positions"]:
                self.assertTrue(ok(ep(cards=[dict(card, pos=pos)])), (s, pos))
        for g in CAPS["grades"]:
            self.assertTrue(ok(ep(grade=dict(preset=g))), g)
        for a in CAPS["ambience"]:
            self.assertTrue(ok(ep(audio=dict(ambience=a))), a)
        for c in CAPS["captions"]["styles"]:
            self.assertTrue(ok(ep(captions=dict(style=c))), c)
        for c in CAPS["presets"]["characters"]:
            self.assertTrue(ok(ep(cast=dict(ann=dict(name="A", preset=c), bob=dict(name="B")))), c)
        for k, vals in CAPS["presets"]["looks"]["enums"].items():
            for v in vals:
                self.assertTrue(ok(ep(cast=dict(ann=dict(name="A", look={k: v}), bob=dict(name="B")))), (k, v))
        for k, r in CAPS["presets"]["looks"]["ranges"].items():
            self.assertTrue(ok(ep(cast=dict(ann=dict(name="A", look={k: r["max"]}), bob=dict(name="B")))), k)
        for cue in CAPS["cues"]:
            self.assertTrue(ok(ep(lines=[dict(who="ann", text="Hi.", alignment=[dict(w="Hi", s=0.1 * i, e=0.1 * i + 0.05) for i in range(6)])] * 4, cards=[dict(at=float(cue) if cue[0].isdigit() else cue, style="stamp", text="X")])), cue)
        for p in CAPS["blocking"]["poses"]:
            self.assertTrue(ok(ep(blocking=[dict(at="line:1", pose=dict(ann=p))])), p)

    def test_shot_types_and_which_need_on(self):
        by = {t["type"]: t for t in CAPS["shot_types"]}
        self.assertEqual({t for t, v in by.items() if v["needs_on"]}, {"ots", "cu", "react"})
        for t, v in by.items():
            shot = dict(at=0, type=t)
            if v["needs_on"]:
                self.assertFalse(ok(ep(shots=[shot])), t)  # `on` really is required
                shot["on"] = "ann"
            if v["needs_target"]:
                shot["target"] = "landmark.left"
            if v["needs_set"]:
                shot["set"] = "street"
            self.assertTrue(ok(ep(shots=[shot])), (t, config.validate(ep(shots=[shot]))))

    def test_blocking_kinds_and_focus(self):
        self.assertEqual(set(CAPS["blocking"]["kinds"]), {"place", "walk", "pose", "effect"})
        self.assertTrue(ok(ep(blocking=[dict(at="line:1", place=dict(ann="street.home"))])))
        self.assertTrue(ok(ep(blocking=[dict(at="line:1", walk=dict(ann="street.home"), dur=1)])))
        eff = next(a["id"] for a in CAPS["assets"] if a["kind"] == "effect")
        self.assertTrue(ok(ep(blocking=[dict(at="line:1", effect=eff, on="ann", dur=1)])))
        for f in (*CAPS["focus"]["kinds"], "ann", "set:street", "set:street.establish"):
            self.assertTrue(ok(narrated(lines=[dict(who="narrator", text="Words here.", focus=f)] + narrated()["lines"][1:])), f)

    def test_style_params_cover_style_defaults_and_bounds(self):
        flat = {f"{g}.{k}" for g, d in config.STYLE_DEFAULTS.items() for k in d}
        self.assertEqual(set(CAPS["style"]), flat)
        for path, spec in CAPS["style"].items():
            g, k = path.split(".")
            self.assertEqual(spec["default"], config.STYLE_DEFAULTS[g][k])
            self.assertEqual(config.validate_style({g: {k: spec["default"]}}), [], path)
            for v in spec.get("enum", []) if "broll" not in path else []:
                self.assertEqual(config.validate_style({g: {k: v}}), [], path)
            if "min" in spec:
                self.assertFalse(config.validate_style({g: {k: spec["min"] - 1}}) == [], path)
                self.assertEqual(config.validate_style({g: {k: spec["min"]}}) == [], not spec["min_exclusive"], path)
            if spec.get("max") is not None:
                self.assertEqual(config.validate_style({g: {k: spec["max"]}}), [], path)
                self.assertFalse(config.validate_style({g: {k: spec["max"] + 1}}) == [], path)

    def test_every_library_asset_is_listed_with_params(self):
        index = library.scan()[0]
        self.assertEqual({a["id"] for a in CAPS["assets"]}, set(index))
        for a in CAPS["assets"]:
            meta = index[a["id"]]["meta"]
            self.assertEqual((a["kind"], a["version"], a["label"]), (meta["kind"], meta["version"], meta["label"]))
            self.assertEqual(set(a["params"]), set(meta["params"]))
            self.assertEqual(set(a["marks"]), set(meta.get("marks", {})))
            for name, spec in a["params"].items():
                self.assertIn("default", spec)
                self.assertEqual(spec["type"], meta["params"][name]["type"])
                if spec["type"] == "enum":
                    self.assertEqual(spec["enum"], meta["params"][name]["values"])
        for a in CAPS["assets"]:
            if a["kind"] == "set" and a["id"] != "street":
                self.assertTrue(ok(ep(world=dict(sets=dict(x=dict(use=a["id"]))))), a["id"])
                self.assertIn("establish", a["cams"])


class ValidateCliTests(unittest.TestCase):
    def run_validate(self, raw, *flags):
        with tempfile.TemporaryDirectory() as td:
            root = write_episode(Path(td) / "ep", raw)
            return cli("validate", root, *flags)

    def test_json_ok_shape(self):
        r = self.run_validate(episode(), "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), dict(ok=True, errors=[], warnings=[]))

    def test_json_errors_shape_and_exit_2(self):
        r = self.run_validate(episode(format="triangle", lines=[dict(who="zed", text="Hi.")]), "--json")
        self.assertEqual(r.returncode, 2)
        d = json.loads(r.stdout)
        self.assertFalse(d["ok"])
        self.assertEqual(set(d), {"ok", "errors", "warnings"})
        self.assertGreaterEqual(len(d["errors"]), 2)
        for e in d["errors"]:
            self.assertEqual(set(e), {"path", "message", "fix"})
            self.assertTrue(all(isinstance(e[k], str) and e[k] for k in e))
        self.assertIn("format", [e["path"] for e in d["errors"]])
        self.assertIn("lines[0].who", [e["path"] for e in d["errors"]])

    def test_json_warnings_and_text_mode(self):
        raw = episode(engine=dict(schema=2, requires="4.0.0"), shots=[dict(at=0, type="wide")])
        d = json.loads(self.run_validate(raw, "--json").stdout)
        self.assertTrue(d["ok"])
        self.assertTrue(d["warnings"] and set(d["warnings"][0]) == {"path", "message", "fix"})
        r = self.run_validate(episode(format="triangle"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("error: format:", r.stdout)

    def test_bad_json_file_is_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "episode.json").write_text("{nope")
            r = cli("validate", td, "--json")
            self.assertEqual(r.returncode, 2)
            self.assertFalse(json.loads(r.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
