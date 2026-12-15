import json
import shutil
import tempfile
import unittest
import wave
from pathlib import Path

from helpers import cli, episode, make_clip, write_episode
from stickman_shorts import audio, config

HAVE_FF = shutil.which("ffmpeg") is not None


@unittest.skipUnless(HAVE_FF, "ffmpeg missing")
class AudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        raw = episode()
        raw["lines"][0]["gap_after"] = 1.5
        raw["lines"].append(dict(who="ann", text="Bye."))
        cls.root = write_episode(Path(cls.td.name) / "ep", raw)
        (cls.root / "audio").mkdir()
        make_clip(cls.root / "audio/01.wav", tone=1.5, lead=0.4, tail=0.4)
        make_clip(cls.root / "audio/02.wav", tone=1.0, lead=0.3, tail=0.5, freq=330)
        make_clip(cls.root / "audio/03.wav", tone=0.8, lead=0.0, tail=0.2, freq=440)
        cls.cfg = config.resolve(cls.root)
        cls.tl = audio.prep(cls.cfg)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_trim_removes_silence(self):
        for ln, tone in zip(self.tl["lines"], (1.5, 1.0, 0.8)):
            self.assertAlmostEqual((ln["end"] - ln["start"]) / 24, tone, delta=0.12)

    def test_lead_gaps_tail_frames(self):
        L = self.tl["lines"]
        self.assertAlmostEqual(L[0]["start"], 0.6 * 24, delta=1)
        self.assertAlmostEqual(L[1]["start"] - L[0]["end"], 1.5 * 24, delta=2)  # gap_after override
        self.assertAlmostEqual(L[2]["start"] - L[1]["end"], 0.35 * 24, delta=2)  # default gap
        self.assertAlmostEqual(self.tl["frames"] - L[2]["end"], 1.2 * 24, delta=2)  # tail replaces final gap
        self.assertEqual(self.tl["duration"], round(self.tl["frames"] / 24, 2))

    def test_wav_format_and_length(self):
        with wave.open(str(self.cfg["paths"]["wav"])) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (1, 2, 24000))
            self.assertAlmostEqual(w.getnframes() / 24000, self.tl["frames"] / 24, delta=0.05)

    def test_envelopes(self):
        env, L = self.tl["env"], self.tl["lines"]
        for e in env.values():
            self.assertEqual(len(e), self.tl["frames"])
            self.assertTrue(all(0 <= v <= 1 for v in e))
        self.assertTrue(all(v == 0 for v in env["bob"][:L[1]["start"]]))
        # ann is silent between her line 1 and bob's line (1.5 s gap): decays to 0 well before bob starts
        self.assertTrue(all(v == 0 for v in env["ann"][L[0]["end"] + 30:L[1]["start"]]))
        self.assertGreater(max(env["ann"][L[0]["start"]:L[0]["end"]]), 0.5)
        self.assertEqual(self.tl["lines"][0]["text"], "Hello there, Bob.")  # direction stripped

    def test_timeline_json_written(self):
        on_disk = json.loads(self.cfg["paths"]["timeline"].read_text())
        self.assertEqual(on_disk["frames"], self.tl["frames"])
        self.assertEqual(set(on_disk), {"fps", "frames", "duration", "lines", "env"})

    def test_smooth_attack_release(self):
        s = audio.smooth([1, 0])
        self.assertAlmostEqual(s[0], 0.6)
        self.assertAlmostEqual(s[1], 0.6 * 0.7)

    def test_missing_clips_cli_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            root = write_episode(Path(td) / "e", episode(lines=[dict(who="ann", text="a"), dict(who="bob", text="b"), dict(who="ann", text="c")]))
            (root / "audio").mkdir()
            make_clip(root / "audio/02.wav", tone=0.5)
            r = cli("prep", root)
            self.assertEqual(r.returncode, 2)
            self.assertIn("missing audio for lines 1, 3", r.stderr)
            self.assertIn("stickman lines", r.stderr)

    def test_silent_clip_is_runtime_error(self):
        with tempfile.TemporaryDirectory() as td:
            root = write_episode(Path(td) / "e", episode(lines=[dict(who="ann", text="a")]))
            (root / "audio").mkdir()
            from helpers import ff
            ff("-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "1", str(root / "audio/01.wav"))
            r = cli("prep", root)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("silent or empty", r.stderr)


if __name__ == "__main__":
    unittest.main()
