"""Unit A3: render segments (SPEC 11.8): validation, frame ranges, entry state, cache keys, skip/resume decisions, mux staleness."""
import contextlib
import copy
import errno
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import episode, make_clip, synth_timeline, write_episode
from stickman_shorts import cli, config, media, plan, segments
from stickman_shorts.config import CliError

SEGS = [dict(id="s01", at=0), dict(id="s02", at="line:2"), dict(id="s03", at="line:4")]
WHO = ["ann", "bob", "ann", "bob", "ann"]
SHOTS = [dict(at=0, type="wide"), dict(at="line:2", type="cu", on="ann"), dict(at="line:4", type="two")]  # explicit: auto planning reacts to beats
BEATS = [dict(line=1, who="ann", gesture="wave", span=[0.1, 0.4]), dict(line=3, who="bob", gesture="shrug", span=[0.1, 0.4]),
         dict(line=5, who="ann", gesture="point", span=[0.1, 0.4])]


def ep(**over):
    return episode(**{"lines": [dict(who=w, text="Some words here.") for w in WHO], "beats": BEATS, "segments": SEGS, "shots": SHOTS, **over})


def build(raw):
    with tempfile.TemporaryDirectory() as d:
        cfg = config.resolve(write_episode(d, raw))
    lines, frames = synth_timeline([10] * 5, WHO)
    env = {c["id"]: [0.0] * frames for c in cfg["cast"]}
    return plan.build_scene(cfg, dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env=env))


EXTRA = dict(engine="e1", assets={"street": "a1"}, blender="Blender 5.0.1")


class ValidationTests(unittest.TestCase):
    def has(self, raw, text):
        e = config.validate(raw)
        self.assertTrue(any(text in x for x in e), (text, e))

    def test_valid_in_both_schemas(self):
        self.assertEqual(config.validate(ep()), [])
        self.assertEqual(config.validate(ep(engine=dict(schema=2, requires="4.0.0"), shots=SHOTS)), [])

    def test_rules(self):
        self.has(ep(segments=[]), "non-empty list")
        self.has(ep(segments=[dict(id="a", at=0), dict(id="a", at="line:2")]), "used twice")
        self.has(ep(segments=[dict(id="A b", at=0)]), "slug")
        self.has(ep(segments=[dict(id="a", at=1)]), "must start at 0")
        self.has(ep(segments=[dict(id="a", at="line:1")]), "must start at 0")
        self.has(ep(segments=[dict(id="a", at=0), dict(id="b", at="line:3"), dict(id="c", at="line:2")]), "time order")
        self.has(ep(segments=[dict(id="a", at=0), dict(id="b", at="soon")]), "bad cue")
        self.has(ep(segments=[dict(id="a", at=0, x=1)]), "unknown field")

    def test_ranges_must_increase_and_fit(self):
        lines = [dict(start=100, end=200)]
        self.assertEqual(config.segment_ranges([dict(id="a", at=0), dict(id="b", at=2)], lines, 24, 100), [("a", 0, 47), ("b", 48, 99)])
        with self.assertRaisesRegex(ValueError, "past the last frame"):
            config.segment_ranges([dict(id="a", at=0), dict(id="b", at=5)], lines, 24, 100)
        with self.assertRaisesRegex(ValueError, "not after"):
            config.segment_ranges([dict(id="a", at=0), dict(id="b", at=0)], lines, 24, 100)


