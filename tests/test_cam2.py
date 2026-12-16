"""Cameras in library sets, both aspects (SPEC 10.2, 11.9), at the resolve level (Blender, no render): the face side of cu / react / ots / two, the whole head in
a set close-up, set cams that keep the cast in frame, the vertical `two`; the library sweep (a figure on every mark, every set, both aspects); the set of a
shot with nobody to take it from; `thumb` before a render; `library list --kind preset`."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from helpers import cli, episode, make_clip, synth_timeline, write_episode, REPO
from stickman_shorts import config, library, plan, shots as shotmod

OK = bool(shutil.which("blender") and shutil.which("ffmpeg"))
INDEX, _ = library.scan([REPO / "library"])
# what the tests hold the cameras to (docs/CONFIG.md, "Set cameras and aspects")
YAW_CU = 45.0  # a cu / react: the face turned no further than this from the lens
YAW_TWO = 75.0  # a vertical two: neither face
FLOOR = dict(vertical=0.18, horizontal=0.09)  # the measured height of a figure on any mark of a set's establish / wide cam, as a share of the frame (the cam tightens to 0.20 / 0.10 on the box of figure and seat)
TWO_FLOOR = 0.30


def resolve(name, fmt, sets, blocking, shots, nlines, design=None, work=None):
    """write an episode (cast ann, bob; one set `s`), resolve it, -> {shot id: resolved shot}"""
    raw = dict(title="T", format=fmt, seed=3, cast=dict(ann=dict(name="Ann", preset="teal-hoodie"), bob=dict(name="Bob", preset="olive-bomber-cap")),
               world=dict(sets=sets), lines=[dict(who="ann" if i % 2 == 0 else "bob", text=f"Line number {i} is here.") for i in range(nlines)], blocking=blocking, shots=shots)
    if design:
        raw["style"] = dict(character=dict(design=design))
    root = Path(work) / name
    (root / "audio").mkdir(parents=True)
    (root / "episode.json").write_text(json.dumps(raw))
    for i in range(1, nlines + 1):
        make_clip(root / "audio" / f"{i:02d}.wav", tone=0.8, lead=0.2, tail=0.2)
    r = cli("resolve", root)
    assert r.returncode == 0, r.stdout + r.stderr
    return {s["id"]: s for s in json.loads((root / "build" / "resolved.json").read_text())["shots"]}


def mid(s, cid):
    return s["samples"][len(s["samples"]) // 2]["cast"][cid]


@unittest.skipUnless(OK, "blender/ffmpeg not on PATH")
class FaceSide(unittest.TestCase):
    """cu / react in a room: the face within YAW_CU of the lens, the whole head (crown included) in the frame, standing and seated, both designs, both aspects"""

    def test_cu_react_face_and_head(self):
        with tempfile.TemporaryDirectory() as td:
            for fmt in ("horizontal", "vertical"):
                for design in (None, "bean"):
                    for pose, place in (("stand", dict(ann="center", bob="right")), ("sit", dict(ann="sofa_1", bob="sofa_3"))):
                        what = f"{fmt} {design or 'classic'} {pose}"
                        res = resolve(f"f{len(list(Path(td).iterdir()))}", fmt, dict(s=dict(use="room", params=dict(dressing="home"))),
                                      [dict(at="line:1", place={k: "s." + v for k, v in place.items()}, pose=dict(ann=pose, bob=pose))], [dict(at="line:1", type="cu", on="ann"),
                                      dict(at="line:2", type="react", on="ann")], 2, design, td)
                        for s in (s for s in res.values() if s["type"] in ("cu", "react")):
                            c = mid(s, "ann")
                            self.assertLessEqual(abs(c["facing_yaw_deg"]), YAW_CU, f"{what} {s['type']}: face turned {c['facing_yaw_deg']} from the lens")
                            self.assertGreaterEqual(c["head_box"][1], 0.0, f"{what} {s['type']}: head box {c['head_box']} leaves the frame at the top")
                            self.assertGreaterEqual(c["body_box"][1], 0.0, f"{what} {s['type']}: the crown (hat or hair) {c['body_box']} leaves the frame at the top")
                            self.assertGreaterEqual(c["head_box"][0], 0.0)
                            self.assertLessEqual(c["head_box"][2], 1.0)

    def test_street_close_up_is_as_it_was(self):
        """a street shot keeps its framing: no face / head fit info on it"""
        with tempfile.TemporaryDirectory() as td:
            raw = episode(format="horizontal", shots=[dict(at="line:1", type="cu", on="ann")])
            root = write_episode(Path(td) / "e", raw)
            (root / "audio").mkdir()
            for i in (1, 2):
                make_clip(root / "audio" / f"{i:02d}.wav", tone=0.8, lead=0.2, tail=0.2)
            self.assertEqual(cli("resolve", root).returncode, 0)
            sh = next(s for s in json.loads((root / "build" / "resolved.json").read_text())["shots"] if s["type"] == "cu")
            self.assertIsNone(sh["framing"])


@unittest.skipUnless(OK, "blender/ffmpeg not on PATH")
class VerticalTwo(unittest.TestCase):
    def test_two_stacks_in_depth_and_says_when_it_cannot(self):
        with tempfile.TemporaryDirectory() as td:
            sets = dict(s=dict(use="room", params=dict(dressing="home", door="left")))
            near = resolve("near", "vertical", sets, [dict(at="line:1", place=dict(ann="s.center", bob="s.door"), pose=dict(ann="stand", bob="stand"))],
                           [dict(at="line:1", type="two")], 2, work=td)
            s = next(s for s in near.values() if s["type"] == "two")
            d = s["framing"]["depth"]
            self.assertTrue(d["acted"] and d["floor_met"], d)
            self.assertGreaterEqual(s["composition"]["subject_height_share"], TWO_FLOOR)
            self.assertLessEqual(d["worst_face_deg"], YAW_TWO)
            self.assertTrue(all(abs(c["facing_yaw_deg"]) <= YAW_TWO + 1 for c in s["samples"][1]["cast"].values()))
            far = resolve("far", "vertical", sets, [dict(at="line:1", place=dict(ann="s.left", bob="s.right"), pose=dict(ann="stand", bob="stand"))],
                          [dict(at="line:1", type="two")], 2, work=td)
            s = next(s for s in far.values() if s["type"] == "two")
            d = s["framing"]["depth"]  # a 6 m room: the walls leave no angle; the shot says so instead of staying silent
            self.assertFalse(d["acted"])
            self.assertIn("no angle", d["relaxed"])
            self.assertTrue(any("two: the room leaves no angle" in w or "two: no camera" in w for w in json.loads((Path(td) / "far" / "build" / "resolved.json").read_text())["warnings"]))

    def test_horizontal_two_is_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            sets = dict(s=dict(use="room", params=dict(dressing="home")))
            res = resolve("h", "horizontal", sets, [dict(at="line:1", place=dict(ann="s.center", bob="s.right"), pose=dict(ann="stand", bob="stand"))], [dict(at="line:1", type="two")], 2, work=td)
            s = next(s for s in res.values() if s["type"] == "two")
            self.assertIsNone(s["framing"])


def room_params(**p):
    """the room params with the most openings its dressing allows (a door and a window, so their marks and cams exist)"""
    for door, window in (("left", "back"), ("right", "back"), ("right", "left"), ("back", "left"), ("none", "none")):
        got = dict(p, door=door, window=window)
        if not library.resolve_params(INDEX["room"]["meta"], got)[1]:
            return got
    return p


def sweep_configs():
    """(label, set id, params): every set of the library, the room in every dressing and in its smallest and largest size"""
    out = [(sid, sid, {}) for sid in ("airport_gate", "plane_cabin", "teleporter_hall", "void")]
    out += [(f"room {d}", "room", room_params(dressing=d, width=8, depth=7)) for d in INDEX["room"]["meta"]["params"]["dressing"]["values"]]
    out += [("room small", "room", room_params(dressing="home", width=5, depth=4.5, height=2.5)), ("room large", "room", room_params(dressing="shop", width=10, depth=9, height=4))]
    return out


@unittest.skipUnless(OK, "blender/ffmpeg not on PATH")
class LibrarySweep(unittest.TestCase):
    def test_every_mark_on_every_establishing_cam_in_both_aspects(self):
        """a figure on each mark, seen from the set's establish and wide cams: whole figure in frame, at least FLOOR of the frame high"""
        bad, n = [], 0
        with tempfile.TemporaryDirectory() as td:
            for label, sid, params in sweep_configs():
                marks = library.listed(INDEX[sid], "marks", params)
                cams = [c for c in ("establish", "wide") if c in library.listed(INDEX[sid], "cams", params)]
                names = list(marks)
                for fmt in ("horizontal", "vertical"):
                    blocking = [dict(at=f"line:{i + 1}", place=dict(ann=f"s.{m}"), pose=dict(ann="sit" if "seated" in marks[m] else "stand")) for i, m in enumerate(names)]
                    # one episode per cam: the cue of a shot is its mark's line
                    for c in cams:
                        res = resolve(f"{label.replace(' ', '_')}_{fmt}_{c}", fmt, dict(s=dict(use=sid, params=params)), blocking,
                                      [dict(at=f"line:{i + 1}", type="set", set="s", cam=c) for i in range(len(names))], len(names), work=td)
                        sets = [s for s in res.values() if s["set"] == "s" and s["type"] == "set"]
                        self.assertEqual(len(sets), len(names), (label, fmt, c))
                        for m, s in zip(names, sets):
                            r = mid(s, "ann")
                            bb = r["body_box"]
                            n += 1
                            if not (r["visible"] and r["on_screen"] >= 0.99 and bb and bb[3] - bb[1] >= FLOOR[fmt]):
                                bad.append(f"{label} {fmt} {c} {m}: on_screen {r['on_screen']}, height {bb and round(bb[3] - bb[1], 3)}, box {bb}, fit {(s['framing'] or {}).get('fit')}")
        self.assertGreater(n, 150)
        self.assertEqual(bad, [], "\n".join(bad))

    def test_cast_out_of_frame_is_brought_in_and_in_frame_is_left_alone(self):
        with tempfile.TemporaryDirectory() as td:
            sets = dict(s=dict(use="room", params=dict(dressing="home")))
            blocking = [dict(at="line:1", place=dict(ann="s.left", bob="s.right"), pose=dict(ann="stand", bob="stand"))]
            for fmt in ("horizontal", "vertical"):
                res = resolve(fmt, fmt, sets, blocking, [dict(at="line:1", type="set", set="s", cam="wide")], 2, work=td)
                s = next(s for s in res.values() if s["type"] == "set" and s["set"] == "s")
                for cid in ("ann", "bob"):
                    self.assertGreaterEqual(mid(s, cid)["on_screen"], 0.99, (fmt, cid))
                self.assertTrue(s["framing"]["fit"]["acted"], fmt)
            empty = resolve("empty", "vertical", sets, [], [dict(at="line:1", type="set", set="s", cam="wide")], 2, work=td)
            self.assertIsNone(next(s for s in empty.values() if s["set"] == "s")["framing"])  # nobody there: the cam as built


