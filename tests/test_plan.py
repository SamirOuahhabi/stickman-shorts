import tempfile
import unittest

from helpers import episode, synth_timeline
from stickman_shorts import config, plan

LOOK = set(config.DEFAULT_LOOK)


def make(raw, durs=(3, 4, 3, 5), draft=False):
    with tempfile.TemporaryDirectory() as td:
        cfg = config.resolve(td, raw)
    who = [ln["who"] for ln in raw["lines"]]
    lines, frames = synth_timeline(list(durs)[:len(who)], who)
    env = {c: [0.0] * frames for c in raw["cast"]}
    tl = dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env=env)
    return plan.build_scene(cfg, tl, draft), cfg, tl


def raw4(**over):
    r = episode(**over)
    r["lines"] = [dict(who=w, text="Some words here.") for w in ("ann", "bob", "ann", "bob")]
    return r


class PlanTests(unittest.TestCase):
    def test_shape(self):
        sc, cfg, tl = make(raw4(beats=[dict(line=2, target="landmark.right", scale=[0.5, 1.9]),
                                       dict(line=3, who="ann", gesture="shrug"), dict(line=3, who="bob", face=dict(brow=0.5))]))
        self.assertEqual(set(sc), {"version", "seed", "render", "world", "cast", "env", "lines", "gestures", "faces", "props", "shots"})
        self.assertEqual(sc["version"], 1)
        self.assertTrue({"width", "height", "fps", "frames", "samples", "dof", "frames_dir", "stills_dir", "blend"} <= set(sc["render"]))
        self.assertTrue({"preset", "time", "palette", "landmarks", "layout"} <= set(sc["world"]))
        self.assertTrue({"houses", "trees", "lamps", "landmarks"} <= set(sc["world"]["layout"]))
        for c in sc["cast"]:
            self.assertEqual(set(c["look"]), LOOK)
            self.assertTrue({"id", "name", "x", "facing_deg", "look"} <= set(c))
        for c, e in sc["env"].items():
            self.assertEqual(len(e), tl["frames"])
        self.assertEqual(sc["gestures"][0], dict(who="ann", gesture="shrug", start=sc["gestures"][0]["start"], end=sc["gestures"][0]["end"], ramp=12))
        self.assertEqual(sc["faces"][0]["brow"], 0.5)
        self.assertEqual((sc["faces"][0]["eyes"], sc["faces"][0]["smile"], sc["faces"][0]["ramp"]), (1.0, 0.0, 8))
        for k in ("id", "type", "start", "end", "on", "listener", "target", "lens", "fstop", "push"):
            self.assertIn(k, sc["shots"][0])

    def test_layout_landmarks_are_local_dims(self):
        sc, *_ = make(raw4(world=dict(landmarks=dict(left=dict(kind="tower", label="T")))))
        lm = sc["world"]["layout"]["landmarks"]
        self.assertEqual((lm["left"]["w"], lm["left"]["d"], lm["left"]["h"]), plan.LANDMARK_BOX["tower"])
        self.assertEqual((lm["right"]["x"], lm["left"]["x"]), (17, -17))

    def test_layout_deterministic_by_seed(self):
        a, *_ = make(raw4(seed=5))
        b, *_ = make(raw4(seed=5))
        c, *_ = make(raw4(seed=6))
        self.assertEqual(a["world"]["layout"], b["world"]["layout"])
        self.assertNotEqual(a["world"]["layout"], c["world"]["layout"])

    def test_facing_and_positions(self):
        sc, *_ = make(raw4())
        a, b = sc["cast"]
        self.assertEqual((a["x"], b["x"]), (-0.6, 0.6))
        self.assertEqual(a["facing_deg"], 60.0)  # left character faces +X (90) minus turn 30
        self.assertEqual(b["facing_deg"], -60.0)

    def test_three_cast(self):
        r = raw4(cast=dict(a=dict(), b=dict(), c=dict()))
        r["lines"] = [dict(who=w, text="Words here.") for w in "abca"]
        sc, *_ = make(r)
        self.assertEqual([c["x"] for c in sc["cast"]], [-1.2, 0.0, 1.2])
        self.assertEqual([c["facing_deg"] for c in sc["cast"]], [60.0, 0.0, -60.0])

    def test_overrides(self):
        r = raw4()
        r["cast"]["ann"].update(x=-2, turn=10)
        sc, *_ = make(r)
        self.assertEqual((sc["cast"][0]["x"], sc["cast"][0]["facing_deg"]), (-2, 80.0))

    def test_props_keys_sorted_and_semantics(self):
        beats = [dict(line=2, span=[0.35, 0.72], target="landmark.right", scale=[0.55, 1.9]),
                 dict(line=3, span=[0.1, 0.9], target="landmark.right", scale=[1.9, 0.75]),
                 dict(line=1, target="landmark.left", scale=[1, 2])]
        sc, _, tl = make(raw4(beats=beats))
        right = next(p for p in sc["props"] if p["target"] == "landmark.right")["keys"]
        self.assertEqual(right[0], [0, 0.55])  # holds first beat's start value from frame 0
        self.assertEqual(right[-1][1], 0.75)
        self.assertEqual([k[0] for k in right], sorted(k[0] for k in right))
        for p in sc["props"]:
            self.assertEqual([k[0] for k in p["keys"]], sorted(k[0] for k in p["keys"]))
        self.assertEqual(sorted(p["target"] for p in sc["props"]), ["landmark.left", "landmark.right"])

    def test_shots_contiguous(self):
        sc, _, tl = make(raw4())
        s = sc["shots"]
        self.assertEqual((s[0]["start"], s[-1]["end"]), (0, tl["frames"] - 1))
        self.assertTrue(all(b["start"] == a["end"] + 1 for a, b in zip(s, s[1:])))

    def test_draft_quality(self):
        sc, *_ = make(raw4(render=dict(samples=64)), draft=True)
        r = sc["render"]
        self.assertEqual((r["width"], r["height"], r["samples"], r["dof"], r["quality"]), (540, 960, 8, False, "draft"))
        fin, *_ = make(raw4(render=dict(samples=64)))
        self.assertEqual((fin["render"]["width"], fin["render"]["samples"], fin["render"]["dof"]), (1080, 64, True))

    def test_draft_odd_sizes_even(self):
        sc, *_ = make(raw4(format="square"), draft=True)
        self.assertEqual((sc["render"]["width"], sc["render"]["height"]), (540, 540))

    def test_explicit_shots(self):
        r = raw4(shots=[dict(at="line:2", type="cu", on="bob"), dict(at=5, type="two")])
        sc, *_ = make(r)
        self.assertEqual(sc["shots"][0]["type"], "wide")
        self.assertEqual(sc["shots"][0]["end"] + 1, sc["shots"][1]["start"])

    def test_audit_camera_inside_landmark(self):
        r = raw4(cast=dict(ann=dict(x=15), bob=dict(x=17.5)))
        r["cast"]["ann"]["preset"] = r["cast"]["bob"]["preset"] = "teal-hoodie"
        sc, cfg, tl = make(r)
        self.assertTrue(any("inside" in w for w in plan.audit(sc, cfg, tl)))

    def test_short_line_warning(self):
        sc, cfg, tl = make(raw4(), durs=(0.5, 3, 3, 3))
        self.assertTrue(any("line 1 is only" in w for w in plan.audit(sc, cfg, tl)))

    def test_run_writes_files(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = config.resolve(td, raw4())
            who = [l["who"] for l in cfg["lines"]]
            lines, frames = synth_timeline([3, 3, 3, 3], who)
            tl = dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env={c: [0.0] * frames for c in ("ann", "bob")})
            sc, warns = plan.run(cfg, tl)
            self.assertTrue(cfg["paths"]["scene"].exists() and cfg["paths"]["ass"].exists())
            self.assertIn("S00_wide", plan.shot_table(sc))


if __name__ == "__main__":
    unittest.main()