class PlanTests(unittest.TestCase):
    def test_absent_means_no_key(self):
        self.assertNotIn("segments", build(episode(lines=[dict(who=w, text="x y z.") for w in WHO])))
        self.assertEqual([s["id"] for s in segments.of(build(episode()))], ["all"])

    def test_ranges_tile_the_video(self):
        sc = build(ep())
        sg = sc["segments"]
        self.assertEqual([s["id"] for s in sg], ["s01", "s02", "s03"])
        self.assertEqual(sg[0]["start"], 0)
        self.assertEqual(sg[-1]["end"], sc["render"]["frames"] - 1)
        self.assertTrue(all(b["start"] == a["end"] + 1 for a, b in zip(sg, sg[1:])))

    def test_bad_order_with_seconds_fails_at_plan(self):
        with self.assertRaises(CliError):
            build(ep(segments=[dict(id="a", at=0), dict(id="b", at=30), dict(id="c", at=20)]))

    def test_entry_state(self):
        raw = ep(world=dict(sets=dict(london=dict(use="teleporter_hall", params=dict(backdrop="civic", label="L")))),
                 blocking=[dict(at="line:1", place=dict(ann="london.booth_front")), dict(at="line:2+10%", walk=dict(ann="london.booth_inside"), dur=40)],
                 shots=[dict(at=0, type="set", set="london", cam="establish"), dict(at="line:2", type="set", set="london", cam="booth")])
        sc = build(raw)
        st = {s["id"]: s["entry_state"] for s in sc["segments"]}
        self.assertEqual(st["s01"]["cast"]["ann"]["position"], dict(mark="london.booth_front"))  # placed at line:1: the opening picture, on screen from frame 0
        a = st["s02"]["cast"]["ann"]
        self.assertEqual((a["set"], a["visible"], a["pose"], a["gesture"]), ("london", True, "stand", None))
        self.assertEqual(a["position"]["mark"], "london.booth_front")
        self.assertEqual(st["s02"]["shot"]["set"], "london")
        self.assertEqual(st["s03"]["cast"]["ann"]["position"]["mark"], "london.booth_inside")
        self.assertEqual(st["s03"]["cast"]["bob"]["position"]["mark"], "street.home")
        for k in ("time_of_day", "props", "crowd", "shot"):
            self.assertIn(k, st["s02"])

    def test_entry_state_holds_gesture_and_walk(self):
        sc = build(ep())
        g = next(g for g in sc["gestures"] if g["who"] == "bob")
        mid = (g["start"] + g["end"]) // 2
        self.assertEqual(segments.state_at(sc, mid)["cast"]["bob"]["gesture"], "shrug")
        self.assertIsNone(segments.state_at(sc, g["end"] + 5)["cast"]["bob"]["gesture"])


