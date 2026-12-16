"""Unit A2: render manifest, animatic timing and assembly, and Blender smoke tests for `resolve` and `still` (skipped without blender)."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import cli, episode, make_clip, make_frames, record_frames, write_episode
from stickman_shorts import __version__, animatic, config, manifest, plan

FF = shutil.which("ffmpeg") and shutil.which("ffprobe")
BLENDER = shutil.which("blender") and FF


def make_episode(td, **over):
    root = write_episode(Path(td) / "ep", episode(audio=dict(ambience="none"), **over))
    (root / "audio").mkdir()
    make_clip(root / "audio/01.wav", tone=1.0)
    make_clip(root / "audio/02.wav", tone=6.0, freq=330)
    for c in ("prep", "plan"):
        r = cli(c, root)
        assert r.returncode == 0, r.stderr
    return root


class AnimaticMathTests(unittest.TestCase):
    def shots(self, lens):
        out, a = [], 0
        for i, n in enumerate(lens):
            out.append(dict(id=f"S{i}", start=a, end=a + n - 1))
            a += n
        return out, a

    def test_holds_tile_the_video(self):
        for lens in ([48], [24, 100, 7, 300], [95, 96, 97, 97, 1000], [30, 30, 30]):
            shots, total = self.shots(lens)
            segs = animatic.segments(shots, 24)
            self.assertEqual(sum(s["end"] - s["start"] for s in segs), total, lens)
            self.assertEqual(segs[0]["start"], 0)
            self.assertTrue(all(a["end"] == b["start"] for a, b in zip(segs, segs[1:])))
            self.assertTrue(all(s["start"] <= s["still"] < s["end"] for s in segs))

    def test_short_shot_is_one_still_at_the_stills_frame(self):
        shots, _ = self.shots([60])
        (sg,) = animatic.segments(shots, 24)
        self.assertEqual(sg["still"], 0 + int(0.6 * (59 - 0)))  # what `stickman stills` renders

    def test_long_shot_gets_a_still_every_4_s(self):
        shots, _ = self.shots([24 * 10])
        segs = animatic.segments(shots, 24)
        self.assertEqual([s["start"] for s in segs], [0, 96, 192])  # 4 s steps; the 2 s rest is its own still
        shots, _ = self.shots([24 * 4 + 12])  # a 0.5 s remainder joins the previous step
        self.assertEqual(len(animatic.segments(shots, 24)), 1)

    def test_concat_list_repeats_last_file_and_sums_to_duration(self):
        segs = [dict(still=0, start=0, end=24), dict(still=30, start=24, end=72)]
        txt = animatic.concat_list(segs, 24, ["a.png", "b.png"]).splitlines()
        self.assertEqual(txt, ["file 'a.png'", "duration 1.000000", "file 'b.png'", "duration 2.000000", "file 'b.png'"])


@unittest.skipUnless(FF, "ffmpeg missing")
class AnimaticAssembleTests(unittest.TestCase):
    def test_assemble_with_ids_matches_timeline_duration(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_episode(td)
            cfg = config.resolve(root)
            tl = json.loads(cfg["paths"]["timeline"].read_text())
            scene = json.loads(cfg["paths"]["scene"].read_text())
            segs = animatic.segments(scene["shots"], tl["fps"])
            d = cfg["paths"]["build"] / "animatic"
            make_frames(d, len(segs), "270x480")
            names = [f"animatic/f_{i:04d}.png" for i in range(len(segs))]
            out = animatic.assemble(cfg, tl, segs, names, root / "out" / "a.mp4", ids=True)
            r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)], capture_output=True, text=True)
            self.assertAlmostEqual(float(r.stdout), tl["frames"] / tl["fps"], delta=0.15)
            ass = (cfg["paths"]["build"] / "animatic.ass").read_text()
            self.assertIn("Style: Ids,", ass)
            self.assertRegex(ass, r"Ids,,0,0,0,,L01  00:01\.0")
            self.assertIn("Style: Title,", ass)  # the plan's captions are kept
            self.assertNotIn("Ids,", cfg["paths"]["ass"].read_text())  # captions.ass itself is untouched


@unittest.skipUnless(FF, "ffmpeg missing")
class ManifestTests(unittest.TestCase):
    def test_manifest_fields(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_episode(Path(td).resolve(), world=dict(sets=dict(hall=dict(use="teleporter_hall"))),
                                blocking=[dict(at="line:1", place=dict(ann="hall.booth_inside"), effect="teleport_in", on="ann", dur=0.5)])
            cfg = config.resolve(root)
            scene = json.loads(cfg["paths"]["scene"].read_text())
            p = manifest.write(cfg, scene, "render")
            m = json.loads(p.read_text())
            self.assertEqual(p, root / "build" / "render_manifest.json")
            self.assertEqual(m["engine"]["version"], __version__)
            self.assertIn("commit", m["engine"])
            self.assertIn("dirty", m["engine"])
            for k in ("blender", "ffmpeg", "gpu"):
                self.assertIsInstance(m[k], str)
            ids = {a["id"]: a["version"] for a in m["assets"]}
            self.assertEqual({"street", "teleporter_hall", "teleport_in", "landmark_hospital"} - set(ids), set())
            self.assertTrue(all(isinstance(v, int) for v in ids.values()))
            self.assertEqual(sorted(m["inputs"]["audio"]), ["audio/01.wav", "audio/02.wav"])
            import hashlib
            self.assertEqual(m["inputs"]["audio"]["audio/01.wav"], hashlib.sha256((root / "audio/01.wav").read_bytes()).hexdigest())
            self.assertEqual(m["inputs"]["fonts"][0]["family"], "Liberation Sans")
            self.assertIn("resolved", m["inputs"]["fonts"][0])
            self.assertEqual(m["inputs"]["ambience"]["preset"], "none")
            self.assertEqual(m["scene_sha256"], hashlib.sha256(cfg["paths"]["scene"].read_bytes()).hexdigest())
            self.assertEqual(m["profile"], dict(name="final", width=1080, height=1920, fps=24, samples=24, dof=True))
            self.assertEqual(m["stage"], "render")

    def test_mux_writes_the_manifest_too(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_episode(td)
            tl = json.loads((root / "build/timeline.json").read_text())
            make_frames(root / "build/frames", tl["frames"])
            record_frames(root)
            r = cli("mux", root)
            self.assertEqual(r.returncode, 0, r.stderr)
            m = json.loads((root / "build/render_manifest.json").read_text())
            self.assertEqual((m["stage"], m["profile"]["name"]), ("mux", "final"))


@unittest.skipUnless(BLENDER, "blender/ffmpeg not on PATH")
class BlenderCliSmoke(unittest.TestCase):
    def test_resolve_writes_boxes(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_episode(td, shots=[dict(at=0, type="wide"), dict(at="line:1", type="cu", on="ann"), dict(at="line:2", type="cu", on="bob")])
            r = cli("resolve", root)
            self.assertEqual(r.returncode, 0, r.stdout[-800:] + r.stderr[-800:])
            d = json.loads((root / "build/resolved.json").read_text())
            scene = json.loads((root / "build/scene.json").read_text())
            self.assertEqual([s["id"] for s in d["shots"]], [s["id"] for s in scene["shots"]])
            sh = next(s for s in d["shots"] if s["type"] == "cu")
            frames = [x["frame"] for x in sh["samples"]]
            self.assertEqual((frames[0], frames[-1]), (sh["start"], sh["end"]))
            self.assertTrue(all(b - a <= 6 for a, b in zip(frames, frames[1:])))
            row = sh["samples"][0]["cast"][sh["on"]]
            self.assertTrue(row["visible"])
            x0, y0, x1, y1 = row["head_box"]
            self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1, row["head_box"])
            hb, bb = row["head_box"], row["body_box"]
            self.assertLess((hb[1] + hb[3]) / 2, (bb[1] + bb[3]) / 2)  # y grows downward: the head sits above the body's centre  # a close-up keeps the head in frame
            self.assertLess(abs(row["facing_yaw_deg"]), 90)  # faces the close-up camera
            self.assertEqual(row["pose"], "stand")
            self.assertEqual(set(sh["camera"]), {"location", "aim", "lens"})

    def test_still_renders_one_png_at_the_profile_size(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_episode(td)
            out = Path(td) / "one.png"
            r = cli("still", root, "--at", "line:2+50%", "--profile", "animatic", "--out", out)
            self.assertEqual(r.returncode, 0, r.stdout[-800:] + r.stderr[-800:])
            size = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout.strip()
            self.assertEqual(size, "540,960")
            self.assertEqual(len(list(out.parent.glob("*.png"))), 1)
            self.assertNotEqual(cli("still", root, "--at", "line:9").returncode, 0)


if __name__ == "__main__":
    unittest.main()
