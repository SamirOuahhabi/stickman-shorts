import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import FIXTURES, REPO, episode, synth_timeline
from stickman_shorts import config, library, walk

ENGINE = REPO / "blender" / "engine.py"
SLIDE = Path(__file__).resolve().parent / "walk_slide.py"
OK = shutil.which("blender")


def void_scene(td, design, dur, dist=3.0):
    """one character walks `dist` m along the void stage's marks p1..p6 (1 m apart); dur None: the engine picks the time"""
    base = json.loads((FIXTURES / "scene_min.json").read_text())
    x0, fps, pre = -2.5, 24, 12
    mark = lambda x: "p%d" % round(x + 3.5)
    walk_ = dict(frame=pre, walk={"a": ["v", mark(x0 + dist)]}, **({"end": pre + round(dur * fps)} if dur else {}))
    n = pre + round((dur or dist / walk.natural(design)) * fps) + 30
    sc = dict(version=1, seed=3, render=dict(width=160, height=90, fps=fps, frames=n, samples=1, dof=False, frames_dir=str(td / "f"), stills_dir=str(td / "s"), blend=str(td / "b.blend")),
              world=base["world"], cast=[dict(id="a", name="A", x=x0, facing_deg=0.0, look=base["cast"][0]["look"])], env={}, lines=[], gestures=[], faces=[], props=[],
              style=dict(character=dict(design=design)),
              sets=[dict(id="street", use="street", origin=[0, 0, 0], params=dict(layout=base["world"]["layout"], landmarks=base["world"]["landmarks"])),
                    dict(id="v", use="void", origin=[1000, 0, 0], params=dict(color="#6f86b8", floor_color="#c9d3e6", floor_lines="none", size=16.0))],
              blocking=[dict(frame=0, place={"a": ["v", mark(x0)]}), walk_],
              shots=[dict(id="S0", type="set", set="v", cam="wide", start=0, end=n - 1, on=None, listener=None, target=None, lens=None, fstop=None, push=None, cast=[])])
    p = td / "scene.json"
    p.write_text(json.dumps(sc))
    return p


class Gait(unittest.TestCase):
    def test_limits_order_and_steps(self):
        for d in config.CHARACTER_DESIGNS:
            self.assertLess(walk.natural(d), walk.limit(d))
            for v in (0.3, walk.natural(d), walk.limit(d), 5.0):
                n, step = walk.gait(d, 1.0, 3.0, v)
                self.assertAlmostEqual(n * step, 3.0)
                self.assertGreaterEqual(n, 1)
                self.assertLessEqual(step, walk.STEP * walk.STRIDE_MAX * walk.leg(d) * 1.4)  # n is rounded: a step may overshoot the cap a little
        self.assertGreater(walk.limit("classic"), walk.limit("bean"))  # longer legs
        self.assertAlmostEqual(walk.limit("bean", 1.1), 1.1 * walk.limit("bean"))

    def test_leg_table_matches_engine(self):
        src = ENGINE.read_text()
        thigh, shin = (float(x) for x in re.search(r"^HEAD_R, TORSO, UARM, FARM, THIGH, SHIN = .*?, (\d\.\d+), (\d\.\d+)$", src, re.M).groups())
        self.assertAlmostEqual(walk.LEG["classic"], thigh + shin)
        bt, bs = (float(x) for x in re.search(r"thigh=(\d\.\d+), shin=(\d\.\d+)", src).groups())
        self.assertAlmostEqual(walk.LEG["bean"], bt + bs)

    def test_message_style(self):
        m = walk.slow_msg("blocking[2].walk.ann", 3.0, 1.5, "bean", 1.0)
        self.assertTrue(m.startswith("blocking[2].walk.ann: walks 3.0 m in 1.5s = 2.0 m/s"))
        self.assertIn(" -> raise dur to 1.9s or more", m)


class Optional(unittest.TestCase):
    def errs(self, blk):
        raw = episode(world=dict(sets=dict(v=dict(use="void"))), blocking=blk)
        return config.validate(raw)

    def test_walk_dur_optional_effect_dur_required(self):
        self.assertEqual(self.errs([dict(at=0, place=dict(ann="v.p1")), dict(at="line:2", walk=dict(ann="v.p4"))]), [])
        self.assertEqual(self.errs([dict(at=0, place=dict(ann="v.p1")), dict(at="line:2", walk=dict(ann="v.p4"), dur=0)])[0].split(": ")[0], "blocking[1].dur")
        e = self.errs([dict(at=0, place=dict(ann="v.p1")), dict(at="line:2", effect="teleport_out", on="ann")])
        self.assertTrue(any("blocking[1].dur" in x and "effect" in x for x in e), e)

    def test_track_entry_without_end(self):
        raw = episode(world=dict(sets=dict(v=dict(use="void"))))
        lines, _ = synth_timeline([1.0, 1.0], ["ann", "bob"])
        tr, errs = config.blocking_track([dict(at=0, place=dict(ann="v.p1")), dict(at=1.0, walk=dict(ann="v.p4"))], ["ann", "bob"], {"street": "street", "v": "void"},
                                         library.scan()[0], [dict(l, start=l["start"]) for l in lines], 24)
        self.assertEqual(errs, [])
        w = [e for e in tr.entries if "walk" in e][0]
        self.assertNotIn("end", w)
        self.assertEqual(w["i"], 1)


@unittest.skipUnless(OK, "blender not on PATH")
class Slide(unittest.TestCase):
    def slide(self, design, dur):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            sc = void_scene(td, design, dur)
            r = subprocess.run(["blender", "-b", "--factory-startup", "-P", str(SLIDE), "--", str(sc), str(td / "out.json")], capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
            return json.loads((td / "out.json").read_text())["a"], r.stdout

    def test_planted_foot_stays_put(self):
        for design, dur in (("bean", 3.2), ("bean", 1.9), ("classic", 2.0), ("bean", None)):
            worst, _ = self.slide(design, dur)
            self.assertLess(worst, 2.0, f"{design} dur={dur}: planted foot moved {worst} cm in a frame")

    def test_fast_walk_warns(self):
        _, out = self.slide("bean", 1.0)
        self.assertRegex(out, r"WARN: blocking\.walk\.a: walks 3\.0 m in 1\.0s = 3\.0 m/s, faster than the bean legs manage .* -> raise dur to 1\.9s or more")


if __name__ == "__main__":
    unittest.main()
