import copy
import json
import unittest

from helpers import REPO, episode
from stickman_shorts import config

FULL_LOOK = set(config.DEFAULT_LOOK)


class ConfigTests(unittest.TestCase):
    def errs(self, raw):
        return config.validate(raw)

    def test_example_valid(self):
        raw = json.loads((REPO / "examples/purse-debate/episode.json").read_text())
        self.assertEqual(self.errs(raw), [])

    def test_presets_resolve_to_full_looks(self):
        chars = config.preset_file("characters")
        self.assertGreaterEqual(len(chars), 8)
        self.assertNotIn("blue", " ".join(chars).lower().replace("teal", ""))
        for pid in chars:
            look = config.resolve_look(dict(preset=pid))
            self.assertEqual(set(look), FULL_LOOK, pid)
            self.assertRegex(look["accent"], config.HEX)
            self.assertEqual(config.validate(episode(cast=dict(x=dict(preset=pid)), lines=[dict(who="x", text="hi")])), [])

    def test_look_override_and_defaults_merge(self):
        raw = episode()
        raw["cast"]["ann"]["look"] = dict(scarf="#f3d7c4")
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            cfg = config.resolve(td, raw)
        self.assertEqual(cfg["cast"][0]["look"]["scarf"], "#f3d7c4")
        self.assertEqual(cfg["audio"]["lead"], 0.6)
        self.assertEqual(cfg["shot_rules"]["min_len"], 1.6)
        self.assertEqual((cfg["width"], cfg["height"]), (1080, 1920))

    def test_formats(self):
        import tempfile
        for f, wh in (("horizontal", (1920, 1080)), ("square", (1080, 1080))):
            with tempfile.TemporaryDirectory() as td:
                cfg = config.resolve(td, episode(format=f))
            self.assertEqual((cfg["width"], cfg["height"]), wh)

    def assertErr(self, raw, path):
        e = self.errs(raw)
        self.assertTrue(any(x.startswith(path) for x in e), f"{path} not in {e}")

    def test_unknown_cast_id(self):
        raw = episode()
        raw["lines"][1]["who"] = "jak"
        self.assertErr(raw, "lines[1].who")

    def test_unknown_preset(self):
        raw = episode()
        raw["cast"]["ann"]["preset"] = "nope"
        self.assertErr(raw, "cast.ann.preset")

    def test_bad_hex(self):
        raw = episode()
        raw["cast"]["ann"]["look"] = dict(top_color="red")
        self.assertErr(raw, "cast.ann.look.top_color")
        raw["cast"]["ann"]["look"] = dict(top_color="#12345")
        self.assertErr(raw, "cast.ann.look.top_color")

    def test_beat_two_actions(self):
        raw = episode(beats=[dict(line=1, who="ann", gesture="nod", face=dict(brow=0.5))])
        self.assertErr(raw, "beats[0]")

    def test_beat_line_out_of_range(self):
        for ln in (0, 3):
            self.assertErr(episode(beats=[dict(line=ln, who="ann", gesture="nod")]), "beats[0].line")

    def test_bad_format(self):
        self.assertErr(episode(format="tall"), "format")

    def test_misc_invalid(self):
        self.assertErr(episode(cast={}), "cast")
        self.assertErr(episode(beats=[dict(line=1, who="ann", gesture="dance")]), "beats[0].gesture")
        self.assertErr(episode(beats=[dict(line=1, span=[0.8, 0.2], who="ann", gesture="nod")]), "beats[0].span")
        self.assertErr(episode(world=dict(time="midnight")), "world.time")
        self.assertErr(episode(lines=[dict(who="ann", text="[only direction]")]), "lines[0].text")

    def test_cue_parsing(self):
        lines = [dict(start=100, end=200)]
        self.assertEqual(config.parse_cue("line:1", lines, 24), 100 - 3)
        self.assertEqual(config.parse_cue("line:1+50%", lines, 24), 150)
        self.assertEqual(config.parse_cue("line:1+1.5s", lines, 24), 136)
        self.assertEqual(config.parse_cue(2, lines, 24), 48)
        with self.assertRaises(ValueError):
            config.parse_cue("bogus", lines, 24)

    def test_validate_does_not_mutate(self):
        raw = episode()
        c = copy.deepcopy(raw)
        self.errs(raw)
        self.assertEqual(raw, c)


    # --- round 1: slug / paths / ranges / strict keys
    def test_slug_must_be_safe(self):
        for bad in ("../../evil", "a/b", "A B", "", "-x"):
            self.assertTrue(any(e.startswith("slug:") for e in self.errs(episode(slug=bad))), bad)
        self.assertEqual(self.errs(episode(slug="ok_name-1")), [])
        self.assertEqual(config.resolve(".", episode(title="../../Evil !!"))["slug"], "evil")

    def test_line_audio_stays_inside_episode(self):
        raw = episode()
        for bad in ("../x.mp3", "/etc/passwd", "a/../../x.mp3"):
            raw["lines"][0]["audio"] = bad
            self.assertTrue(any(e.startswith("lines[0].audio:") for e in self.errs(raw)), bad)
        raw["lines"][0]["audio"] = "audio/custom.mp3"
        self.assertEqual(self.errs(raw), [])

    def test_numeric_ranges(self):
        for over, field in ((dict(shot_rules=dict(min_len=0)), "shot_rules.min_len"), (dict(shot_rules=dict(max_len=-1)), "shot_rules.max_len"),
                            (dict(shot_rules=dict(min_len=9)), "shot_rules.min_len"), (dict(render=dict(samples=0)), "render.samples"),
                            (dict(audio=dict(lead=-1)), "audio.lead"), (dict(audio=dict(gap=-0.1)), "audio.gap"),
                            (dict(audio=dict(tail=-2)), "audio.tail"), (dict(fps=5), "fps"), (dict(fps=100), "fps"),
                            (dict(captions=dict(max_words=0)), "captions.max_words"), (dict(shot_rules=dict(outro=0)), "shot_rules.outro")):
            self.assertTrue(any(e.startswith(field + ":") for e in self.errs(episode(**over))), f"{over}: {self.errs(episode(**over))}")

    def test_strict_unknown_keys_and_colors(self):
        for over in (dict(world=dict(tim="golden")), dict(grade=dict(preeset="clean")), dict(captions=dict(colors=dict(ann="red"))),
                     dict(captions=dict(colors=dict(nobody="#ffffff"))), dict(world=dict(palette=dict(lawn="green")))):
            self.assertTrue(self.errs(episode(**over)), over)
        raw = episode()
        raw["cast"]["ann"]["colour"] = "#fff"
        raw["lines"][0]["gap"] = 1
        self.assertEqual(len(self.errs(raw)), 2)



if __name__ == "__main__":
    unittest.main()
