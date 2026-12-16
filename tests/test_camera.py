"""Camera moves, handheld, transitions, framing by intent and the composition rules (SPEC 11.9), without Blender: validation, planning, cache keys,
the transition filter graphs (run through ffmpeg on a tiny generated frame sequence) and `stickman caps`."""
import copy
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import build_v2, episode, ff, make_frames, write_episode
from stickman_shorts import camera, caps, config, segments, transitions

SHOTS = [dict(at=0, type="wide"), dict(at="line:2", type="cu", on="ann"), dict(at="line:3", type="two"), dict(at="line:4", type="two")]
EXTRA = dict(engine="e1", assets={}, blender="Blender 5.0.1")


def ep(shots=None, **over):
    return episode(**{"lines": [dict(who=w, text="Some words here.") for w in ("ann", "bob", "ann", "bob")], "shots": shots or SHOTS, **over})


def with_shot(i, **fields):
    return ep([dict(s, **fields) if k == i else s for k, s in enumerate(SHOTS)])


def errors(raw):
    return config.validate(raw)


class ValidationTests(unittest.TestCase):
    def has(self, raw, text):
        e = errors(raw)
        self.assertTrue(any(text in x for x in e), (text, e))

    def test_every_field_accepted(self):
        for fields in (dict(move=dict(type="push", amount=1.2, ease="out", **{"from": 0.2, "to": "80%"})), dict(move=dict(type="pan", amount=-10)),
                       dict(move=dict(type="orbit", amount=45, subject="ann")), dict(move=dict(type="follow", subject="ann")), dict(move=dict(type="dolly", amount=-1)),
                       dict(handheld=dict(amount=0.3, frequency=1.1)), dict(roll=-3), dict(transition="dissolve"),
                       dict(transition=dict(type="dip", dur=0.3, color="#102030")), dict(transition=dict(type="wipe", direction="up")),
                       dict(frame=dict(subjects=["ann"], size="close", headroom=0.1, lead=0.05, side="left", lens=50, angle="low", subject_share=0.5)),
                       dict(frame=dict(subjects=["ann", "bob"], size="wide", **{"from": "facing"})), dict(frame=dict(subjects=["street.lamp_head_0"], size="medium")),
                       dict(frame=dict(subjects=["landmark.left"], size="wide"))):
            self.assertEqual(errors(with_shot(2, **fields)), [], fields)
        self.assertEqual(errors(with_shot(0, fade_in=0.5)), [])
        self.assertEqual(errors(with_shot(3, fade_out=dict(dur=0.5, color="#ffffff"))), [])

    def test_rejected_with_paths(self):
        self.has(with_shot(1, move=dict(type="zoom", amount=1)), "shots[1].move.type: must be one of push, pull")
        self.has(with_shot(1, move=dict(type="push")), "shots[1].move.amount: required for push (metres)")
        self.has(with_shot(1, move=dict(type="pan", amount=400)), "shots[1].move.amount")
        self.has(with_shot(1, move=dict(type="follow", amount=1)), "shots[1].move.amount: follow has no amount")
        self.has(with_shot(1, move=dict(type="push", amount=1, ease="bounce")), "shots[1].move.ease")
        self.has(with_shot(1, move=dict(type="push", amount=1, speed=2)), "shots[1].move.speed: unknown field")
        self.has(with_shot(1, move=dict(type="push", amount=1, subject="ann")), "only follow and orbit use a subject")
        self.has(with_shot(1, move=dict(type="orbit", amount=10, subject="zed")), "shots[1].move.subject")
        self.has(with_shot(1, move=dict(type="push", amount=1, **{"from": "120%"})), "shots[1].move.from")
        self.has(with_shot(1, handheld=dict(frequency=1)), "shots[1].handheld.amount: required")
        self.has(with_shot(1, handheld=dict(amount=9)), "shots[1].handheld.amount")
        self.has(with_shot(1, handheld=dict(amount=1, shake=1)), "shots[1].handheld.shake: unknown field")
        self.has(with_shot(1, roll=60), "shots[1].roll")
        self.has(with_shot(1, transition="spin"), "shots[1].transition.type")
        self.has(with_shot(1, transition=dict(type="dissolve", color="#000000")), "shots[1].transition.color: only for dip")
        self.has(with_shot(1, transition=dict(type="wipe", direction="north")), "shots[1].transition.direction")
        self.has(with_shot(1, transition=dict(type="dissolve", dur=0)), "shots[1].transition.dur")
        self.has(with_shot(1, fade_in=dict(color="#000000")), "shots[1].fade_in.dur: required")
        self.has(with_shot(1, frame=dict(subjects=["ann"])), "shots[1].frame.size: required")
        self.has(with_shot(1, frame=dict(size="huge")), "shots[1].frame.size")
        self.has(with_shot(1, frame=dict(size="wide", subjects=[])), "shots[1].frame.subjects")
        self.has(with_shot(1, frame=dict(size="wide", subjects=["nobody"])), "shots[1].frame.subjects[0]")
        self.has(with_shot(1, frame=dict(size="wide", subjects=["nowhere.part"])), "shots[1].frame.subjects[0]")
        self.has(with_shot(1, frame=dict(size="wide", side="middle")), "shots[1].frame.side")
        self.has(with_shot(1, frame=dict(size="wide", angle="dutch")), "shots[1].frame.angle")
        self.has(with_shot(1, frame=dict(size="wide", headroom=0.9)), "shots[1].frame.headroom")
        self.has(with_shot(1, frame=dict(size="wide", zoom=2)), "shots[1].frame.zoom: unknown field")
        self.has(with_shot(1, frame="wide"), "shots[1].frame: must be an object")

    def test_shot_rules_and_style(self):
        for k, bad in (("subject_floor", 2), ("separation", -1), ("crowd_mute", 1.5), ("extras_radius", 50)):
            self.has(ep(shot_rules={k: bad}), f"shot_rules.{k}")
        self.has(ep(shot_rules=dict(level_horizon="yes")), "shot_rules.level_horizon: must be true or false")
        self.assertEqual(errors(ep(shot_rules=dict(subject_floor=0.8, level_horizon=True, extras_radius=3, separation=0.5, crowd_mute=0.4))), [])
        self.has(ep(style=dict(frame=dict(share=dict(huge=1)))), "style.frame.share.huge: unknown field")
        self.has(ep(style=dict(frame=dict(share=dict(wide=3)))), "style.frame.share.wide")
        self.has(ep(style=dict(frame=dict(zoom=1))), "style.frame.zoom: unknown field")
        self.has(ep(style=dict(transition=dict(color="red"))), "style.transition.color")
        self.has(ep(style=dict(handheld=dict(frequency=0))), "style.handheld.frequency")
        self.assertEqual(errors(ep(style=dict(frame=dict(share=dict(wide=0.5)), transition=dict(dur=0.8, direction="up"), handheld=dict(ramp=1)))), [])


