"""Unit A2: schema 2 (the explicit contract, SPEC 11): validation, inert acting, pins, profiles, display and pause_after."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import cli, episode, make_clip, synth_timeline, write_episode
from stickman_shorts import __version__, audio, captions, config, plan

OK = shutil.which("ffmpeg")
SHOTS = [dict(at=0, type="wide"), dict(at="line:1", type="cu", on="ann")]


def s2(**over):
    raw = episode(engine=dict(schema=2, requires="4.0.0", seed=7), shots=SHOTS)
    raw.update(over)
    return raw


def resolve(raw):
    with tempfile.TemporaryDirectory() as d:
        return config.resolve(write_episode(d, raw))


def scene_of(raw, draft=False):
    cfg = resolve(raw)
    lines, frames = synth_timeline([3, 3], ["ann", "bob"])
    tl = dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env={c["id"]: [0.0] * frames for c in cfg["cast"]})
    return plan.build_scene(cfg, tl, draft, []), cfg, tl


class ValidationTests(unittest.TestCase):
    def test_minimal_schema2_is_valid(self):
        self.assertEqual(config.validate(s2()), [])

    def test_schema1_unchanged_without_engine(self):
        self.assertEqual(config.validate(episode()), [])
        errs = config.validate(episode(assets={"street": 1}))
        self.assertTrue(any(e.startswith("assets: needs schema 2") for e in errs), errs)

    def test_requires_newer_engine_fails_clearly(self):
        errs = config.validate(s2(engine=dict(schema=2, requires="99.0.0")))
        self.assertEqual(len(errs), 1)
        self.assertIn("needs engine 99.0.0", errs[0])
        self.assertIn(__version__, errs[0])
        with self.assertRaises(config.CliError):
            resolve(s2(engine=dict(schema=2, requires="99.0.0")))
        self.assertEqual(config.validate(s2(engine=dict(schema=2, requires=__version__))), [])
        self.assertEqual(config.validate(s2(engine=dict(schema=2, requires="3.9"))), [])

    def test_engine_block_errors(self):
        for bad, frag in ((dict(schema=3), "engine.schema"), (dict(schema=2, requires="x"), "engine.requires"),
                          (dict(schema=2, seed="a"), "engine.seed"), (dict(schema=2, zz=1), "engine.zz")):
            self.assertTrue(any(frag in e for e in config.validate(s2(engine=bad))), bad)

    def test_seed_comes_from_engine_block(self):
        self.assertEqual(resolve(s2())["seed"], 7)
        self.assertTrue(any(e.startswith("seed:") for e in config.validate(s2(seed=3))))
        self.assertEqual(config.validate(s2(seed=7)), [])

    def test_explicit_shots_required(self):
        raw = s2()
        for bad in ("auto", None):
            raw2 = dict(raw)
            raw2.pop("shots")
            if bad:
                raw2["shots"] = bad
            errs = config.validate(raw2)
            self.assertEqual(len(errs), 1, errs)
            self.assertIn("explicit list of shots", errs[0])
            self.assertIn("->", errs[0])  # fix hint

    def test_assets_pin_mismatch_names_both_versions(self):
        errs = config.validate(s2(assets={"street": 99}))
        self.assertEqual(len(errs), 1)
        self.assertIn("pinned version 99", errs[0])
        self.assertIn("library has version 1", errs[0])
        self.assertEqual(config.validate(s2(assets={"street": 1})), [])
        self.assertTrue(any("unknown library asset" in e for e in config.validate(s2(assets={"nope": 1}))))

    def test_unpinned_assets_are_a_warning(self):
        w = config.warnings(s2())
        self.assertTrue(any(x.startswith("assets.street") for x in w), w)
        self.assertEqual(config.warnings(s2(assets={"street": 1, "landmark_hospital": 1, "landmark_civic": 1})), [])
        self.assertEqual(config.warnings(episode()), [])  # schema 1: nothing to say

    def test_output_profiles(self):
        ok = s2(output=dict(profiles=dict(animatic=dict(width=270, height=480, samples=2), draft=dict(samples=4))))
        self.assertEqual(config.validate(ok), [])
        for bad, frag in ((dict(final=dict(fps=30)), "final.fps"), (dict(final=dict(width=1000)), "aspect"), (dict(still=dict(width=15)), "still.width"),
                          (dict(zzz={}), "zzz"), (dict(final=dict(dof=1)), "final.dof"), (dict(final=dict(bogus=1)), "final.bogus")):
            self.assertTrue(any(frag in e for e in config.validate(s2(output=dict(profiles=bad)))), bad)

    def test_line_fields_in_both_schemas(self):
        ln = [dict(who="ann", text="Hello there.", display="Hello!", pause_after=0.9, id="open"), dict(who="bob", text="Hi.", id="reply")]
        self.assertEqual(config.validate(episode(lines=ln)), [])
        self.assertEqual(config.validate(s2(lines=ln)), [])
        for bad in (dict(display=" "), dict(pause_after=-1), dict(id="a b"), dict(pause_after=1, gap_after=1), dict(id="open")):
            errs = config.validate(episode(lines=[dict(ln[0]), dict(ln[1], **bad)] if "id" in bad else [dict(ln[0], **bad), dict(ln[1])]))
            self.assertTrue(errs, bad)

    def test_cast_acting_override(self):
        raw = episode(cast=dict(ann=dict(name="Ann", acting=dict(talk_arms=0.5, blink_interval=None)), bob=dict(name="Bob")))
        self.assertEqual(config.validate(raw), [])
        errs = config.validate(episode(cast=dict(ann=dict(name="Ann", acting=dict(talk_arms=-1, zz=2)), bob=dict(name="Bob"))))
        self.assertTrue(any(e.startswith("cast.ann.acting.talk_arms") for e in errs) and any(e.startswith("cast.ann.acting.zz") for e in errs), errs)


class PlanTests(unittest.TestCase):
    def test_schema2_scene_carries_every_resolved_acting_value(self):
        sc = scene_of(s2())[0]
        self.assertEqual(sc["style"]["acting"], dict(talk_arms=0.0, talk_body=0.0, listen_nod=0.0, blink_interval=[2.4, 5.0]))

    def test_schema2_style_overrides_the_inert_default(self):
        sc = scene_of(s2(style=dict(acting=dict(talk_arms=0.7))))[0]
        self.assertEqual(sc["style"]["acting"]["talk_arms"], 0.7)
        self.assertEqual(sc["style"]["acting"]["talk_body"], 0.0)

    def test_schema1_scene_keeps_only_non_defaults(self):
        self.assertNotIn("style", scene_of(episode())[0])
        self.assertEqual(scene_of(episode(style=dict(acting=dict(listen_nod=0))))[0]["style"], dict(acting=dict(listen_nod=0)))

    def test_cast_acting_lands_in_scene_cast(self):
        sc = scene_of(episode(cast=dict(ann=dict(name="Ann", acting=dict(talk_arms=0.3)), bob=dict(name="Bob"))))[0]
        self.assertEqual(sc["cast"][0]["acting"], dict(talk_arms=0.3))
        self.assertNotIn("acting", sc["cast"][1])

    def test_profiles_default_to_todays_formula(self):
        cfg = resolve(episode())
        self.assertEqual(cfg["profiles"]["final"], dict(width=1080, height=1920, fps=24, samples=24, dof=True))
        self.assertEqual(cfg["profiles"]["draft"], dict(width=540, height=960, fps=24, samples=8, dof=False))
        self.assertEqual(cfg["profiles"]["animatic"]["dof"], False)
        r = scene_of(episode(format="horizontal", render=dict(samples=10)))[0]["render"]
        self.assertEqual((r["width"], r["height"], r["samples"], r["dof"]), (1920, 1080, 10, True))
        r = scene_of(episode(format="horizontal"), draft=True)[0]["render"]
        self.assertEqual((r["width"], r["height"], r["samples"], r["dof"], r["quality"]), (960, 540, 8, False, "draft"))

    def test_draft_uses_the_draft_profile(self):
        raw = s2(output=dict(profiles=dict(draft=dict(width=270, height=480, samples=3, dof=True), final=dict(samples=30))))
        self.assertEqual(config.validate(raw), [])
        r = scene_of(raw, draft=True)[0]["render"]
        self.assertEqual((r["width"], r["height"], r["samples"], r["dof"]), (270, 480, 3, True))
        self.assertEqual(scene_of(raw)[0]["render"]["samples"], 30)


class DisplayPauseTests(unittest.TestCase):
    def test_pause_after_overrides_the_gap(self):
        cfg = resolve(episode(lines=[dict(who="ann", text="Hello there.", pause_after=1.5), dict(who="bob", text="Hi.")]))
        self.assertEqual([ln["gap_after"] for ln in cfg["lines"]], [1.5, None])

    def test_display_replaces_the_spoken_text_in_captions(self):
        line = dict(index=1, who="ann", text="twenty twenty six", display="2026 is here", start=0, end=48)
        cap = dict(max_words=4, max_chars=20, uppercase=False)
        self.assertEqual([c for c, _, _ in captions.timed_chunks(line, cap, 24)], ["2026 is here"])
        del line["display"]
        self.assertEqual([c for c, _, _ in captions.timed_chunks(line, cap, 24)], ["twenty twenty six"])

    @unittest.skipUnless(OK, "ffmpeg missing")
    def test_timeline_honours_pause_after_and_display(self):
        with tempfile.TemporaryDirectory() as td:
            lines = [dict(who="ann", text="Hello there.", display="Hi!", pause_after=2.0), dict(who="bob", text="Hi.")]
            root = write_episode(Path(td) / "ep", episode(lines=lines, audio=dict(ambience="none")))
            (root / "audio").mkdir()
            make_clip(root / "audio/01.wav", tone=1.0)
            make_clip(root / "audio/02.wav", tone=1.0)
            self.assertEqual(cli("prep", root).returncode, 0)
            tl = json.loads((root / "build/timeline.json").read_text())
            self.assertAlmostEqual((tl["lines"][1]["start"] - tl["lines"][0]["end"]) / 24, 2.0, delta=0.1)
            self.assertEqual(tl["lines"][0]["display"], "Hi!")
            self.assertNotIn("display", tl["lines"][1])
            self.assertEqual(cli("plan", root).returncode, 0, "plan with a schema-1 file")
            ass = (root / "build/captions.ass").read_text()
            self.assertIn("HI!", ass)
            self.assertNotIn("HELLO", ass)


if __name__ == "__main__":
    unittest.main()
