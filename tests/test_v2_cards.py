import re
import tempfile
import unittest
from pathlib import Path

from helpers import build_v2, narrated, synth_timeline
from stickman_shorts import captions, config, plan
from stickman_shorts.config import CliError

COUNTER = dict(at="line:2", style="counter", suffix=" workers", dur=2.5, **{"from": 1000, "to": 12})


def ass_for(raw, durs=(3, 4, 3, 5)):
    with tempfile.TemporaryDirectory() as td:
        cfg = config.resolve(td, raw)
    lines, frames = synth_timeline(list(durs), [ln["who"] for ln in raw["lines"]])
    tl = dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env={})
    return captions.build(cfg, tl)[0], tl


def events(ass, style):
    return [m.groups() for m in (re.match(r"Dialogue: (\d+),([\d:.]+),([\d:.]+),(\w+),,0,0,0,,(.*)", ln) for ln in ass.splitlines()) if m and m.group(4) == style]


def cs(t):
    h, m, s = t.split(":")
    return round((int(h) * 3600 + int(m) * 60 + float(s)) * 100)


class CardAssTests(unittest.TestCase):
    CARDS = [dict(at="line:1", text="DAY 1", style="stamp"), dict(at="line:2", text="ONE BANK", style="banner"),
             dict(at="line:3", text="YEAR 3", style="corner", dur=4.0), dict(at="line:4", style="counter", **{"from": 10, "to": 500})]

    def test_styles_and_layer(self):
        ass, _ = ass_for(narrated(cards=self.CARDS))
        for st in ("CardStamp", "CardBanner", "CardCorner", "CardCounter"):
            self.assertEqual(len(re.findall(rf"^Style: {st},", ass, re.M)), 1, st)
            ev = events(ass, st)
            self.assertTrue(ev, st)
            self.assertTrue(all(e[0] == "2" for e in ev), st)  # Layer 2, captions are on 0
        self.assertTrue(all(e[0] == "0" for e in events(ass, "Cap")))

    def test_stamp_banner_corner_effects(self):
        ass, _ = ass_for(narrated(cards=self.CARDS))
        self.assertIn("\\frz-4\\fscx135\\fscy135\\t(0,120,\\fscx100\\fscy100)\\fad(0,200)", events(ass, "CardStamp")[0][4])
        self.assertIn("\\p1", events(ass, "CardBanner")[0][4])  # bar
        self.assertIn("\\move(", events(ass, "CardBanner")[1][4])
        self.assertIn("ONE BANK", events(ass, "CardBanner")[1][4])
        a, b = cs(events(ass, "CardCorner")[0][1]), cs(events(ass, "CardCorner")[0][2])
        self.assertAlmostEqual(b - a, 400, delta=2)

    def test_default_durations(self):
        ass, _ = ass_for(narrated(cards=[dict(at=1.0, text="A", style="stamp"), dict(at=5.0, text="B", style="corner")]))
        self.assertAlmostEqual(cs(events(ass, "CardStamp")[0][2]) - cs(events(ass, "CardStamp")[0][1]), 180, delta=2)
        self.assertAlmostEqual(cs(events(ass, "CardCorner")[0][2]) - cs(events(ass, "CardCorner")[0][1]), 350, delta=2)

    def test_counter_every_two_frames_monotonic(self):
        for frm, to, colour in ((1000, 12, "&H00" + "4A5AFF"), (12, 1000, "&H00" + "7AE06E"), (5, 5, "&H00FFFFFF")):
            ass, tl = ass_for(narrated(cards=[dict(COUNTER, **{"from": frm, "to": to})]))
            ev = events(ass, "CardCounter")
            self.assertEqual(len(ev), 30)  # 2.5 s at 24 fps, one event per 2 frames
            start = tl["lines"][1]["start"] - 3
            for i, e in enumerate(ev):
                self.assertEqual(cs(e[1]), round((start + 2 * i) / 24 * 100))
                if i:
                    self.assertEqual(cs(e[1]), cs(ev[i - 1][2]))  # no gaps, no overlaps
            vals = [int(re.search(r"\}([\d,]+) workers", e[4]).group(1).replace(",", "")) for e in ev]
            self.assertEqual((vals[0], vals[-1]), (frm, to))
            self.assertEqual(vals, sorted(vals, reverse=frm > to))
            if frm != to:
                self.assertLess(vals.index(to), 30 * 0.8)  # reaches the target at ~75 % of the duration and holds
            self.assertIn(colour, ev[-1][4])
            self.assertNotIn(colour, ev[0][4]) if frm != to else None

    def test_counter_decimals_prefix_separators(self):
        ass, _ = ass_for(narrated(cards=[dict(at=2.0, style="counter", prefix="$", decimals=1, dur=1.0, **{"from": 2500000, "to": 1234.5})]))
        ev = events(ass, "CardCounter")
        self.assertIn("$2,500,000.0", ev[0][4])
        self.assertIn("$1,234.5", ev[-1][4])

    def test_text_is_escaped_like_captions(self):
        ass, _ = ass_for(narrated(cards=[dict(at=1.0, text="A {\\b1} B", style="stamp")]))
        self.assertIn("A (/b1) B", events(ass, "CardStamp")[0][4])

    def test_overlap_rule_at_plan_time(self):
        for bad in ([dict(at="line:2", text="A", style="stamp"), dict(at="line:2+10%", text="B", style="banner")],
                    [dict(at="line:2", text="A", style="stamp"), dict(at="line:2+0.5s", style="counter", **{"from": 1, "to": 2})]):
            with self.assertRaises(CliError) as cm:
                ass_for(narrated(cards=bad))
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("-> move one: stickman set", str(cm.exception))
        ass_for(narrated(cards=[dict(at="line:2", text="A", style="stamp"), dict(at="line:2+10%", text="B", style="corner")]))  # corner may overlap

    def test_cards_clamped_to_video_length(self):
        ass, tl = ass_for(narrated(cards=[dict(at=14.0, text="LATE", style="stamp", dur=9)]))
        self.assertLessEqual(cs(events(ass, "CardStamp")[0][2]), round(tl["frames"] / 24 * 100))

    def test_no_cards_no_card_styles(self):
        ass, _ = ass_for(narrated())
        self.assertNotIn("Card", ass)