class PlanTests(unittest.TestCase):
    def scene(self, raw, **kw):
        return build_v2(raw, durs=(3, 4, 3, 5), **kw)

    def test_unused_fields_write_nothing(self):
        sc = self.scene(ep())[0]
        self.assertNotIn("style", sc)
        for s in sc["shots"]:
            self.assertFalse(set(camera.SHOT_FIELDS) & set(s))

    def test_move_and_handheld_resolved_to_frames(self):
        sc = self.scene(with_shot(1, move=dict(type="push", amount=1.0, **{"from": 0.5, "to": "50%"}), handheld=dict(amount=0.4), roll=2))[0]
        s = sc["shots"][1]
        n = s["end"] - s["start"] + 1
        self.assertEqual(s["move"], dict(type="push", ease="in_out", start=s["start"] + 12, end=s["start"] + round(n / 2), amount=1.0))
        self.assertEqual(s["handheld"], dict(amount=0.4, frequency=0.8, position=0.01, ramp=0.5))
        self.assertEqual(s["roll"], 2)
        self.assertNotIn("style", sc)

    def test_bad_move_range(self):
        with self.assertRaises(config.CliError) as c:
            self.scene(with_shot(1, move=dict(type="push", amount=1.0, **{"from": 50})))
        self.assertIn("move: from/to must lie inside the shot", str(c.exception))

    def test_frame_defaults_subjects_and_style(self):
        sc = self.scene(with_shot(1, frame=dict(size="close")))[0]
        self.assertEqual({k: v for k, v in sc["shots"][1]["frame"].items() if k != "style"}, dict(size="close", subjects=["ann"]))  # `on`
        self.assertEqual(sc["shots"][1]["frame"]["style"]["share"]["close"], 0.55)
        self.assertEqual(sc["shots"][2].get("frame"), None)
        self.assertNotIn("style", sc)  # a frame shot carries its own tables
        sc = self.scene(with_shot(2, frame=dict(size="wide")))[0]
        self.assertEqual(sc["shots"][2]["frame"]["subjects"], ["ann", "bob"])  # no `on`: the cast

    def test_rules_written_only_when_set(self):
        sc = self.scene(ep(shot_rules=dict(subject_floor=0.8, separation=0.5)))[0]
        self.assertEqual(sc["style"]["rules"], dict(subject_floor=0.8, separation=0.5))
        self.assertIn("frame", sc["style"])  # a floor needs the size tables
        sc = self.scene(ep(shot_rules=dict(level_horizon=True)))[0]
        self.assertEqual(sc["style"], dict(rules=dict(level_horizon=True)))

    def test_transitions_resolved_and_clamped(self):
        raw = ep([dict(SHOTS[0], fade_in=0.5), dict(SHOTS[1], transition=dict(type="dissolve", dur=0.5)), dict(SHOTS[2], transition=dict(type="dip", color="#101010")),
                  dict(SHOTS[3], transition=dict(type="wipe", dur=5), fade_out=0.5)])
        sc, _, _, warns = self.scene(raw)
        s = sc["shots"]
        self.assertEqual(s[0]["fade_in"], dict(dur=12, color="#000000"))
        self.assertEqual(s[1]["transition"], dict(type="dissolve", dur=12))
        self.assertEqual(s[2]["transition"], dict(type="dip", dur=12, color="#101010"))
        self.assertEqual(s[3]["transition"]["direction"], "left")
        short = ep([dict(at=0.3 * i, type="wide", **({"transition": dict(type="dissolve", dur=0.5)} if i else {})) for i in range(4)])
        sc, _, _, warns = self.scene(short)
        self.assertTrue(any("shortened" in w or "dropped" in w for w in warns))
        spans = sorted((w["frame"] - w["h1"], w["frame"] + w["h2"]) for w in camera.windows(sc))
        for a, b in zip(spans, spans[1:]):
            self.assertLessEqual(a[1], b[0])
        n = sc["render"]["frames"]
        for w in camera.windows(sc):  # no window leaves its shot or overlaps another
            self.assertGreaterEqual(w["frame"] - w["h1"], 0)
            self.assertLessEqual(w["frame"] + w["h2"], n)
        spans = sorted((w["frame"] - w["h1"], w["frame"] + w["h2"]) for w in camera.windows(sc))
        for a, b in zip(spans, spans[1:]):
            self.assertLessEqual(a[1], b[0])

    def test_transition_placement_errors(self):
        for fields, text in ((dict(transition="dissolve"), "first shot"), (dict(fade_in=0.5), "fade_in")):
            with self.assertRaises(config.CliError) as c:
                self.scene(with_shot(0 if "transition" in fields else 2, **fields))
            self.assertIn(text, str(c.exception))
        with self.assertRaises(config.CliError) as c:
            self.scene(with_shot(1, fade_out=0.5))
        self.assertIn("only the last shot", str(c.exception))

    def test_extras_zone_and_mute(self):
        raw = lambda **r: ep(world=dict(crowd=dict(count=10)), shot_rules=r)
        base = self.scene(raw())[0]["crowd"]
        wide = self.scene(raw(extras_radius=3.0))[0]["crowd"]
        xs = {c["x"] for c in self.scene(raw())[0]["cast"]}
        self.assertTrue(all(min(((m["x"] - x) ** 2 + m["y"] ** 2) ** 0.5 for x in xs) >= 3.0 for m in wide))
        self.assertNotEqual(base, wide)
        muted = self.scene(raw(crowd_mute=1.0))[0]["crowd"]
        self.assertEqual([m["x"] for m in base], [m["x"] for m in muted])  # same places, only the clothes change
        self.assertNotEqual([m["look"]["top_color"] for m in base], [m["look"]["top_color"] for m in muted])


