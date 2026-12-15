import json
import math
import re
import tempfile
import unittest
from pathlib import Path

from helpers import build_v2, cli, episode, narrated, write_episode
from stickman_shorts import captions, config, plan
from test_v2_cards import ass_for, cs, events
from stickman_shorts.config import CliError


def y_of(ev):
    return int(re.search(r"\\pos\(\d+,(\d+)\)|\\move\(-?\d+,(\d+),", ev[4]).group(1) or re.search(r"\\move\(-?\d+,(\d+),", ev[4]).group(1))


class LooksNoHang(unittest.TestCase):
    def test_list_looks_terminate(self):
        sc = build_v2(narrated(world=dict(crowd=dict(count=6, looks=["teal-hoodie", "red-coat-bun", "teal-hoodie"]))))[0]
        self.assertEqual([m["look"]["top"] for m in sc["crowd"]], ["hoodie", "coat", "hoodie"] * 2)
        sc = build_v2(narrated(world=dict(crowd=dict(count=6, looks=["teal-hoodie"]))))[0]
        self.assertEqual(len(sc["crowd"]), 6)
        sc = build_v2(narrated(world=dict(crowd=dict(count=6, looks="teal-hoodie"))))[0]
        self.assertEqual(len(sc["crowd"]), 6)


class CardLayoutTests(unittest.TestCase):
    CARDS = [dict(at=4.0, text="DAY 1", style="stamp"), dict(at=7.0, text="BANNER", style="banner"),
             dict(at=7.0, text="YEAR 3", style="corner"), dict(at=10.0, style="counter", **{"from": 1, "to": 5})]

    def test_top_band_positions(self):
        ass, _ = ass_for(narrated(cards=self.CARDS), durs=(6, 6, 6, 6))
        H = 1920
        self.assertEqual(y_of(events(ass, "CardStamp")[0]), round(H * 0.12))
        self.assertEqual(y_of(events(ass, "CardCounter")[0]), round(H * 0.12))
        self.assertEqual(y_of(events(ass, "CardBanner")[1]), round(H * 0.14))
        self.assertEqual(y_of(events(ass, "CardCorner")[0]), round(H * 0.03))
        cap_top = H - 600 - 2 * 74  # captions: lower third
        self.assertLess(round(H * 0.14) + 128, cap_top)

    def test_pos_overrides(self):
        ass, _ = ass_for(narrated(cards=[dict(at=4.0, text="X", style="stamp", pos="center")]), durs=(6, 6, 6, 6))
        self.assertEqual(y_of(events(ass, "CardStamp")[0]), round(1920 * 0.38))

    def test_counter_no_wrap_and_fit(self):
        card = dict(at=4.0, style="counter", suffix=" dollars", **{"from": 48210, "to": 12})
        ass, _ = ass_for(narrated(cards=[card]), durs=(6, 6, 6, 6))
        ev = events(ass, "CardCounter")
        sizes = {re.search(r"\\fs(\d+)", e[4]).group(1) for e in ev}
        self.assertEqual(len(sizes), 1)  # constant size: no jitter as digits change
        fs = int(sizes.pop())
        self.assertLessEqual(fs * 0.58 * len("48,210 dollars"), 0.9 * 1080 + 10)
        self.assertLess(fs, 170)
        self.assertTrue(all("\\q2" in e[4] for e in ev))

    def test_stamp_and_banner_fit(self):
        ass, _ = ass_for(narrated(cards=[dict(at=4.0, text="A VERY LONG STAMP TEXT HERE", style="stamp"),
                                         dict(at=8.0, text="A VERY LONG BANNER TEXT THAT KEEPS GOING AND GOING", style="banner")]), durs=(6, 6, 6, 6))
        st = events(ass, "CardStamp")[0][4]
        self.assertIn("\\q2", st)
        self.assertLessEqual(int(re.search(r"\\fs(\d+)", st).group(1)) * 0.58 * 27 * 1.35, 0.9 * 1080 + 2)
        bar, text = events(ass, "CardBanner")
        fs = int(re.search(r"\\fs(\d+)", text[4]).group(1))
        self.assertLess(fs, 64)
        self.assertIn(f"{fs * 2}", bar[4])  # bar height follows the fitted size

    def test_negative_counter_sign_before_prefix(self):
        c = dict(prefix="$", decimals=2)
        self.assertEqual(captions.fmt_counter(c, -1000.5), "-$1,000.50")
        self.assertEqual(captions.fmt_counter(c, -0.001), "$0.00")
        self.assertEqual(captions.fmt_counter(dict(suffix="%"), 1234.4), "1,234%")

    def test_card_past_end_errors(self):
        with self.assertRaises(CliError) as cm:
            ass_for(narrated(cards=[dict(at=900, text="LATE", style="stamp")]))
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("cards[0] starts after the end", str(cm.exception))
        self.assertIn("'cards[0].at=<cue>'", str(cm.exception))


