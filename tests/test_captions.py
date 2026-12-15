import re
import tempfile
import unittest

from helpers import episode
from stickman_shorts import captions, config


def cfg_for(**over):
    with tempfile.TemporaryDirectory() as td:
        return config.resolve(td, episode(**over))


TL = dict(fps=24, frames=400, duration=16.6, env={}, lines=[
    dict(index=1, who="ann", text="Honestly, Jake, I really don't get it at all. Why is that so radical?", start=14, end=200),
    dict(index=2, who="bob", text="It's not radical.", start=210, end=260)])


class CaptionTests(unittest.TestCase):
    def test_directions_stripped_in_timeline_text(self):
        from stickman_shorts.audio import strip_directions
        self.assertEqual(strip_directions("[sad]  Hi   [pause] there"), "Hi there")

    def test_chunk_limits(self):
        text = "Honestly, Jake, I really don't get it at all, supercalifragilistic and so forth and on and on"
        for mw, mc in ((4, 20), (2, 12), (6, 30)):
            for c in captions.chunks(text, mw, mc):
                self.assertLessEqual(len(c.split()), mw, c)
                if len(c.split()) > 1:
                    self.assertLessEqual(len(c), mc, c)

    def test_chunk_times(self):
        cap = cfg_for()["captions"]
        for ln in TL["lines"]:
            ch = captions.timed_chunks(ln, cap, 24)
            self.assertGreaterEqual(len(ch), 1)
            prev = ln["start"] / 24
            for text, a, b in ch:
                self.assertGreaterEqual(a, prev - 1e-9)
                self.assertGreater(b, a)
                prev = b
            self.assertGreaterEqual(ch[0][1], ln["start"] / 24 - 1e-9)
            self.assertLessEqual(ch[-1][2], ln["end"] / 24 + 1e-9)

    def test_uppercase_toggle(self):
        cfg = cfg_for(captions=dict(uppercase=False))
        self.assertTrue(any(c != c.upper() for c, _, _ in captions.timed_chunks(TL["lines"][1], cfg["captions"], 24)))

    def test_ass_structure(self):
        cfg = cfg_for()
        ass, warn = captions.build(cfg, TL)
        self.assertIn("[Script Info]", ass)
        self.assertIn("PlayResX: 1080", ass)
        self.assertIn("[V4+ Styles]", ass)
        self.assertRegex(ass, r"Style: Cap,")
        self.assertIn("[Events]", ass)
        ev = [l for l in ass.splitlines() if l.startswith("Dialogue:")]
        fmt = 10
        for l in ev:
            self.assertEqual(len(l.split(",", fmt - 1)), fmt)
            self.assertRegex(l, r"Dialogue: \d,\d:\d\d:\d\d\.\d\d,\d:\d\d:\d\d\.\d\d,")
        self.assertTrue(any(",Cap," in l for l in ev))
        self.assertEqual(warn, [])

    def test_title_event_toggle(self):
        on, _ = captions.build(cfg_for(), TL)
        off, _ = captions.build(cfg_for(captions=dict(title=False)), TL)
        self.assertEqual(len(re.findall(r",Title,", on)), 1)
        self.assertEqual(len(re.findall(r",Title,", off)), 0)
        self.assertIn("TEST", on.upper())

    def test_speaker_colors(self):
        ass, _ = captions.build(cfg_for(captions=dict(colors=dict(ann="#ff0000"))), TL)
        self.assertIn("\\c&H000000FF", ass)  # BGR

    def test_karaoke_and_clean_styles(self):
        for st in ("clean", "karaoke"):
            ass, _ = captions.build(cfg_for(captions=dict(style=st)), TL)
            self.assertIn("Dialogue:", ass)

    def test_short_chunk_warning(self):
        tl = dict(TL, lines=[dict(index=1, who="ann", text="Hi there friend ok.", start=10, end=14)])
        _, warn = captions.build(cfg_for(), tl)
        self.assertTrue(warn)

    def test_ts_format(self):
        self.assertEqual(captions.ts(3725.5), "1:02:05.50")


if __name__ == "__main__":
    unittest.main()
