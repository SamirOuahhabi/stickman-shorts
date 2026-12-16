import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import cli, episode, make_clip, make_frames, record_frames, write_episode

OK = shutil.which("ffmpeg") and shutil.which("ffprobe")


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,nb_frames:format=duration",
                        "-of", "json", str(path)], capture_output=True, text=True)
    return json.loads(r.stdout)


@unittest.skipUnless(OK, "ffmpeg/ffprobe missing")
class MuxTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = write_episode(Path(self.td.name) / "ep", episode(audio=dict(ambience="park")))
        (self.root / "audio").mkdir()
        make_clip(self.root / "audio/01.wav", tone=1.0)
        make_clip(self.root / "audio/02.wav", tone=1.2, freq=330)

    def prep_plan(self):
        for c in ("prep", "plan"):
            r = cli(c, self.root)
            self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads((self.root / "build/timeline.json").read_text())

    def test_prep_plan_mux(self):
        tl = self.prep_plan()
        self.assertTrue((self.root / "build/scene.json").exists() and (self.root / "build/captions.ass").exists())
        make_frames(self.root / "build/frames", tl["frames"])
        record_frames(self.root)
        r = cli("mux", self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        mp4 = self.root / "out/test-ep.mp4"
        self.assertTrue(mp4.exists())
        info = probe(mp4)
        kinds = [s["codec_type"] for s in info["streams"]]
        self.assertEqual(sorted(kinds), ["audio", "video"])
        self.assertAlmostEqual(float(info["format"]["duration"]), tl["frames"] / 24, delta=0.15)
        self.assertEqual(int(next(s for s in info["streams"] if s["codec_type"] == "video")["nb_frames"]), tl["frames"])

    def test_mux_refuses_missing_frames(self):
        tl = self.prep_plan()
        make_frames(self.root / "build/frames", tl["frames"] - 5)
        r = cli("mux", self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not rendered", r.stderr)
        self.assertIn("stickman render", r.stderr)
        self.assertFalse((self.root / "out/test-ep.mp4").exists())

    def test_mux_runs_stale_steps_itself(self):
        tl = self.prep_plan()
        make_frames(self.root / "build/frames", tl["frames"])
        record_frames(self.root)
        (self.root / "build/timeline.json").unlink()
        (self.root / "build/scene.json").unlink()
        r = cli("mux", self.root)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_street_and_none_ambience(self):
        tl = self.prep_plan()
        make_frames(self.root / "build/frames", tl["frames"])
        record_frames(self.root)
        for amb in ("street", "none"):
            cli("set", self.root, f"audio.ambience={amb}")
            r = cli("mux", self.root)
            self.assertEqual(r.returncode, 0, f"{amb}: {r.stderr}")


    def test_mux_refuses_stale_frames(self):
        tl = self.prep_plan()
        make_frames(self.root / "build/frames", tl["frames"])
        (self.root / "build/frames/.scene_sha").write_text(json.dumps(dict(sha="0" * 40)))
        r = cli("mux", self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no render record", r.stderr)
        self.assertIn("stickman render", r.stderr)
        self.assertFalse((self.root / "out/test-ep.mp4").exists())

    def test_mux_accepts_matching_marker_and_draft_name(self):
        import hashlib
        tl = self.prep_plan()
        make_frames(self.root / "build/frames", tl["frames"])
        sha = hashlib.sha1((self.root / "build/scene.json").read_bytes()).hexdigest()
        (self.root / "build/frames/.scene_sha").write_text(json.dumps(dict(sha=sha)))
        self.assertEqual(cli("mux", self.root).returncode, 0)
        # final-scene frames must not be shipped as a draft (the draft scene.json differs)
        r = cli("mux", self.root, "--draft")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertFalse((self.root / "out/test-ep_draft.mp4").exists())

    def test_draft_mux_writes_draft_file(self):
        tl = self.prep_plan()
        make_frames(self.root / "build/frames", tl["frames"])
        r = cli("mux", self.root, "--draft")  # frames nothing recorded: refused
        self.assertEqual(r.returncode, 1)
        self.assertIn("no render record", r.stderr)
        record_frames(self.root, draft=True)
        r = cli("mux", self.root, "--draft")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.root / "out/test-ep_draft.mp4").exists())
        self.assertFalse((self.root / "out/test-ep.mp4").exists())



    def test_mux_refuses_after_an_edit_that_changes_frames(self):
        tl = self.prep_plan()
        make_frames(self.root / "build/frames", tl["frames"])
        record_frames(self.root)
        self.assertEqual(cli("mux", self.root).returncode, 0)
        cli("set", self.root, "audio.ambience=none")  # audio only: frames still valid
        self.assertEqual(cli("mux", self.root).returncode, 0)
        cli("set", self.root, "cast.ann.look.top_color=#aa3333")  # a look change: every segment stale
        r = cli("mux", self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("stale or incomplete", r.stderr)
        self.assertIn("stickman render", r.stderr)

    def test_mux_refuses_truncated_frame(self):
        tl = self.prep_plan()
        make_frames(self.root / "build/frames", tl["frames"])
        f = self.root / "build/frames/f_0007.png"
        f.write_bytes(f.read_bytes()[:40])
        (self.root / "build/frames/f_0008.png").write_bytes(b"")
        r = cli("mux", self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("bad frames: 7, 8", r.stderr)
        self.assertIn("--frames 7-8", r.stderr)
        self.assertFalse((self.root / "out/test-ep.mp4").exists())

if __name__ == "__main__":
    unittest.main()