class SetOfAShot(unittest.TestCase):
    """a shot that names no set and has nobody to take one from takes the set of the shot before (SPEC 10.2)"""
    SETS = dict(lounge=dict(use="room", params=dict(dressing="home")))
    LINES = [dict(who="ann", text="One one one."), dict(who="bob", text="Two two two."), dict(who="ann", text="Three three."), dict(who="bob", text="Four four.")]

    def scene(self, raw, warns=None):
        with tempfile.TemporaryDirectory() as d:
            cfg = config.resolve(write_episode(d, raw))
        lines, frames = synth_timeline([3, 3, 3, 3], [ln["who"] for ln in cfg["lines"]])
        return plan.build_scene(cfg, dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env={c["id"]: [0.0] * frames for c in cfg["cast"]}), warns=warns)

    def raw(self, blocking, shots):
        return episode(world=dict(sets=self.SETS), lines=self.LINES, blocking=blocking, shots=shots)

    def test_previous_shot(self):
        sc = self.scene(self.raw([dict(at="line:1", place=dict(ann="lounge.sofa_1", bob="lounge.sofa_3"), pose=dict(ann="sit", bob="sit")), dict(at="line:3", place=dict(ann=None, bob=None))],
                                 [dict(at="line:1", type="two"), dict(at="line:3", type="wide"), dict(at="line:4", type="wide")]))
        wides = [s for s in sc["shots"] if s["type"] == "wide" and s["start"] > 0]
        self.assertTrue(wides and all(s["set"] == "lounge" and s["set_how"] == "previous shot" for s in wides), [(s["id"], s["set"], s.get("set_how")) for s in sc["shots"]])
        self.assertEqual([s for s in sc["shots"] if s["type"] == "two"][0]["set"], "lounge")
        self.assertNotIn("set_how", [s for s in sc["shots"] if s["type"] == "two"][0])

    def test_first_shot_takes_the_speakers_set(self):
        """the first shot: the set of the speaker of its line, else of the first character that stands in a set"""
        tr = SimpleNamespace(ids=["ann", "bob"], set_at=lambda c, f: dict(ann="street", bob="lounge")[c])
        lines = [dict(who="ann", start=0, end=50)]
        self.assertEqual(shotmod._fallback_set([dict(set=None)], 0, tr, lines, 5, dict(id="S00", type="wide"), []), ("lounge", "first placed character"))
        tr.set_at = lambda c, f: "lounge"
        self.assertEqual(shotmod._fallback_set([dict(set=None)], 0, tr, lines, 5, dict(id="S00", type="wide"), []), ("lounge", "speaker"))

    def test_nothing_to_go_on_falls_back_to_the_street_with_a_warning(self):
        warns = []
        sc = self.scene(self.raw([dict(at=0, place=dict(ann=None, bob=None))], [dict(at=0.2, type="wide")]), warns)
        self.assertEqual((sc["shots"][0]["set"], sc["shots"][0]["set_how"]), ("street", "street (nothing to take a set from)"))
        self.assertTrue(any("falls back to the street" in w for w in warns), warns)

    def test_a_named_set_and_a_visible_subject_are_as_before(self):
        sc = self.scene(self.raw([dict(at="line:1", place=dict(ann="lounge.sofa_1"), pose=dict(ann="sit"))], [dict(at="line:1", type="cu", on="ann"), dict(at="line:2", type="set", set="lounge")]))
        self.assertTrue(all("set_how" not in s for s in sc["shots"]))


