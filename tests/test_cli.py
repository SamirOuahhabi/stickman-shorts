import json
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import cli, make_clip

HAVE_FF = shutil.which("ffmpeg") is not None


class CliTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name) / "ep"

    def ep(self):
        return json.loads((self.root / "episode.json").read_text())

    def new(self, *a):
        r = cli("new", self.root, *a)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_new_default_valid(self):
        self.new()
        self.assertEqual(len(self.ep()["cast"]), 2)
        self.assertEqual(cli("lines", self.root).returncode, 0)
        self.assertTrue((self.root / "audio").is_dir())

    def test_new_flags(self):
        self.new("--title", "My Show", "--format", "horizontal", "--time", "dusk", "--left", "school:S", "--right", "shop:SHOP",
                 "--captions", "clean", "--grade", "punchy", "--ambience", "street")
        e = self.ep()
        self.assertEqual((e["title"], e["slug"], e["format"]), ("My Show", "my-show", "horizontal"))
        self.assertEqual(e["world"]["time"], "dusk")
        self.assertEqual(e["world"]["landmarks"]["left"], dict(kind="school", label="S"))
        self.assertEqual((e["captions"]["style"], e["grade"]["preset"], e["audio"]["ambience"]), ("clean", "punchy", "street"))
        self.assertEqual(cli("lines", self.root).returncode, 0)

    def test_new_three_cast(self):
        self.new("--cast", "ann:Ann:teal-hoodie:VOICE1", "bob:Bob:olive-bomber-cap", "cy:Cy:navy-coat-scarf")
        e = self.ep()
        self.assertEqual(list(e["cast"]), ["ann", "bob", "cy"])
        self.assertEqual(e["cast"]["ann"]["voice"]["voice_id"], "VOICE1")
        self.assertEqual({l["who"] for l in e["lines"]}, {"ann", "bob", "cy"})
        r = cli("lines", self.root, "--json")
        self.assertEqual(len(json.loads(r.stdout)), len(e["lines"]))

    def test_new_example(self):
        self.new("--example", "purse-debate")
        self.assertEqual(self.ep()["slug"], "purse-debate")

    def test_new_bad_flags(self):
        r = cli("new", self.root, "--cast", "ann:Ann:nopreset")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cast.ann.preset", r.stderr)
        self.assertFalse((self.root / "episode.json").exists())
        r = cli("new", self.root, "--example", "nope")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(cli("new", self.root, "--format", "tall").returncode, 2)  # argparse

    def test_new_refuses_overwrite(self):
        self.new("--title", "One")
        r = cli("new", self.root, "--title", "Two")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--force", r.stderr)
        self.assertEqual(self.ep()["title"], "One")
        self.new("--title", "Two", "--force")
        self.assertEqual(self.ep()["title"], "Two")

    def test_set_edits_and_reverts(self):
        self.new()
        self.assertEqual(cli("set", self.root, "cast.jake.look.hat=beanie", "world.time=golden", 'lines[0].text="Brand new."').returncode, 0)
        e = self.ep()
        self.assertEqual((e["cast"]["jake"]["look"]["hat"], e["world"]["time"], e["lines"][0]["text"]), ("beanie", "golden", "Brand new."))
        before = (self.root / "episode.json").read_text()
        r = cli("set", self.root, "world.time=midnight", "cast.jake.look.hat=beanie")
        self.assertEqual(r.returncode, 2)
        self.assertIn("world.time", r.stderr)
        self.assertEqual((self.root / "episode.json").read_text(), before)
        r = cli("set", self.root, "lines[99].text=x")
        self.assertEqual(r.returncode, 2)
        self.assertEqual((self.root / "episode.json").read_text(), before)
        self.assertEqual(cli("set", self.root, "nonsense").returncode, 2)
        self.assertEqual(cli("set", self.root, "lines[0].who=ghost").returncode, 2)
        self.assertEqual((self.root / "episode.json").read_text(), before)

    def test_set_json_values(self):
        self.new()
        cli("set", self.root, "fps=30", "cast.jake.look.glasses=true", "seed=7")
        e = self.ep()
        self.assertEqual((e["fps"], e["seed"], e["cast"]["jake"]["look"]["glasses"]), (30, 7, True))

    def test_errors_end_with_fix(self):
        r = cli("lines", Path(self.td.name) / "nothing")
        self.assertEqual(r.returncode, 2)
        self.assertIn("-> run: stickman new", r.stderr)

    def test_presets_json(self):
        r = cli("presets", "--json")
        d = json.loads(r.stdout)
        self.assertGreaterEqual(len(d["characters"]), 8)
        self.assertTrue({"worlds", "styles"} <= set(d))
        c = json.loads(cli("presets", "characters", "--json").stdout)
        self.assertGreaterEqual(len(c), 8)
        self.assertIn("red-coat-bun", c)
        self.assertIn("red-coat-bun", cli("presets").stdout)

    @unittest.skipUnless(HAVE_FF, "ffmpeg missing")
    def test_lines_status_and_fetch(self):
        self.new()
        n = len(self.ep()["lines"])
        st = lambda *a: {r["line"]: r["status"] for r in json.loads(cli("lines", self.root, "--json", *a).stdout)}
        self.assertEqual(set(st().values()), {"missing"})
        clip = Path(self.td.name) / "c.mp3"
        make_clip(clip, tone=0.5)
        r = cli("fetch", self.root, f"1={clip}", f"2={clip}")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([st()[1], st()[2], st()[3]], ["ok", "ok", "missing"])
        self.assertEqual(sorted(st("--changed")), list(range(3, n + 1)))
        man = json.loads((self.root / "audio/manifest.json").read_text())
        self.assertEqual(set(man), {"01", "02"})
        self.assertEqual(man["01"]["src"], str(clip))
        cli("set", self.root, 'lines[0].text="Edited text."')
        self.assertEqual(st()[1], "stale")
        self.assertEqual(st()[2], "ok")
        self.assertIn("stale", cli("lines", self.root).stdout)

    @unittest.skipUnless(HAVE_FF, "ffmpeg missing")
    def test_fetch_rejections(self):
        self.new()
        r = cli("fetch", self.root, "1=ftp://example.com/a.mp3")
        self.assertEqual(r.returncode, 2)
        self.assertIn("http(s)", r.stderr)
        txt = Path(self.td.name) / "a.mp3"
        txt.write_text("not audio at all")
        r = cli("fetch", self.root, f"1={txt}")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not an audio file", r.stderr)
        self.assertEqual(list((self.root / "audio").glob("01.*")), [])
        self.assertEqual(cli("fetch", self.root, "99=/x.mp3").returncode, 2)
        self.assertEqual(cli("fetch", self.root, f"1={self.td.name}/missing.mp3").returncode, 2)
        self.assertEqual(cli("fetch", self.root, "file:///etc/passwd").returncode, 2)

    def test_fetch_replaces_old_clip_extension(self):
        if not HAVE_FF:
            self.skipTest("ffmpeg missing")
        self.new()
        a, b = Path(self.td.name) / "a.wav", Path(self.td.name) / "b.mp3"
        make_clip(a, tone=0.4)
        make_clip(b, tone=0.4)
        cli("fetch", self.root, f"1={a}")
        cli("fetch", self.root, f"1={b}")
        self.assertEqual([p.name for p in (self.root / "audio").glob("01.*")], ["01.mp3"])

    def test_bad_frames_arg_and_strip(self):
        self.assertEqual(cli("strip", self.root, "--from", "10", "--to", "5").returncode, 2)


    def test_set_refuses_typos_and_alias(self):
        self.new()
        before = (self.root / "episode.json").read_text()
        for assign in ("cast.jak.look.hat=beanie", "world.tim=golden", 'slug="../../evil"', "shot_rules.min_len=0"):
            r = cli("set", self.root, assign)
            self.assertEqual(r.returncode, 2, assign)
        self.assertEqual((self.root / "episode.json").read_text(), before)
        r = cli("set", self.root, 'line:2.text="Hi there."')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("lines[1].text (line 2)", r.stdout)
        self.assertEqual(self.ep()["lines"][1]["text"], "Hi there.")



if __name__ == "__main__":
    unittest.main()