class KeyTests(unittest.TestCase):
    def keys(self, raw):
        return segments.keys_of(build_v2(dict(raw, segments=[dict(id="a", at=0), dict(id="b", at="line:3")]), durs=(3, 4, 3, 5))[0], EXTRA)

    def test_pixel_fields_change_the_key_and_mux_only_fields_do_not(self):
        base = self.keys(ep())
        for fields in (dict(move=dict(type="push", amount=1)), dict(handheld=dict(amount=0.3)), dict(roll=3), dict(frame=dict(size="wide", subjects=["ann"]))):
            self.assertNotEqual(self.keys(with_shot(0, **fields))["a"], base["a"], fields)
            self.assertEqual(self.keys(with_shot(0, **fields))["b"], base["b"], fields)
        mux_only = self.keys(ep([dict(SHOTS[0], fade_in=0.5), dict(SHOTS[1], transition="dissolve"), SHOTS[2], dict(SHOTS[3], fade_out=0.4)]))
        self.assertEqual(mux_only, base)
        a = self.keys(with_shot(1, transition="dissolve"))
        b = self.keys(with_shot(1, transition=dict(type="wipe", dur=0.9)))
        self.assertEqual((a, b), (base, base))

    def test_new_rules_change_every_key_that_shows_them(self):
        base = self.keys(ep())
        for r in (dict(level_horizon=True), dict(separation=0.5), dict(subject_floor=0.9)):
            k = self.keys(ep(shot_rules=r))
            self.assertNotEqual(k["a"], base["a"], r)
        self.assertEqual(self.keys(ep(shot_rules=dict(extras_radius=0.0, crowd_mute=0.0, subject_floor=0.0))), base)  # inert defaults

    def test_framed_shot_depends_on_its_whole_span(self):
        """a framed shot is solved from where everybody stands at its middle frame: a gesture there counts even when it is far from the segment"""
        raw = ep([SHOTS[0], dict(SHOTS[1], frame=dict(size="close", subjects=["ann"])), SHOTS[2], SHOTS[3]],
                 beats=[dict(line=2, who="bob", gesture="wave", span=[0.2, 0.8])])
        plain = ep(beats=[dict(line=2, who="bob", gesture="wave", span=[0.2, 0.8])])
        move = lambda r: dict(r, beats=[dict(line=2, who="bob", gesture="shrug", span=[0.2, 0.8])])
        self.assertNotEqual(self.keys(raw)["a"], self.keys(move(raw))["a"])