class NarratorCaptionTests(unittest.TestCase):
    def test_narrator_colour_default_and_override(self):
        ass, _ = ass_for(narrated())
        first = events(ass, "Cap")[0][4]
        self.assertIn("\\c&H00FFFFFF", first)  # narrator line 1, default white
        ass, _ = ass_for(narrated(captions=dict(colors=dict(narrator="#ff0000"))))
        self.assertIn("\\c&H000000FF", events(ass, "Cap")[0][4])  # ASS is BGR
        self.assertIn("&H64000000,1,0,0,0,100,100,", re.search(r"^Style: Cap,.*", ass, re.M).group(0))  # italic off


class MuxOnlyTests(unittest.TestCase):
    def test_cards_do_not_change_scene_json(self):
        with tempfile.TemporaryDirectory() as td:
            outs = []
            for i, cards in enumerate(([], [dict(at="line:2", text="DAY 1", style="stamp"), COUNTER | dict(at="line:4")])):
                raw = narrated(cards=cards)
                root = Path(td) / f"e{i}"
                cfg = config.resolve(root, raw)
                lines, frames = synth_timeline([3, 4, 3, 5], [ln["who"] for ln in raw["lines"]])
                tl = dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env={c: [0.0] * frames for c in raw["cast"]})
                plan.run(cfg, tl)
                outs.append(((root / "build" / "scene.json").read_text().replace(str(root), "R"), (root / "build" / "captions.ass").read_text()))
            self.assertEqual(outs[0][0], outs[1][0])
            self.assertNotEqual(outs[0][1], outs[1][1])
            self.assertNotIn("card", outs[1][0].lower())


if __name__ == "__main__":
    unittest.main()