class KeyTests(unittest.TestCase):
    def keys(self, raw=None, extra=EXTRA):
        return segments.keys_of(build(raw or ep()), extra)

    def test_stable(self):
        self.assertEqual(self.keys(), self.keys())

    def test_fields_the_engine_never_reads_leave_every_key(self):
        """narrator and render.quality are not read by blender/engine.py (grep): they must not invalidate frames"""
        scene = build(ep())
        base = segments.keys_of(scene, EXTRA)
        for edit in (lambda sc: sc.__setitem__("narrator", dict(name="Someone else")), lambda sc: sc["render"].__setitem__("quality", "other-quality")):
            other = copy.deepcopy(scene)
            edit(other)
            self.assertEqual(segments.keys_of(other, EXTRA), base)
        other = copy.deepcopy(scene)
        other["render"]["samples"] += 1  # a field the engine does read still counts
        self.assertNotEqual(segments.keys_of(other, EXTRA), base)

    def test_change_outside_margin_leaves_key(self):
        base = self.keys()
        moved = [dict(b, gesture="nod") if b["line"] == 1 else b for b in BEATS]
        k = self.keys(ep(beats=moved))
        self.assertNotEqual(k["s01"], base["s01"])
        self.assertEqual((k["s02"], k["s03"]), (base["s02"], base["s03"]))

    def test_change_inside_changes_only_that_segment(self):
        base = self.keys()
        k = self.keys(ep(beats=[dict(b, gesture="nod") if b["line"] == 3 else b for b in BEATS]))
        self.assertNotEqual(k["s02"], base["s02"])
        self.assertEqual((k["s01"], k["s03"]), (base["s01"], base["s03"]))

    def test_blocking_in_middle_segment(self):
        raw = lambda dur: ep(world=dict(sets=dict(london=dict(use="teleporter_hall", params=dict(backdrop="civic", label="L")))),
                             blocking=[dict(at="line:3", place=dict(ann="london.booth_front")), dict(at="line:3+30%", walk=dict(ann="london.booth_inside"), dur=dur)],
                             shots=[dict(at=0, type="wide"), dict(at="line:3", type="set", set="london", cam="establish"), dict(at="line:4", type="wide")])
        a, b = self.keys(raw(2)), self.keys(raw(3))
        self.assertNotEqual(a["s02"], b["s02"])
        self.assertEqual(a["s01"], b["s01"])
        self.assertEqual(a["s03"], b["s03"])  # the walk ends well before s03 and lands on the same mark

    def test_global_and_engine_changes_hit_everything(self):
        base = self.keys()
        for k in (self.keys(extra=dict(EXTRA, engine="e2")), self.keys(extra=dict(EXTRA, assets={"street": "a2"})),
                  self.keys(extra=dict(EXTRA, blender="Blender 5.1")), self.keys(ep(engine=dict(schema=2, requires="4.0.0", seed=9), shots=SHOTS))):
            self.assertTrue(all(k[i] != base[i] for i in base), k)

    def test_look_change_and_profile_change_hit_everything(self):
        base = self.keys()
        k = self.keys(ep(cast=dict(ann=dict(name="Ann", preset="olive-bomber-cap"), bob=dict(name="Bob", preset="olive-bomber-cap"))))
        self.assertTrue(all(k[i] != base[i] for i in base))
        sc = build(ep())
        sc2 = copy.deepcopy(sc)
        sc2["render"]["samples"] += 1
        self.assertTrue(all(segments.keys_of(sc2, EXTRA)[i] != base[i] for i in base))

    def test_names_and_directories_do_not_matter_and_length_only_via_the_range(self):
        sc = build(ep())
        sc2 = copy.deepcopy(sc)
        sc2["render"]["frames_dir"] = "/elsewhere"
        sc2["segments"][0]["id"] = "renamed"
        self.assertEqual(segments.segment_key(sc, sc["segments"][0], EXTRA), segments.segment_key(sc2, sc2["segments"][0], EXTRA))
        # a longer video moves the last segment's end (its key changes) but not the earlier ones: the engine draws extras' blinks and head turns
        # from separate streams, so nothing before the end depends on the video length
        sc3 = copy.deepcopy(sc)
        sc3["render"]["frames"] += 100
        sc3["segments"][-1]["end"] += 100
        k, k3 = segments.keys_of(sc, EXTRA), segments.keys_of(sc3, EXTRA)
        self.assertEqual((k["s01"], k["s02"]), (k3["s01"], k3["s02"]))
        self.assertNotEqual(k["s03"], k3["s03"])


CROWD = dict(world=dict(crowd=dict(count=6, seed=4)))


def crowd_ep(first, **over):
    """extras act in line 1 (segment s01); the later segments only inherit the result"""
    return ep(beats=[dict(first, line=1, span=[0.1, 0.4])] + [b for b in BEATS if b["line"] != 1], **CROWD, **over)