class TransitionGraphTests(unittest.TestCase):
    """ffmpeg really blends a generated sequence: window length, total frames, untouched frames"""

    def frames(self, d, n):
        # frame i is a flat grey level 10 * i so a blend is recognisable
        d.mkdir(parents=True, exist_ok=True)
        for i in range(n):
            g = 10 * i
            ff("-f", "lavfi", "-i", f"color=c=0x{g:02x}{g:02x}{g:02x}:s=32x16:r=1", "-frames:v", 1, d / f"f_{i:04d}.png")

    def mean(self, path):
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", "format=gray,scale=1:1", "-f", "rawvideo", "-"], capture_output=True)
        return r.stdout[0]

    def test_window_args_and_frame_count(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src, dst = td / "frames", td / "out"
            self.frames(src, 12)
            dst.mkdir()
            win = dict(kind="transition", frame=6, h1=2, h2=2, spec=dict(type="dissolve", dur=4))
            ff(*transitions.window_args(win, 24, str(src / "f_%04d.png"), str(dst / "f_%04d.png")))
            self.assertEqual(sorted(p.name for p in dst.iterdir()), [f"f_{i:04d}.png" for i in range(4, 8)])  # exactly the 4 window frames, numbered in place
            vals = [self.mean(dst / f"f_{i:04d}.png") for i in range(4, 8)]
            self.assertEqual(vals, sorted(vals))  # frames 4,5 = outgoing 40,50 mixed toward the held incoming 60; frames 6,7 = held outgoing 50 toward incoming 60,70
            self.assertNotEqual(vals[0], 40)
            self.assertNotEqual(vals[-1], 70)

    def test_wipe_dip_fade_arguments(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src, dst = td / "frames", td / "out"
            self.frames(src, 12)
            for spec, kind, f, h1, h2 in ((dict(type="wipe", dur=4, direction="up"), "transition", 6, 2, 2), (dict(type="dip", dur=5, color="#ff0000"), "transition", 6, 2, 3),
                                          (dict(dur=4, color="#000000"), "fade_in", 0, 0, 4), (dict(dur=3, color="#ffffff"), "fade_out", 9, 0, 3)):
                shutil.rmtree(dst, ignore_errors=True)
                dst.mkdir()
                ff(*transitions.window_args(dict(kind=kind, frame=f, h1=h1, h2=h2, spec=spec), 24, str(src / "f_%04d.png"), str(dst / "f_%04d.png")))
                self.assertEqual(len(list(dst.iterdir())), h1 + h2, spec)
        shutil.rmtree(td, ignore_errors=True)

    def test_bake_keeps_total_frames_and_audio_untouched_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            raw = ep([dict(SHOTS[0], fade_in=0.2), dict(SHOTS[1], transition=dict(type="dissolve", dur=0.25)), SHOTS[2], dict(SHOTS[3], fade_out=0.2)])
            cfg = config.resolve(write_episode(td, raw))
            sc = build_v2(raw, durs=(3, 4, 3, 5))[0]
            n = sc["render"]["frames"]
            cfg["paths"]["frames"].mkdir(parents=True)
            make_frames(cfg["paths"]["frames"], n)
            out = transitions.bake(cfg, sc)
            self.assertEqual(len(list(out.glob("f_*.png"))), n)  # same number of frames
            wins = camera.windows(sc)
            changed = {i for w in wins for i in range(w["frame"] - w["h1"], w["frame"] + w["h2"])}
            real = [p for p in out.glob("f_*.png") if not p.is_symlink()]
            self.assertEqual({int(p.stem[2:]) for p in real}, changed)
            self.assertEqual(sum(w["h1"] + w["h2"] for w in wins), len(changed))
            with mock.patch.object(transitions.media, "missing_frames", return_value="frame 3"):
                self.assertIsNone(transitions.bake(cfg, sc))  # a missing frame: media.mux reports it
            sc2 = copy.deepcopy(sc)
            for s in sc2["shots"]:
                for k in camera.MUX_ONLY:
                    s.pop(k, None)
            self.assertIsNone(transitions.bake(cfg, sc2))
            self.assertFalse((cfg["paths"]["build"] / "frames_tr").exists())  # a stale baked folder is removed


class CapsTests(unittest.TestCase):
    def test_caps_lists_everything(self):
        c = caps.build()
        self.assertEqual(set(c["camera"]["moves"]), set(camera.MOVE_TYPES))
        self.assertEqual(c["camera"]["eases"], list(camera.EASES))
        self.assertEqual(c["transitions"], list(camera.TRANSITIONS))
        self.assertEqual(c["camera"]["frame"]["sizes"], list(camera.FRAME_SIZES))
        for k in camera.SHOT_FIELDS:
            self.assertIn(k, c["shot_fields"])
        for k in camera.SHOT_RULES:
            self.assertIn(k, c["shot_rules"])
        self.assertIn("frame.share", c["style"])

    def test_engine_mirrors_the_size_table(self):
        src = (Path(__file__).resolve().parent.parent / "blender" / "engine.py").read_text()
        m = re.search(r"^SIZE_OF_TYPE = dict\((.*?)\)", src, re.M)
        self.assertEqual(eval(f"dict({m.group(1)})"), camera.SIZE_OF_TYPE)


import shutil  # noqa: E402

if __name__ == "__main__":
    unittest.main()