@unittest.skipUnless(OK, "blender/ffmpeg not on PATH")
class ThumbBeforeRender(unittest.TestCase):
    def test_thumb_renders_its_frame(self):
        with tempfile.TemporaryDirectory() as td:
            root = write_episode(Path(td) / "e", episode())
            (root / "audio").mkdir()
            for i in (1, 2):
                make_clip(root / "audio" / f"{i:02d}.wav", tone=1.0, lead=0.2, tail=0.2)
            r = cli("thumb", root, "--at", "line:2")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue((root / "out").glob("*_thumb.png").__next__().stat().st_size > 10_000)
            self.assertFalse((root / "build" / "frames").exists())  # the frames folder is the render's: nothing was put in it


class LibraryKinds(unittest.TestCase):
    def test_list_and_show_presets(self):
        r = cli("library", "list", "--kind", "preset")
        self.assertEqual(r.returncode, 0, r.stderr)
        ids = {ln.split()[0] for ln in r.stdout.splitlines() if ln.strip()}
        self.assertTrue({"teal-hoodie", "olive-bomber-cap"} <= ids)
        r = cli("library", "show", "teal-hoodie")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('"top_color"', r.stdout)
        self.assertIn('"kind": "preset"', r.stdout)

    def test_every_caps_kind_is_accepted_and_a_bad_one_names_the_valid_ones(self):
        for kind in ("set", "prop", "effect", "graphic", "preset"):
            self.assertEqual(cli("library", "list", "--kind", kind).returncode, 0, kind)
        r = cli("library", "list", "--kind", "nope")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("preset", r.stderr)
        self.assertIn("graphic", r.stderr)


if __name__ == "__main__":
    unittest.main()