class HistoryKeyTests(unittest.TestCase):
    """what happened to the extras and the cast long before a segment still changes how it looks (SPEC 11.8)"""

    def later_changed(self, a, b):
        ka, kb = segments.keys_of(build(a), EXTRA), segments.keys_of(build(b), EXTRA)
        return ka["s02"] != kb["s02"] and ka["s03"] != kb["s03"]

    def test_far_earlier_look_target(self):
        self.assertTrue(self.later_changed(crowd_ep(dict(crowd="look", toward="ann")), crowd_ep(dict(crowd="look", toward="bob"))))

    def test_far_earlier_freeze_members(self):
        self.assertTrue(self.later_changed(crowd_ep(dict(crowd="freeze", share=0.3)), crowd_ep(dict(crowd="freeze", share=0.9))))

    def test_far_earlier_gather_target(self):
        self.assertTrue(self.later_changed(crowd_ep(dict(crowd="gather", toward="ann")), crowd_ep(dict(crowd="gather", toward="bob"))))

    def test_cut_inside_a_freeze_changes_the_freeze_clock(self):
        cut = lambda at: dict(blocking=[dict(at=at, place=dict(ann="street.home"))])
        a, b = crowd_ep(dict(crowd="freeze"), **cut("line:1+20%")), crowd_ep(dict(crowd="freeze"), **cut("line:1+30%"))
        self.assertTrue(self.later_changed(a, b))

    def test_a_held_face_counts_until_the_next_one(self):
        def key(brow, smile=0.2):  # ann's face in line 1 holds through the middle segment until her next one in line 5
            return segments.keys_of(build(ep(beats=[dict(line=1, who="ann", face=dict(brow=brow), span=[0, 0.2]), dict(line=5, who="ann", face=dict(smile=smile), span=[0.5, 1])])), EXTRA)
        base, edited = key(0.5), key(-0.5)
        self.assertTrue(all(base[s] != edited[s] for s in base))
        self.assertEqual(base["s01"], key(0.5, 0.9)["s01"])  # the next face itself is far outside the first segment

    def test_the_last_second_without_blinks_counts(self):
        sc = build(ep())
        longer = copy.deepcopy(sc)
        longer["render"]["frames"] += 48
        a, b = segments.keys_of(sc, EXTRA), segments.keys_of(longer, EXTRA)
        self.assertEqual([s for s in a if a[s] != b[s]], ["s03"])

    def test_next_world_key_counts_even_after_the_window(self):
        """the sky is keyed at transitions and interpolated up to the next key: a world beat two segments later reaches the first segment"""
        plain = segments.keys_of(build(ep()), EXTRA)
        late = segments.keys_of(build(ep(beats=BEATS + [dict(line=5, world=dict(time="dusk"), span=[0.0, 1.0])])), EXTRA)
        self.assertNotEqual(plain["s01"], late["s01"])

    def test_preset_change_hits_everything(self):
        a = ep(cast=dict(ann=dict(name="Ann", preset="teal-hoodie"), bob=dict(name="Bob", preset="olive-bomber-cap")))
        b = ep(cast=dict(ann=dict(name="Ann", preset="red-coat-bun"), bob=dict(name="Bob", preset="olive-bomber-cap")))
        ka, kb = segments.keys_of(build(a), EXTRA), segments.keys_of(build(b), EXTRA)
        self.assertTrue(all(ka[i] != kb[i] for i in ka))

    def test_shot_framed_at_a_middle_outside_the_segment(self):
        sets = dict(london=dict(use="teleporter_hall", params=dict(backdrop="civic", label="L")))

        def raw(dur):
            lines, _ = synth_timeline([10] * 5, WHO)
            at = (lines[1]["start"] + lines[4]["start"]) / 2 / 24 - 0.5  # a walk across the middle of the shot that runs from line 2 to line 5
            return ep(world=dict(sets=sets), segments=[dict(id="s01", at=0), dict(id="s02", at="line:2"), dict(id="s03", at="line:4")],
                      shots=[dict(at=0, type="wide"), dict(at="line:2", type="two", set="london"), dict(at="line:5", type="cu", on="ann")],
                      blocking=[dict(at="line:2", place=dict(ann="london.booth_front", bob="london.booth_side")),
                                dict(at=round(at, 2), walk=dict(ann="london.booth_inside"), dur=dur)])
        ka, kb = segments.keys_of(build(raw(2)), EXTRA), segments.keys_of(build(raw(3)), EXTRA)
        self.assertNotEqual(ka["s03"], kb["s03"])

    def test_engine_inputs_cover_presets_library_index_and_font(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = config.resolve(write_episode(d, ep()))
        got = segments.engine_inputs(cfg)
        for k in ("engine", "library_py", "presets", "assets", "blender"):
            self.assertIn(k, got)
        self.assertIn("font", got)


@unittest.skipUnless(cli.fcntl, "fcntl missing (no render lock on this platform)")
class LockTests(unittest.TestCase):
    def test_second_render_of_one_episode_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = dict(paths=dict(build=Path(d)))
            with cli.render_lock(cfg):
                with self.assertRaisesRegex(CliError, "another render of this episode is running"):
                    with cli.render_lock(cfg):
                        pass
            with cli.render_lock(cfg):  # released
                pass

    def test_other_lock_errors_warn_and_render_without_the_lock(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = dict(paths=dict(build=Path(d)))
            with mock.patch.object(cli.fcntl, "flock", side_effect=OSError(errno.ENOLCK, "no locks available")), mock.patch.object(cli, "out") as say:
                with cli.render_lock(cfg):
                    pass
            self.assertIn("warning: cannot lock", say.call_args[0][0])


class ChildTests(unittest.TestCase):
    def test_child_gets_the_parent_pid_and_no_preexec_hook(self):
        """preexec_fn is unsafe with the render threads: the engine arms PDEATHSIG itself from STICKMAN_PARENT_PID"""
        with tempfile.TemporaryDirectory() as d:
            cfg = dict(paths=dict(build=Path(d), scene=Path(d) / "scene.json", log=Path(d) / "log"))
            for env in (None, dict(PATH="x", STICKMAN_NO_BLEND="1")):
                with mock.patch.object(cli, "out"), mock.patch.object(cli.shutil, "which", return_value="blender"), \
                        mock.patch.object(cli.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
                    cli.run_blender(cfg, "stills", env=env)
                kw = run.call_args.kwargs
                self.assertNotIn("preexec_fn", kw)
                self.assertEqual(kw["env"]["STICKMAN_PARENT_PID"], str(os.getpid()))
                if env:
                    self.assertEqual(kw["env"]["STICKMAN_NO_BLEND"], "1")  # the caller's variables are kept


class DecisionTests(unittest.TestCase):
    def test_decide(self):
        self.assertEqual(segments.decide(None, "k", []), ("render", None))
        self.assertEqual(segments.decide(dict(key="old", complete=True), "k", []), ("render", None))
        self.assertEqual(segments.decide(dict(key="k", complete=True), "k", []), ("skip", []))
        self.assertEqual(segments.decide(dict(key="k", complete=False), "k", [7, 5]), ("resume", [5, 7]))
        self.assertEqual(segments.decide(dict(key="k", complete=True), "k", [], force=True), ("render", None))
        self.assertEqual(segments.decide(dict(key="k", complete=True), "k", [3]), ("resume", [3]))  # a frame deleted by hand
        self.assertEqual(segments.decide(dict(key="k", complete=False), "k", []), ("finalize", []))  # killed after the last frame, before the record was closed

    def test_stale_ids(self):
        recs = {"a": dict(key="1", complete=True), "b": dict(key="old", complete=True), "c": dict(key="3", complete=False), "d": None}
        self.assertEqual(segments.stale_ids(dict(a="1", b="2", c="3", d="4"), recs), ["b", "c", "d"])
        self.assertEqual(segments.stale_ids(dict(a="1"), recs), [])


class WorkerSplitTests(unittest.TestCase):
    def pieces(self, ranges, workers):
        got = []
        with mock.patch.object(cli, "run_blender", lambda cfg, mode, rng=None, **kw: got.append(rng)):
            cli.render_ranges(dict(paths=dict(build=Path("."))), ranges, workers)
        return sorted(got, key=lambda r: int(r.split("-")[0]))

    def test_one_worker_keeps_the_ranges(self):
        self.assertEqual(self.pieces([(0, 99), (200, 219)], 1), ["0-99", "200-219"])

    def test_workers_cut_ranges_to_equal_pieces(self):
        self.assertEqual(self.pieces([(0, 99), (200, 219)], 2), ["0-59", "60-99", "200-219"])
        self.assertEqual(self.pieces([(0, 9)], 4), ["0-2", "3-5", "6-8", "9-9"])


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg missing")
class FullDiskTests(unittest.TestCase):
    def test_truncated_frames_never_complete_a_segment(self):
        """a render whose frames did not all land (disk full) fails clearly and leaves the segment incomplete, so mux refuses it"""
        with tempfile.TemporaryDirectory() as d:
            root = write_episode(Path(d) / "ep", ep(lines=[dict(who="ann", text="Hello there."), dict(who="bob", text="Hi.")], beats=[], segments=SEGS[:1], shots=SHOTS[:1]))
            (root / "audio").mkdir()
            make_clip(root / "audio/01.wav", tone=1.0)
            make_clip(root / "audio/02.wav", tone=1.0)
            err = io.StringIO()
            with mock.patch.object(cli, "render_ranges", lambda *a, **k: None), mock.patch.object(segments, "engine_inputs", lambda cfg: EXTRA), \
                    mock.patch.object(cli.manifest, "write"), contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["render", str(root), "--draft"]), 1)  # nothing was written: every frame is missing
            self.assertIn("disk free", err.getvalue())
            rec = json.loads((root / "build/segments/s01.json").read_text())
            self.assertFalse(rec["complete"])


PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg missing")
class RenderSegmentsTests(unittest.TestCase):
    """cli render with Blender replaced by a fake that writes the frame files and logs the ranges it was asked for"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = write_episode(Path(tmp.name) / "ep", ep(lines=[dict(who=w, text="Hello there.") for w in WHO[:2]], beats=[], segments=SEGS[:2], shots=SHOTS[:1]))
        (self.root / "audio").mkdir()
        for i in (1, 2):
            make_clip(self.root / f"audio/0{i}.wav", tone=1.0)
        self.calls, self.fail_after, self.n = [], None, 0
        for p in (mock.patch.object(cli, "render_ranges", self.fake), mock.patch.object(segments, "engine_inputs", lambda cfg: EXTRA), mock.patch.object(cli.manifest, "write")):
            p.start()
            self.addCleanup(p.stop)
        self.run_cli()
        self.calls.clear()
        self.s1, self.s2 = (segments.of(json.loads((self.root / "build/scene.json").read_text()))[i] for i in (0, 1))

    def fake(self, cfg, ranges, workers=1):
        for a, b in ranges:
            self.calls.append((a, b))
            for n in range(a, b + 1):
                if self.fail_after is not None and n > self.fail_after:
                    raise CliError("blender failed (exit 1)", 1)
                self.n += 1
                media.frame_path(cfg, n).write_bytes(b"\x89PNG\r\n\x1a\n" + f"{self.n:09d}".encode() + b"." * 60 + PNG_END)  # every write has its own bytes

    def run_cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as so, contextlib.redirect_stderr(io.StringIO()):
            rc = cli.main(["render", str(self.root), "--draft", *args])
        return rc, so.getvalue()

    def frames(self):
        return {int(p.stem[2:]): p.read_bytes() for p in (self.root / "build/frames").glob("f_*.png")}

    def rec(self, sid):
        return json.loads((self.root / f"build/segments/{sid}.json").read_text())

    def test_second_run_reuses_everything(self):
        before, recs = self.frames(), (self.rec("s01"), self.rec("s02"))
        self.assertEqual(sorted(before), list(range(self.s2["end"] + 1)))
        self.assertTrue(recs[0]["complete"] and recs[1]["complete"])
        rc, text = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.frames(), before)
        self.assertEqual(text.count("up to date, skipped"), 2)

    def test_complete_frames_with_an_open_record_are_finalized_not_rendered(self):
        segments.write_record(segments.records_dir(dict(paths=dict(build=self.root / "build"))), self.s2, self.rec("s02")["key"], False)  # killed after the last frame
        before = self.frames()
        rc, text = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.frames(), before)
        self.assertTrue(self.rec("s02")["complete"])
        self.assertIn("marking complete", text)

    def test_one_failed_worker_keeps_the_finished_segment(self):
        shutil.rmtree(self.root / "build/frames")
        shutil.rmtree(self.root / "build/segments")
        self.fail_after = self.s1["end"]  # s01 lands, s02 fails
        rc, _ = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertTrue(self.rec("s01")["complete"])
        self.assertFalse(self.rec("s02")["complete"])
        self.fail_after = None
        self.calls.clear()
        rc, _ = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [(self.s2["start"], self.s2["end"])])  # s01 is not rendered again
        self.assertTrue(self.rec("s02")["complete"])
        self.assertEqual(sorted(self.frames()), list(range(self.s2["end"] + 1)))

    def test_frames_range_with_the_current_key_touches_only_that_range(self):
        a, gone = self.s2["start"], self.s2["end"]
        (self.root / f"build/frames/f_{gone:04d}.png").unlink()  # missing, outside the requested range
        before = self.frames()
        rc, _ = self.run_cli("--frames", f"{a}-{a + 1}")
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [(a, a + 1)])
        after = self.frames()
        self.assertEqual({n for n in after if after[n] != before.get(n)}, {a, a + 1})  # only those two frames were written
        self.assertEqual(set(before) - set(after), set())  # nothing outside the range was deleted
        self.assertNotIn(gone, after)
        self.assertFalse(self.rec("s02")["complete"])  # a frame is still missing
        self.calls.clear()
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(self.calls, [(gone, gone)])  # the next plain render finishes it
        self.assertTrue(self.rec("s02")["complete"])

    def test_frames_range_of_a_segment_with_another_key_deletes_the_segment(self):
        a = self.s2["start"]
        d = segments.records_dir(dict(paths=dict(build=self.root / "build")))
        segments.write_record(d, self.s2, "old-key", True)
        before = self.frames()
        rc, text = self.run_cli("--frames", f"{a}-{a + 1}")
        self.assertEqual(rc, 0)
        self.assertIn("stale", text)
        after = self.frames()
        self.assertEqual(sorted(n for n in after if n >= a), [a, a + 1])
        self.assertTrue(all(after[n] == before[n] for n in range(a)))  # the other segment is untouched
        self.assertFalse(self.rec("s02")["complete"])
        self.assertEqual(self.rec("s01")["complete"], True)


class MuxStalenessTests(unittest.TestCase):
    def cfg(self, root):
        return dict(root=root, paths=dict(frames=root / "build/frames", build=root / "build"))

    def test_mux_check_uses_segment_records(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = self.cfg(Path(d))
            sd = segments.records_dir(cfg)
            seg = dict(id="s01", start=0, end=9)
            segments.write_record(sd, seg, "k1", True)
            media.check_frames(cfg, "mux", dict(s01="k1"))  # current: no error
            with self.assertRaisesRegex(CliError, "s01 are stale"):
                media.check_frames(cfg, "mux", dict(s01="k2"))
            segments.write_record(sd, seg, "k2", False)
            with self.assertRaisesRegex(CliError, "stale or incomplete"):
                media.check_frames(cfg, "mux", dict(s01="k2"))

    def test_without_records_only_a_matching_marker_passes(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = self.cfg(Path(d))
            cfg["paths"]["frames"].mkdir(parents=True)
            cfg["paths"]["scene"] = cfg["paths"]["build"] / "scene.json"
            cfg["paths"]["scene"].write_text("{}")
            with self.assertRaisesRegex(CliError, "no render record"):
                media.check_frames(cfg, "mux", dict(s01="k"))
            media.marker_path(cfg).write_text(json.dumps(dict(sha=media.scene_sha(cfg))), encoding="utf-8")
            media.check_frames(cfg, "mux", dict(s01="k"))  # an older marker that matches the scene exactly
            cfg["paths"]["scene"].write_text("{ }")
            with self.assertRaisesRegex(CliError, "no render record"):
                media.check_frames(cfg, "mux", dict(s01="k"))
            with self.assertRaisesRegex(CliError, "frames are stale"):
                media.check_frames(cfg, "mux")  # no keys given: the older marker rule


if __name__ == "__main__":
    unittest.main()
