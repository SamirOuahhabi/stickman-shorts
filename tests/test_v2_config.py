import json
import tempfile
import unittest
from pathlib import Path

from helpers import cli, episode, make_clip, narrated, write_episode
from stickman_shorts import config


def errs(raw):
    return config.validate(raw)


class NarratorTests(unittest.TestCase):
    def test_valid_narrated(self):
        self.assertEqual(errs(narrated()), [])

    def test_narrator_is_reserved_cast_id(self):
        e = errs(narrated(cast=dict(narrator=dict(name="X"), ann=dict(name="Ann"))))
        self.assertTrue(any(x.startswith("cast.narrator:") and "reserved" in x for x in e), e)

    def test_cast_zero_only_with_narrator(self):
        ok = narrated(cast={}, lines=[dict(who="narrator", text="Hello town.")])
        self.assertEqual(errs(ok), [])
        no_nar = episode(cast={})
        self.assertTrue(any(x.startswith("cast:") for x in errs(no_nar)))
        self.assertTrue(any(x.startswith("cast:") for x in errs(narrated(cast={f"c{i}": {} for i in range(4)}))))

    def test_narrator_line_needs_narrator(self):
        raw = episode()
        raw["lines"][0]["who"] = "narrator"
        e = errs(raw)
        self.assertTrue(any(x.startswith("lines[0].who:") and "stickman set" in x for x in e), e)

    def test_narrator_object_and_voice(self):
        self.assertTrue(any(x.startswith("narrator:") for x in errs(narrated(narrator="x"))))
        self.assertTrue(any(x.startswith("narrator.voice:") for x in errs(narrated(narrator=dict(voice=dict(label="x"))))))
        self.assertTrue(any(x.startswith("narrator.color:") for x in errs(narrated(narrator=dict(color=1)))))

    def test_focus(self):
        raw = narrated()
        raw["lines"][0]["focus"] = "town"
        raw["lines"][2]["focus"] = "ann"
        self.assertEqual(errs(raw), [])
        raw["lines"][1]["focus"] = "town"  # ann's line
        self.assertTrue(any(x.startswith("lines[1].focus:") and "narrator" in x for x in errs(raw)))
        raw["lines"][1].pop("focus")
        raw["lines"][0]["focus"] = "nobody"
        self.assertTrue(any(x.startswith("lines[0].focus:") for x in errs(raw)))

    def test_resolve_defaults(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = config.resolve(td, narrated(seed=10))
        self.assertEqual(cfg["narrator"]["name"], "Narrator")
        self.assertEqual(cfg["captions"]["colors"]["narrator"], "#ffffff")
        self.assertEqual(cfg["crowd"], dict(count=14, spread="street", looks="mixed", seed=11))
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(config.resolve(td, episode())["narrator"])

    def test_caption_colour_narrator_only_with_narrator(self):
        self.assertEqual(errs(narrated(captions=dict(colors=dict(narrator="#ff0000")))), [])
        self.assertTrue(errs(episode(captions=dict(colors=dict(narrator="#ff0000")))))


class CrowdWorldConfigTests(unittest.TestCase):
    def test_crowd_fields(self):
        for bad, key in (({"count": 31}, "count"), ({"count": -1}, "count"), ({"count": 2.5}, "count"), ({"spread": "moon"}, "spread"),
                         ({"looks": "nope"}, "looks"), ({"looks": []}, "looks"), ({"seed": "x"}, "seed"), ({"zzz": 1}, "zzz")):
            e = errs(narrated(world=dict(crowd=bad)))
            self.assertTrue(any(x.startswith(f"world.crowd.{key}:") for x in e), (bad, e))
        for ok in ({"count": 0}, {"count": 30, "spread": "around"}, {"looks": "teal-hoodie"}, {"looks": ["teal-hoodie", "red-coat-bun"]}):
            self.assertEqual(errs(narrated(world=dict(crowd=ok))), [], ok)

    def test_landmark_kinds(self):
        for kind in ("bank", "factory"):
            self.assertEqual(errs(narrated(world=dict(landmarks=dict(left=dict(kind=kind, label="X"))))), [])

    def test_crowd_beats(self):
        def e(b):
            return errs(narrated(beats=[dict(line=2, **b)]))
        self.assertEqual(e(dict(crowd="cheer", share=0.5)), [])
        self.assertEqual(e(dict(crowd="look", toward="ann")), [])
        self.assertTrue(any(".toward:" in x for x in e(dict(crowd="point"))))
        self.assertTrue(any(".toward:" in x and "unknown cast id" in x for x in e(dict(crowd="gather", toward="zed"))))
        self.assertTrue(any(".crowd:" in x for x in e(dict(crowd="dance"))))
        self.assertTrue(any(".share:" in x for x in e(dict(crowd="cheer", share=1.5))))
        self.assertTrue(any(".share:" in x for x in e(dict(gesture="nod", who="ann", share=0.5))))
        self.assertTrue(any(x.startswith("beats[0]:") for x in e(dict(crowd="cheer", gesture="nod", who="ann"))))

    def test_world_beats(self):
        self.assertEqual(errs(narrated(beats=[dict(line=1, world=dict(time="dusk"))])), [])
        self.assertTrue(any("beats[0].world.time:" in x for x in errs(narrated(beats=[dict(line=1, world=dict(time="night"))]))))
        self.assertTrue(any("beats[0].world:" in x for x in errs(narrated(beats=[dict(line=1, world="dusk")]))))


class CardConfigTests(unittest.TestCase):
    def test_valid_cards(self):
        cards = [dict(at="line:2", text="DAY 1", style="stamp"), dict(at=5, text="Y3", style="corner", dur=4),
                 dict(at="line:3+20%", style="counter", **{"from": 1000, "to": 12}, suffix=" workers", dur=2.5)]
        self.assertEqual(errs(narrated(cards=cards)), [])

    def test_field_errors(self):
        def e(c):
            return errs(narrated(cards=[c]))
        self.assertTrue(any("cards[0].style:" in x for x in e(dict(at=1, text="x", style="neon"))))
        self.assertTrue(any("cards[0].text:" in x for x in e(dict(at=1, style="stamp"))))
        self.assertTrue(any("cards[0].from:" in x for x in e(dict(at=1, style="counter", to=3))))
        self.assertTrue(any("cards[0].to:" in x for x in e(dict(at=1, style="counter", **{"from": 3, "to": "x"}))))
        self.assertTrue(any("cards[0].decimals:" in x for x in e(dict(at=1, style="counter", decimals=9, **{"from": 3, "to": 1}))))
        self.assertTrue(any("cards[0].suffix:" in x for x in e(dict(at=1, text="x", style="stamp", suffix="s"))))
        self.assertTrue(any("cards[0].at:" in x for x in e(dict(at="line:99", text="x", style="stamp"))))
        self.assertTrue(any("cards[0].pos:" in x for x in e(dict(at=1, text="x", style="stamp", pos="left"))))
        self.assertTrue(any("cards[0].dur:" in x for x in e(dict(at=1, text="x", style="stamp", dur=0))))
        self.assertTrue(any("cards[0].zzz:" in x for x in e(dict(at=1, text="x", style="stamp", zzz=1))))
        self.assertTrue(any(x.startswith("cards:") for x in errs(narrated(cards="x"))))

    def test_overlap_rule_numeric_cues(self):
        a, b = dict(at=1.0, text="A", style="stamp"), dict(at=2.0, text="B", style="banner")  # stamp lasts 1.8 s
        self.assertTrue(any("cards[1].at:" in x and "overlaps cards[0]" in x for x in errs(narrated(cards=[a, b]))))
        self.assertEqual(errs(narrated(cards=[a, dict(b, at=2.9)])), [])
        self.assertEqual(errs(narrated(cards=[a, dict(b, style="corner")])), [])  # a corner card may overlap
        self.assertEqual(errs(narrated(cards=[dict(a, style="corner"), b])), [])


class V2CliTests(unittest.TestCase):
    def test_new_narrator_crowd_then_plan(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "x"
            r = cli("new", root, "--narrator", "--crowd", 12)
            self.assertEqual(r.returncode, 0, r.stderr)
            e = json.loads((root / "episode.json").read_text())
            self.assertEqual(e["narrator"], {"name": "Narrator"})
            self.assertEqual(e["world"]["crowd"]["count"], 12)
            self.assertEqual(e["lines"][0]["who"], "narrator")
            rows = json.loads(cli("lines", root, "--json").stdout)
            self.assertEqual(rows[0]["who"], "narrator")
            clips = []
            for i in range(len(rows)):
                make_clip(Path(td) / f"c{i}.wav", tone=2.5)
                clips.append(f"{i + 1}={Path(td) / f'c{i}.wav'}")
            self.assertEqual(cli("fetch", root, *clips).returncode, 0)
            r = cli("plan", root)
            self.assertEqual(r.returncode, 0, r.stderr)
            sc = json.loads((root / "build" / "scene.json").read_text())
            self.assertEqual(len(sc["crowd"]), 12)
            self.assertEqual(sc["narrator"], {"name": "Narrator"})
            self.assertEqual(sc["world_keys"][0]["start"], 0)

    def test_new_narrator_voice_and_bad_crowd(self):
        with tempfile.TemporaryDirectory() as td:
            r = cli("new", Path(td) / "a", "--narrator-voice", "abc123")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads((Path(td) / "a" / "episode.json").read_text())["narrator"]["voice"]["voice_id"], "abc123")
            r = cli("new", Path(td) / "b", "--crowd", 99)
            self.assertEqual(r.returncode, 2)
            self.assertIn("world.crowd.count", r.stderr)
            self.assertIn("-> fix", r.stderr)

    def test_set_paths_for_v2(self):
        with tempfile.TemporaryDirectory() as td:
            root = write_episode(td, episode())
            self.assertEqual(cli("set", root, "world.crowd.count=5", "narrator.voice.voice_id=abc").returncode, 0)
            e = json.loads((root / "episode.json").read_text())
            self.assertEqual(e["world"]["crowd"]["count"], 5)
            self.assertEqual(e["narrator"], {"voice": {"voice_id": "abc"}})
            self.assertEqual(cli("set", root, "world.crowd.count=99").returncode, 2)

    def test_presets(self):
        w = json.loads(cli("presets", "worlds", "--json").stdout)
        self.assertTrue({"bank", "factory"} <= set(w["suburb"]["landmark_kinds"]))
        s = json.loads(cli("presets", "styles", "--json").stdout)
        self.assertEqual(set(s["cards"]), set(config.CARD_STYLES))
        self.assertIn("counter", cli("presets", "styles").stdout)


if __name__ == "__main__":
    unittest.main()