class TitleVsCardTests(unittest.TestCase):
    def title_end(self, cards):
        ass, tl = None, None
        raw = narrated(cards=cards)
        with tempfile.TemporaryDirectory() as td:
            cfg = config.resolve(td, raw)
        from helpers import synth_timeline
        lines, frames = synth_timeline([3, 4, 3, 5], [ln["who"] for ln in raw["lines"]])
        ass, warn = captions.build(cfg, dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env={}))
        t = events(ass, "Title")
        return (cs(t[0][2]) / 100 if t else None), warn

    def test_default_title_3_2(self):
        self.assertEqual(self.title_end([])[0], 3.2)

    def test_card_shortens_title(self):
        end, warn = self.title_end([dict(at=2.0, text="$1 PER LIE", style="stamp")])
        self.assertAlmostEqual(end, 1.9, places=2)
        self.assertTrue(any("title ends at 1.9s" in w for w in warn), warn)

    def test_corner_does_not_shorten_title(self):
        self.assertEqual(self.title_end([dict(at=2.0, text="Y", style="corner")])[0], 3.2)

    def test_title_skipped_when_too_short(self):
        end, warn = self.title_end([dict(at=0.5, text="HOOK", style="stamp")])
        self.assertIsNone(end)
        self.assertTrue(any("title skipped" in w for w in warn), warn)

    def test_card_after_title_leaves_it(self):
        self.assertEqual(self.title_end([dict(at=3.5, text="X", style="stamp")])[0], 3.2)


class PlanWarningTests(unittest.TestCase):
    def test_warnings_have_fix(self):
        _, _, _, w = build_v2(narrated(beats=[dict(line=2, span=[0, 0.1], crowd="scatter")]), durs=(2, 3, 2, 2))
        self.assertTrue(any("span extended" in x and "-> give the beat more of the line" in x for x in w), w)
        _, _, _, w = build_v2(narrated(beats=[dict(line=2, crowd="return")]))
        self.assertTrue(any("everyone is already home" in x and "-> add a scatter" in x for x in w), w)
        _, _, _, w = build_v2(narrated(beats=[dict(line=2, span=[0, 1], crowd="scatter"), dict(line=4, crowd="cheer")]), durs=(2, 12, 2, 4))
        self.assertTrue(any("everyone has already left" in x and "-> add a return" in x for x in w), w)
        _, _, _, w = build_v2(narrated(beats=[dict(line=2, crowd="cheer", share=0)]))
        self.assertTrue(any("share is 0" in x for x in w), w)

    def test_gather_never_in_corridor(self):
        for seed in range(30):
            sc, *_ = build_v2(narrated(seed=seed, beats=[dict(line=2, span=[0, 1], crowd="gather", toward="ann")],
                                       world=dict(crowd=dict(count=30))), durs=(2, 30, 2, 2))
            cx = sum(c["x"] for c in sc["cast"]) / 2
            for x, y in sc["crowd_actions"][0]["targets"].values():
                self.assertFalse(y < 0.5 and abs(x - cx) < 3.5, (seed, x, y))

    def test_centroid_ignores_extras_past_13_5(self):
        crowd = [dict(id="a", x=0.0, y=4.0), dict(id="b", x=15.0, y=4.0)]
        sc, *_ = build_v2(narrated(lines=[dict(who="narrator", text="Hi there.", focus="crowd")] * 4), durs=(4, 4, 4, 4))
        self.assertTrue(all(abs(s["look"][0]) <= 13.5 for s in sc["shots"] if s["type"] == "crowd"))
        src = Path(plan.__file__).read_text()
        self.assertIn("<= 13.5", src)


class NitTests(unittest.TestCase):
    def test_narrator_flag_does_not_swallow_dir(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "ep1"
            r = cli("new", "--narrator", root)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue((root / "episode.json").exists())
            r = cli("new", Path(td) / "ep2", "--narrator-voice", "abc")
            e = json.loads((Path(td) / "ep2" / "episode.json").read_text())
            self.assertEqual((e["narrator"]["voice"]["voice_id"], e["lines"][0]["who"]), ("abc", "narrator"))

    def test_narrator_cast_error_not_duplicated(self):
        e = config.validate(narrated(cast=dict(narrator={}), lines=[dict(who="zz", text="Hi there.")]))
        msg = next(x for x in e if x.startswith("lines[0].who"))
        self.assertNotIn("narrator, narrator", msg)

    def test_crowd_ids_reserved(self):
        e = config.validate(narrated(cast=dict(x01={}), lines=[dict(who="x01", text="Hi there.")]))
        self.assertTrue(any(x.startswith("cast.x01:") and "reserved" in x for x in e), e)
        self.assertEqual(config.validate(narrated(cast=dict(x1={}, xavier={}), lines=[dict(who="x1", text="Hi there.")])), [])

    def test_set_index_error_says_count(self):
        with tempfile.TemporaryDirectory() as td:
            root = write_episode(td, episode(cards=[dict(at=1, text="A", style="stamp")]))
            r = cli("set", root, "cards[3].text=hi")
            self.assertEqual(r.returncode, 2)
            self.assertIn("has 1 entries", r.stderr)


if __name__ == "__main__":
    unittest.main()
